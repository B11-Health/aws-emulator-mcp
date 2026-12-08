# Detached historical-consistency attestation

A developer or review authority may sign the three recorded application evidence
reports after independently checking their consistency. This does **not** attest
that the workloads actually ran, ran recently, or ran with enforced isolation.

## Trust model

Use a separately trusted checkout of the verifier and attestation implementation.
The relying party supplies an Ed25519 public key from an external trusted channel;
never accept a public key supplied by the application or evidence producer.
Both signing and public-key files must be outside the repository, evidence and
attestation directories. Keep the private key under an independent principal
(or protected signing service); merely storing it outside the repository does
not protect it against software running as the same OS user.

The optional Python cryptography package must be installed in the trusted
reviewer's environment with Ed25519 support. The core MCP package remains
dependency-free. No key generation, signing, or approval is exposed to MCP
application workers.

## Local test (disposable keys only)

Run these commands from the repository root in Linux/WSL with OpenSSL 3.x and
an existing trusted Python environment containing cryptography.

```sh
umask 077
review_dir=$(mktemp -d)
openssl genpkey -algorithm ED25519 -out "$review_dir/private.pem"
openssl pkey -in "$review_dir/private.pem" -pubout -out "$review_dir/public.pem"
python3 scripts/app_evidence_attestation.py sign \
  --signing-key "$review_dir/private.pem" \
  --attestation-dir "$review_dir/attestation"
python3 scripts/app_evidence_attestation.py verify \
  --trusted-public-key "$review_dir/public.pem" \
  --attestation-dir "$review_dir/attestation"
```

Delete disposable test keys after use. Production trust configuration, key
rotation, revocation and isolation must be managed independently of the bundle.

## Wire format and guarantees

- Canonical UTF-8 JSON (ASCII-escaped, sorted keys, no insignificant whitespace),
  with a closed manifest schema, and a raw 64-byte detached Ed25519 signature.
- The signed message is the literal domain prefix
  `aws-emulator-mcp:historical-consistency:v1` followed by a NUL byte and the
  exact manifest bytes. The public-key ID hashes the 32 raw Ed25519 public bytes.
- The manifest binds exact bytes of all seven workload source files, both
  verifier scripts and three required reports, plus recomputed business totals,
  the intended review audience and signature validity timestamps.
- Source/evidence bytes are captured once; the same snapshot is checked and
  hashed. Verification reconstructs the manifest against the actual snapshot.
- A valid historical signature can be checked again until expiry; it is not a
  new execution. Default TTL is one hour, maximum 24 hours. Signature validity
  timestamps do not establish execution freshness or an independently trusted
  timestamp.
- The only positive claim is recorded evidence consistency. Execution
  authenticity/freshness and AWS production parity are UNVERIFIED; network
  isolation is NOT_ENFORCED. No full runtime dependency closure or emulator
  binary identity is claimed. Use trusted code and a trusted local filesystem;
  bounded reads reject static symlinks, reparse points and special files but
  are not a sandbox against concurrent hostile filesystem or process mutation.

## Tests

```sh
python3 -m unittest discover -s tests -p test_verify_app_evidence.py -v
python3 -m unittest discover -s tests -p test_app_evidence_attestation.py -v
```

The signature suite requires the optional cryptography package; the independent
OpenSSL interoperability test also requires OpenSSL. Tests skip explicitly when
these optional dependencies are unavailable. Test keys are ephemeral; the
repository contains no production signing key or trusted public-key policy.
