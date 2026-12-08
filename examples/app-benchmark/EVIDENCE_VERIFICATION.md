# Offline evidence consistency gate

Review the three checked-in, source-bound native SDK benchmark reports without
running application code, loading an AWS SDK, contacting an emulator, or
requiring cloud credentials:

```sh
python scripts/verify_app_evidence.py
python -m unittest discover -s tests -p test_verify_app_evidence.py
```

The gate compares each report against independently declared, typed expected
observations for both the positive and the deliberately defective controls.
It requires exact assertion coverage, expected violation IDs, matching
namespace pairs, unique run IDs, explicit successful cleanup, and SHA-256
matches for all allowlisted source files. It rejects malformed or duplicate
JSON keys, missing reports and unsupported claims of production parity.
Pass flags and summary counts are recomputed rather than accepted as proof.

Expected recorded totals: 21 positive assertions, 10 detected negative-control
violations and 12 cleanup checks, across logistics, multitenant documents and
crash-after-commit recovery.

This is an offline **consistency** check, not a signed execution attestation:
a wholly fabricated internally consistent report could still pass. It does not
prove that cleanup happened, prove isolation, verify AWS production parity,
or validate arbitrary application schemas. Source bytes must match the
recorded evidence; if the workload changes, rerun the relevant benchmark
rather than rewriting the report to match the new source.

## Portable source identity

The source allowlist and evidence JSON files use explicit LF checkout rules in
`.gitattributes`. The verifier hashes exact file bytes, not normalized text.
The three reports were rerun against those exact LF source files; the previous
Windows checkout reports remain available in commit `fd12eb4`.

## Strict version-1 validation

The gate rejects unknown report, case, control, and assertion fields; missing
or altered capability declarations; contradictory cleanup and observation
metadata; malformed SDK/emulator version strings; and timestamps more than
five minutes in the future relative to the verifier clock. These are sanity
checks, not authenticated capability discovery or proof of freshness. Each
negative regression first validates its original fixture and then checks the
expected rejection reason.

## Bounded input handling

The verifier rejects unexpected JSON reports, static symlinks/reparse points,
special files, files above 1 MiB and JSON nesting above 64. These checks do
not establish a sandbox against concurrent adversarial filesystem mutation.
For optional externally anchored signatures over the same evidence, see
[ATTESTATION.md](ATTESTATION.md).
