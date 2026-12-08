"""Detached Ed25519 attestations of recorded evidence consistency, not execution."""
import argparse
import hashlib
import json
import sys
import tempfile
import time
from pathlib import Path

import verify_app_evidence as gate

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EVIDENCE = ROOT / "examples/app-benchmark/evidence"
DOMAIN = b"aws-emulator-mcp:historical-consistency:v1\x00"
AUDIENCE = "aws-emulator-mcp-evidence-review"
MAX_TTL = 86400
SOURCES = gate.RECOVERY | {"scripts/verify_app_evidence.py", "scripts/app_evidence_attestation.py"}
CLAIMS = {"recordedConsistency": "PASS", "executionAuthenticity": "UNVERIFIED",
          "executionFreshness": "UNVERIFIED", "networkIsolation": "NOT_ENFORCED",
          "productionParity": "UNVERIFIED"}


class AttestationError(ValueError):
    pass


def require(ok, message):
    if not ok:
        raise AttestationError(message)


def crypto():
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
        from cryptography.exceptions import InvalidSignature
    except ImportError as exc:
        raise AttestationError("Optional cryptography package with Ed25519 support required") from exc
    return serialization, Ed25519PrivateKey, Ed25519PublicKey, InvalidSignature


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_file(base, name, limit=1048576):
    try:
        return gate.read_regular(base, name, limit)
    except gate.InvalidEvidence as exc:
        raise AttestationError(str(exc)) from exc


def external_key(path, *boundaries):
    path = Path(path).absolute()
    require(not path.is_symlink(), "symlink key rejected")
    resolved = path.resolve()
    require(all(not resolved.is_relative_to(Path(p).resolve()) for p in boundaries),
            "key must be outside repository, evidence and attestation directories")
    return read_file(path.parent, path.name, 65536)


def key_fingerprint(key):
    serialization, _, _, _ = crypto()
    return digest(key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw))


def snapshot(root, evidence, now):
    """Capture and verify the same byte strings that the manifest will bind."""
    gate.check_evidence_inventory(evidence)
    src = {name: read_file(root, name) for name in sorted(SOURCES)}
    reports = {name: read_file(evidence, name) for name in sorted(gate.SPECS)}
    # Bind the actual verifier and attestation modules loaded by this process.
    for name, module in (("scripts/verify_app_evidence.py", gate),
                         ("scripts/app_evidence_attestation.py", sys.modules[__name__])):
        module_file = Path(module.__file__)
        require(src[name] == module_file.read_bytes(), "loaded module source mismatch: " + name)
    with tempfile.TemporaryDirectory(prefix="mcp-evidence-") as directory:
        copied = Path(directory)
        ev = copied / "reports"
        ev.mkdir()
        for name, data in src.items():
            dest = copied / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        for name, data in reports.items():
            (ev / name).write_bytes(data)
        result = gate.verify_bundle(copied, ev, now=now)
    return {"sources": {name: digest(data) for name, data in src.items()},
            "reports": {name: digest(data) for name, data in reports.items()},
            "counts": {key: result[key] for key in
                       ("positiveAssertions", "detectedViolations", "cleanupChecks")}}


def manifest_for(snap, public, issued, expires, audience):
    return {"schemaVersion": 1, "predicateType": "historical-consistency/v1",
            "algorithm": "Ed25519", "keyFingerprintSha256": key_fingerprint(public),
            "audience": audience, "issuedUnix": issued, "expiresUnix": expires,
            "subject": snap, "claims": dict(CLAIMS)}


def valid_window(issued, expires, now):
    require(type(issued) is int and type(expires) is int, "invalid time types")
    require(0 < issued <= now + 60 and issued < expires <= issued + MAX_TTL,
            "invalid attestation validity window")
    require(now < expires, "attestation expired")


def validate_audience(audience):
    require(isinstance(audience, str) and 1 <= len(audience) <= 128
            and audience.isascii() and all(c.isalnum() or c in "-_." for c in audience),
            "invalid audience")

