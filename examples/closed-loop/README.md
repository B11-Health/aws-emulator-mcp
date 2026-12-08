# Integrated local engineering loop

This bounded prototype combines the supervisor and the separate-process
observer experiment. It deliberately executes one fixed synthetic analytics
recipe with one challenge-bound corruption and restoration. It is not
arbitrary agent-generated application execution or autonomous code repair.

## Observed execution

The local operator prepared and approved the exact contract digest.
The external private SQLite ledger atomically claimed the challenge.
The supervisor checked the pinned binary, staged exact reviewed workload
and helper bytes into a private temporary tree, and launched the fixed
recipe in disposable loopback network/PID namespaces. The challenge
appears in actual Kinesis events, S3 input and output, and local SQLite rows.

The separate observer verified correct state, detected an intentionally
corrupted published summary (east total 999), verified restored state
(east 25, west 10), and checked scoped absence after cleanup. The stricter
offline gate independently reconstructs all 66 producer assertion values,
validates the 51 observer comparisons (one intended mismatch), requires
the ordered producer and observer traces with bounded polling variations,
and verifies five scoped cleanup checks and zero emulator exit code.

The supervisor signed the exact contract digest, report digest, receipt,
result, challenge, and local approval/claim/completion times with an
Ed25519 domain distinct from the previous supervisor protocol. Offline
signature verification passed. Ledger acceptance succeeded once;
duplicate approval, repeat execution and repeat acceptance were refused.

## Reproduce

In authorized Linux/WSL with the preinstalled pinned emulator, cached SDK,
namespace support and Python cryptography, from the repository root:

```sh
python scripts/closed_loop_supervisor.py init --state "$HOME/mcp-closed-loop"
python scripts/closed_loop_supervisor.py prepare --out /tmp/closed-loop-contract.json
python scripts/closed_loop_supervisor.py approve --state "$HOME/mcp-closed-loop" --contract /tmp/closed-loop-contract.json --expected-contract-sha256 REVIEWED_DIGEST
python scripts/closed_loop_supervisor.py execute --state "$HOME/mcp-closed-loop" --contract /tmp/closed-loop-contract.json --expected-contract-sha256 REVIEWED_DIGEST
```

Verify the emitted bundle using an externally retained public key,
fingerprint and contract digest. The contract launch window is ten minutes;
verification may occur after expiry and checks the recorded launch window.

```sh
python scripts/closed_loop_supervisor.py verify --bundle BUNDLE --trust-key EXTERNAL_PUBLIC_PEM --expected-key-fingerprint TRUSTED_FP --expected-contract-sha256 REVIEWED_DIGEST
python scripts/closed_loop_supervisor.py accept --state "$HOME/mcp-closed-loop" --bundle BUNDLE --trust-key EXTERNAL_PUBLIC_PEM --expected-key-fingerprint TRUSTED_FP --expected-contract-sha256 REVIEWED_DIGEST
```

The output directory and claim are single use. A failed or interrupted
claim is not reopened. Preserve the private ledger and key outside the
checkout. The public demonstration key can be copied to an external
directory to verify the historical demo; it is not a production trust
anchor. Its exported ledger row is only a recorded observation.

## Historical demonstration

- Run: ecosys-3367ad2702014b4e833178f3
- Challenge: d86926fe2cc82b208f297f1970422e3a
- Contract SHA-256: 0abbe0764b499b89f854c1487bd908ab60480ca6ad5f2b30eb57492b85c880d7
- Raw Ed25519 public-key fingerprint SHA-256: 41e91d13f517df2e0f20fb05ee08c9920f88e12a6af57047869f6726332b7388
- Manifest SHA-256: dfcc893d79d96dcdd5635d8a6fe095bbe47f7449d0512f00dcadb87d29e1faab

The demo includes public artifacts only. No private signing key, live
ledger or emulator credentials are included.

## Verification and trust limits

```sh
python -B -m unittest discover -s tests -p test_closed_loop.py -v
```

21 offline tests passed on WSL, including all 66 individual producer
assertion mutations, missing corruption/cleanup operations, extra
mutations, challenge relabeling, time windows, wrong key, modified
signature/report, domain separation, and two competing claim processes.
Windows passed nine portable gate tests; twelve optional crypto/Linux
tests were skipped.

This is recorded consistency under one trusted local OS account. The
builder and observer share that trust domain. The allowlist is a code
constraint, not independent IAM or OS authority. The ledger can be
rolled back by a privileged same-user process, direct legacy runners
remain possible, and source staging does not seal all runtime dependencies
or provide filesystem confinement. The challenge defeats simple relabeling,
not deliberate fabrication by a compromised trusted host. Neither a
signature nor the ledger authenticates human identity. No independent
security attestation, production parity or AWS-native SQL execution is
established. Restoration is a fixed test of one known corrupt object,
not general agent-selected remediation. No live AWS calls were made.

The existing evidence and registry coverage counts are unchanged.

## Diagnostic-only extension

See the [offline diagnostic policy lab](../healing-lab/README.md) for historical replay, finite fault-matrix tests, and advisory repair or HOLD decisions. Live repair execution is not implemented or validated in this extension.
