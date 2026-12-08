"""Adversarial tests for detached historical-consistency attestations."""
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import app_evidence_attestation as attest


@unittest.skipUnless(importlib.util.find_spec("cryptography"), "optional cryptography required")
class AttestationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="mcp-attest-tests-")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.evidence = self.base / "evidence"
        shutil.copytree(attest.DEFAULT_EVIDENCE, self.evidence)
        self.out = self.base / "attestation"
        self.private_path = self.base / "test-private.pem"
        self.public_path = self.base / "trusted-public.pem"
        self.now = int(time.time())
        serialization, PrivateKey, _, _ = attest.crypto()
        self.private = PrivateKey.generate()
        self.private_path.write_bytes(self.private.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption()))
        self.public_path.write_bytes(self.private.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
        self.sign()

    def sign(self, **kwargs):
        return attest.sign(ROOT, self.evidence, self.out, self.private_path,
                           now=self.now, **kwargs)

    def verify(self, **kwargs):
        opts = {"now": self.now, **kwargs}
        return attest.verify(ROOT, self.evidence, self.out, self.public_path, **opts)

    def resign(self, transform):
        p = self.out / "manifest.json"
        d = json.loads(p.read_bytes())
        transform(d)
        data = attest.canonical(d)
        p.write_bytes(data)
        (self.out / "manifest.sig").write_bytes(self.private.sign(attest.DOMAIN + data))

    def test_valid_signature(self):
        r = self.verify()
        self.assertTrue(r["signatureVerified"])
        self.assertEqual(r["counts"], dict(positiveAssertions=21, detectedViolations=10, cleanupChecks=12))
        self.assertEqual(r["claims"]["executionAuthenticity"], "UNVERIFIED")

    def test_manifest_tampering(self):
        p = self.out / "manifest.json"
        p.write_bytes(p.read_bytes() + b" ")
        with self.assertRaisesRegex(attest.AttestationError, "signature verification failed"):
            self.verify()

    def test_evidence_byte_tampering(self):
        p = self.evidence / "logistics-final.json"
        p.write_bytes(p.read_bytes() + b" ")
        with self.assertRaisesRegex(attest.AttestationError, "manifest or evidence digest mismatch"):
            self.verify()

    def test_signature_tampering(self):
        p = self.out / "manifest.sig"
        sig = bytearray(p.read_bytes())
        sig[0] ^= 1
        p.write_bytes(sig)
        with self.assertRaisesRegex(attest.AttestationError, "signature verification failed"):
            self.verify()

    def test_key_substitution(self):
        serialization, PrivateKey, _, _ = attest.crypto()
        self.public_path.write_bytes(PrivateKey.generate().public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
        with self.assertRaisesRegex(attest.AttestationError, "signature verification failed"):
            self.verify()

    def test_key_inside_evidence_rejected(self):
        internal = self.evidence / "public.pem"
        internal.write_bytes(self.public_path.read_bytes())
        with self.assertRaisesRegex(attest.AttestationError, "key must be outside"):
            attest.verify(ROOT, self.evidence, self.out, internal, now=self.now)

    def test_expiration(self):
        with self.assertRaisesRegex(attest.AttestationError, "attestation expired"):
            self.verify(now=self.now + 3600)

    def test_wrong_audience(self):
        with self.assertRaisesRegex(attest.AttestationError, "audience mismatch"):
            self.verify(audience="another-relying-party")

    def test_signed_overclaim_rejected(self):
        self.resign(lambda m: m["claims"].update(executionAuthenticity="VERIFIED"))
        with self.assertRaisesRegex(attest.AttestationError, "unsupported attestation claims"):
            self.verify()

    def test_signed_digest_replacement_rejected(self):
        self.resign(lambda m: m["subject"]["sources"].update(
            {"scripts/app_benchmark.py": "0" * 64}))
        with self.assertRaisesRegex(attest.AttestationError, "manifest or evidence digest mismatch"):
            self.verify()

    def test_signed_future_timestamp(self):
        self.resign(lambda m: m.update(issuedUnix=self.now+120, expiresUnix=self.now+300))
        with self.assertRaisesRegex(attest.AttestationError, "invalid attestation validity window"):
            self.verify()

    def test_signed_schema_extension(self):
        self.resign(lambda m: m.update(cloudApproved=True))
        with self.assertRaisesRegex(attest.AttestationError, "manifest or evidence digest mismatch"):
            self.verify()

    def test_missing_report(self):
        (self.evidence / "crash-after-commit.json").unlink()
        with self.assertRaisesRegex(attest.AttestationError, "missing regular file"):
            self.verify()

    def test_symlink_report(self):
        p = self.evidence / "logistics-final.json"
        duplicate = self.base / "duplicate.json"
        shutil.copyfile(p, duplicate)
        p.unlink()
        try:
            p.symlink_to(duplicate)
        except OSError:
            self.skipTest("symlink creation unavailable")
        with self.assertRaisesRegex(attest.AttestationError, "symlink or reparse point rejected"):
            self.verify()

    def test_extra_attestation_artifact(self):
        (self.out / "public.pem").write_bytes(self.public_path.read_bytes())
        with self.assertRaisesRegex(attest.AttestationError, "unexpected attestation artifacts"):
            self.verify()

    def test_wrong_signature_domain_rejected(self):
        data=(self.out/"manifest.json").read_bytes()
        (self.out/"manifest.sig").write_bytes(self.private.sign(b"other-domain"+data))
        with self.assertRaisesRegex(attest.AttestationError,"signature verification failed"):
            self.verify()

    @unittest.skipUnless(shutil.which("openssl"), "OpenSSL unavailable")
    def test_openssl_interoperability_both_directions(self):
        message=self.base/"message.bin"
        message.write_bytes(attest.DOMAIN+(self.out/"manifest.json").read_bytes())
        signature=self.out/"manifest.sig"
        subprocess.run(["openssl","pkeyutl","-verify","-rawin","-pubin","-inkey",
                        str(self.public_path),"-in",str(message),"-sigfile",str(signature)],
                       check=True,capture_output=True,timeout=10)
        subprocess.run(["openssl","pkeyutl","-sign","-rawin","-inkey",str(self.private_path),
                        "-in",str(message),"-out",str(signature)],check=True,capture_output=True,timeout=10)
        self.assertTrue(self.verify()["signatureVerified"])

    def test_repeat_historical_verification_allowed(self):
        self.assertEqual(self.verify(), self.verify())

    def test_existing_output_not_overwritten(self):
        original = (self.out / "manifest.json").read_bytes()
        with self.assertRaises(FileExistsError):
            self.sign()
        self.assertEqual(original, (self.out / "manifest.json").read_bytes())


if __name__ == "__main__":
    unittest.main()
