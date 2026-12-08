# Local factory supervisor (experimental)

This prototype adds an external, private SQLite ledger and an Ed25519
signed statement to the fixed application factory at ea9bab8. No new AWS
operation coverage or production authorization is claimed.

## What was observed

A fresh host-mediated analytics execution ran in a disposable local
emulator: 19 typed assertions and 5 scoped cleanup checks passed. The
supervisor signed the exact verified contract, launcher receipt and
report digests. The first acceptance succeeded; repeated approval,
execution and acceptance were rejected. A subsequent offline test with
two competing OS processes claimed one authorization: exactly one
succeeded and the other was refused. No real AWS calls.

## Local trust boundary

The operator explicitly approves a digest into a private external ledger.
An atomic SQLite BEGIN IMMEDIATE transaction consumes the nonce before
launch; failure or interruption never automatically restores approval.
Approval, claim, completion and acceptance are distinct transitions.
Signature verification alone does not imply ledger acceptance.

The trusted public key and expected fingerprint must come from an
external configuration, not the submitted artifacts. Key material and
ledger must be kept outside the checkout, with the local supervisor
directory mode 0700 and private files mode 0600 on Linux. The signing key
is generated locally; do not publish it. The demo includes only a public
key, signed artifacts and an exported ledger observation. That export
is not a trusted ledger or proof of acceptance by a remote verifier.

This prototype trusts the local OS user, filesystem, SQLite database,
clock, installed Python/SDK and emulator. The runner is not separated
from the supervisor by a different UID or filesystem sandbox. The
legacy launcher can still be invoked directly. A compromised same-user
process can access the key or ledger, and database snapshot rollback
can defeat replay protection. No actual authenticated human identity
or independent live observer is implemented. The signature binds a
local signer's statement, not the truth of arbitrary runner assertions.
Freshness against a relabeled historical report remains unproven:
the runner does not embed a supervisor-reserved challenge. The signer
has no independently recorded durable state observations. Do not use
this as a production execution authority, remote attestation system or
automatic deployment gate.

Q-11's audit of the parent factory reproduced report relabeling in
mocked execution and flagged the runtime snapshot, pagination and
SQLite negative-control gaps. The external ledger and signed bundle
are incremental mitigations, not a resolution of those gaps.

## Run locally

Requires Linux/WSL, the existing preinstalled emulator and SDK,
namespace prerequisites of the factory, and Python cryptography
with Ed25519 support. From the repo root, initialize a fresh external
private directory, prepare a contract, and independently retain the
contract SHA-256 and supervisor public-key fingerprint.

```sh
python scripts/factory_supervisor.py init --state "$HOME/mcp-supervisor-demo"
python scripts/application_factory.py prepare --requirements stream_ordered_readback --out /tmp/mcp-contract.json
python scripts/factory_supervisor.py approve --state "$HOME/mcp-supervisor-demo" --contract /tmp/mcp-contract.json --expected-contract-sha256 REVIEWED_DIGEST
python scripts/factory_supervisor.py execute --state "$HOME/mcp-supervisor-demo" --contract /tmp/mcp-contract.json --expected-contract-sha256 REVIEWED_DIGEST
```

Use the emitted bundle and signed directories, the external trust key,
and the independently configured fingerprint and contract digest.

```sh
python scripts/factory_supervisor.py verify --bundle BUNDLE --signed SIGNED --trust-key EXTERNAL_PUBLIC_PEM --expected-key-fingerprint TRUSTED_FP --expected-contract-sha256 REVIEWED_DIGEST
python scripts/factory_supervisor.py accept --state "$HOME/mcp-supervisor-demo" --bundle BUNDLE --signed SIGNED --trust-key EXTERNAL_PUBLIC_PEM --expected-key-fingerprint TRUSTED_FP --expected-contract-sha256 REVIEWED_DIGEST
```

Verification is repeatable; acceptance is single-use within the same
intact trusted ledger. Fail closed on missing approval, ledger, expired
challenge, wrong key, or altered bundle.

## Historical demo

- Contract SHA-256: 65b549e2934b8590d325f61d99f967390661de48c99c73a39d82e03d6b59a4f0
- Demo public key fingerprint (SHA-256 of raw Ed25519 public key): 6b14115fa7a520cb4038d3af3838ab830241568ba85bfed5f9142258aa643ac9
- Signed manifest SHA-256: f6c7143ea9ef0f088eaa82d6f52e442e4e8afb5b633599d3d2453cdf8beb8b4f
- Run: ecosys-a4916d51f57a426f99f4e68b

The demonstration key may be copied to a separate external directory
for historical signature verification. This is a public demonstration
anchor, not an independently provisioned production trust anchor.
The private key and live ledger are not included.

```sh
python -B -m unittest discover -s tests -p test_factory_supervisor.py -v
```

The tests are offline. Linux ledger tests require cryptography;
signature tests skip if the optional backend is unavailable.

## Next experiment

See the [separate-process observation lab](../observation-lab/README.md) for actual live state readback, challenge-bound data, deliberate corruption detection, and independent-process cleanup observation. It is not yet integrated with the supervisor ledger or a separate security identity.