def sign(root, evidence, out, key_path, *, ttl=3600, audience=AUDIENCE, now=None):
    now = int(time.time()) if now is None else now
    require(type(ttl) is int and 1 <= ttl <= MAX_TTL, "invalid signature TTL")
    validate_audience(audience)
    valid_window(now, now + ttl, now)
    serialization, PrivateKey, _, _ = crypto()
    raw_key = external_key(key_path, root, evidence, out)
    private = serialization.load_pem_private_key(raw_key, password=None)
    require(isinstance(private, PrivateKey), "Ed25519 private key required")
    snap = snapshot(root, evidence, now)
    manifest = manifest_for(snap, private.public_key(), now, now + ttl, audience)
    data = canonical(manifest)
    signature = private.sign(DOMAIN + data)
    # Never overwrite existing attestation directories.
    out = Path(out).absolute()
    gate.checked_directory(out.parent)
    out.mkdir(mode=0o700, parents=False, exist_ok=False)
    (out / "manifest.json").write_bytes(data)
    (out / "manifest.sig").write_bytes(signature)
    return {"status": "PASS", "signatureCreated": True, "manifestSha256": digest(data),
            "keyFingerprintSha256": manifest["keyFingerprintSha256"], "claims": dict(CLAIMS)}


def verify(root, evidence, attestation, trust_key, *, audience=AUDIENCE, now=None):
    now = int(time.time()) if now is None else now
    validate_audience(audience)
    serialization, _, PublicKey, InvalidSignature = crypto()
    public = serialization.load_pem_public_key(external_key(trust_key, root, evidence, attestation))
    require(isinstance(public, PublicKey), "Ed25519 public key required")
    attestation = gate.checked_directory(attestation)
    require(set(p.name for p in attestation.iterdir()) ==
            {"manifest.json", "manifest.sig"}, "unexpected attestation artifacts")
    data = read_file(attestation, "manifest.json")
    signature = read_file(attestation, "manifest.sig", 64)
    require(len(signature) == 64, "invalid signature length")
    try:
        public.verify(signature, DOMAIN + data)
    except InvalidSignature as exc:
        raise AttestationError("signature verification failed") from exc
    manifest = gate.parse_json(data)
    require(isinstance(manifest, dict), "invalid manifest")
    require(canonical(manifest) == data, "noncanonical manifest")
    issued, expires = manifest.get("issuedUnix"), manifest.get("expiresUnix")
    valid_window(issued, expires, now)
    require(manifest.get("audience") == audience, "audience mismatch")
    require(manifest.get("keyFingerprintSha256") == key_fingerprint(public), "key fingerprint mismatch")
    require(manifest.get("claims") == CLAIMS, "unsupported attestation claims")
    snap = snapshot(root, evidence, now)
    expected = manifest_for(snap, public, issued, expires, audience)
    require(data == canonical(expected), "manifest or evidence digest mismatch")
    return {"status": "PASS", "signatureVerified": True, "manifestSha256": digest(data),
            "keyFingerprintSha256": key_fingerprint(public), "claims": dict(CLAIMS),
            "counts": snap["counts"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    for action in ("sign", "verify"):
        p = subs.add_parser(action)
        p.add_argument("--evidence-dir", type=Path, default=DEFAULT_EVIDENCE)
        p.add_argument("--attestation-dir", type=Path, required=True)
        p.add_argument("--audience", default=AUDIENCE)
        if action == "sign":
            p.add_argument("--signing-key", type=Path, required=True)
            p.add_argument("--ttl-seconds", type=int, default=3600)
        else:
            p.add_argument("--trusted-public-key", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "sign":
            result = sign(ROOT, args.evidence_dir, args.attestation_dir, args.signing_key,
                          ttl=args.ttl_seconds, audience=args.audience)
        else:
            result = verify(ROOT, args.evidence_dir, args.attestation_dir,
                            args.trusted_public_key, audience=args.audience)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
        print(json.dumps({"status": "FAIL", "error": str(exc)}))
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
