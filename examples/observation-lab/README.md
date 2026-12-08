# Separate-process live application observation

This experiment extends the host-mediated analytics recipe with a separate
read-only process that queries actual state before and after cleanup. It
does not promote the registry's historical service coverage counts.

## What ran

Two isolated native AWS Emulator 1.0.322 / Boto3 1.44.20 experiments.
A fresh host-generated 128-bit challenge is embedded in each synthetic sale
ID and in the actual published S3 result. Each run:

1. Writes five events through Kinesis, persists CSV bytes in S3, registers
   the Glue schema, and uses a local SQLite transaction to deduplicate and
   aggregate the rows.
2. Launches a separate process with a fresh local SDK session and a fixed
   read-only operation allowlist. It reads the live stream, complete object
   inventory, object bytes, Glue metadata, and SQLite rows via a read-only
   connection. The observer computes its own expected values.
3. Deliberately writes a bad S3 summary (east total 999 rather than 25).
   The observer must return a specific mismatch and report the hash of
   the deliberately corrupted bytes, not merely return a nonzero exit.
4. Restores the correct summary and repeats the read-only observation.
5. Cleans up, then runs a separate observer to verify absence of the
   stream, bucket, catalog table, database, and local SQLite files.

Each run recorded 66 producer/coordinator assertions, 51 observer
comparisons (50 matches and one intentional mismatch), and five scoped
resource cleanup checks. Both emulator processes exited zero.

The revised workload also checks complete shard enumeration, exact stream
payload hashes and strict receipt order. The observer checks two bounded
trailing polls. The producer verifies that the first valid SQL insert
actually succeeded inside the transaction before the second invalid insert
raised SQLITE_CONSTRAINT_CHECK; rollback then preserves the original
rows. The final empty S3 listing must not be truncated.

## Reproduce

Run from the repository root in the authorized Linux/WSL environment with
the preinstalled pinned emulator and cached SDK. Generate a new challenge
and retain it independently of the report. Use a fresh output directory.

```sh
challenge=$(python3 -c 'import secrets; print(secrets.token_hex(16))')
mkdir -p /tmp/mcp-observation-replay
unshare -Urnpf --kill-child --mount-proc -- \
  /home/codeg/.local/share/aws-emulator-mcp-agent-benchmark/venv/bin/python \
  -I -B "$PWD/examples/observation-lab/observed_analytics.py" \
  /tmp/mcp-observation-replay "$challenge"
python scripts/verify_live_observation.py \
  --report /tmp/mcp-observation-replay/ACTUAL_RUN_ID.json \
  --expected-challenge "$challenge"
```

## Archived runs

| Run | Externally supplied challenge |
|---|---|
| ecosys-f25847a1b28d4f8a8a150dad | fd7205ca75d75d7e136c1ed48df598a1 |
| ecosys-ed573a8f10d6411ebf5f0f10 | 93674207fb85893db9080a6c325098df |

The manifest records exact source and report fingerprints. The offline
verifier recomputes expected observer values from the supplied challenge,
checks the read-only trace, receipt identities, intentional mismatch,
cleanup observations, and source bindings. It additionally checks the
selected producer rollback and cleanup invariants; it does not recreate
every producer assertion independently. Eleven offline tests exercise
both actual runs and negative mutations, including relabeling a challenge,
forging aggregate results, masking corruption and inserting a mutating
operation into the read-only trace.

## Trust boundary

This is separate-process live observation within a shared trusted local
OS account, network/PID namespace and filesystem. It is **not** independent
security attestation. The observer's operation allowlist is implemented
in trusted code, not enforced through a separate IAM policy or OS identity.
The coordinator launches the observer and captures its report. A malicious
same-user process could forge or modify reports, source files or state.
A fresh challenge embedded in live data makes simple historical relabeling
detectable, but does not prove authenticated freshness or prevent all
fabrication. This lab is not integrated with the previous supervisor's
approval ledger or signing key. No independent trust anchor, arbitrary
application sandbox, crash-recovery guarantee, native Athena/RDS query,
or production parity is established. No live AWS calls were made.

The offline verifier requires the trusted checkout and a challenge
retained outside the submitted report. The recorded assertion count is
not a count of distinct AWS operations. Existing archives are unchanged.

```sh
python -B -m unittest discover -s tests -p test_live_observation.py -v
```

## Integrated local engineering loop

See the [closed-loop supervisor](../closed-loop/README.md) for a single-use approved challenge, complete producer assertion and trace validation, signed separate-process observation receipt, and single-use ledger acceptance. Trust remains local and shared.
