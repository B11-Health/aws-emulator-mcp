# Agent application benchmark (native SDK lane)

This fixed-registry benchmark exercises actual Boto3 application code against the local native AWS Emulator. The runner provisions synthetic resources using the MCP server's signed API helpers and independently checks storage/state. It runs both a correct implementation and a known-bad mutation. A case passes only with all declared assertions present exactly once, all expected mutation violations detected, and named resource absence verified after both variants.

| Case | Correct outcome | Negative control |
|---|---|---|
| logistics | Delivered, sequence 3, 3 transitions, 1 delivery | Accept duplicate and stale events; 2 deliveries and state regression |
| saas-documents | Tenant-specific document index and exact content | Unscoped index leaks a document to another tenant |

## Run (Linux/WSL)

From repository root, with Boto3 installed in a trusted Python environment and the native emulator already running:

```sh
PYTHONPATH=src python -m aws_emulator_mcp.cli sdk-run -- python scripts/app_benchmark.py --case logistics
PYTHONPATH=src python -m aws_emulator_mcp.cli sdk-run -- python scripts/app_benchmark.py --case saas-documents
```

Use the same interpreter on both sides of sdk-run (e.g. an activated virtual environment). Use Boto3 1.44.20 / Botocore 1.44.20 to reproduce the initial run. No dependency download occurs during the benchmark. An offline wheelhouse may be supplied separately. The local evidence includes source file SHA-256s, SDK versions, emulator version, per-case assertions, mutation results and cleanup. Keep evidence outside the working tree.

The runner returns exit 0 for PASS, 1 for failed verification, 2 for setup/identity blockers. A negative control PASS means the expected defects were detected, not that the defective application passed its business assertions.

## Limits

- Trusted local code only, not an OS-level sandbox or arbitrary MCP execution API. Uses explicit loopback HTTPS, emulator credentials and STS checks. No staging or production requests.
- These are synthetic domain-realistic SDK workloads, not full user-facing deployed applications.
- Logistics deliberately delivers events serially in an adversarial order; does not prove concurrent critical-section overlap or queue-wide absence. Queue-empty assertion only samples an immediate receive.
- SaaS verifies application-level tenant isolation, not AWS IAM or authentication policies.
- Production parity remains UNVERIFIED. Reports are source-bound diagnostics, not signed release attestations.
- Existing app-replay false-positive and descendant-process findings require separate remediation.

## Recorded local evidence

See [the benchmark reports](evidence/README.md) for reproducible synthetic results and their limitations.
