# Business application portfolio (MCP companion v0.8.0)

Five previously executed synthetic application profiles: shipment tracking,
tenant document storage, crash-after-commit worker recovery, order intake,
and streaming sales analytics. All require trusted local host application
code or coordination. None is a production-ready deployed application.

## Agent tools

| Tool | Purpose |
|---|---|
| application_catalog | Five profiles, 24 exact business requirement IDs, historical evidence and gaps. |
| application_evidence | Inspect one exact application ID, assertion values and defect counterexamples. |
| application_assess | Match one to eight mandatory requirements against a single historical application. |

No arbitrary file paths, user code, live health queries, mutation or deployment.
Host permission defaults false. A local fit requires explicit allow_host=true;
this is a planning preference, not authority to execute. Production targets
always return PRODUCTION_PARITY_UNVERIFIED with no selected application.
Mixed requirements cannot silently compose separate historical applications.

Example MCP tools/call parameters:

```json
{"name":"application_assess","arguments":{"requirements":"worker_exit_after_commit,forced_retry_idempotency","allow_host":true}}
```

The result selects worker-recovery as a recorded local fit. Its evidence
shows one durable effect after a controlled crash and explicit message
visibility reset. The defective control produced two effects. It does
not establish natural redelivery, concurrent execution or exactly-once
behavior in general.

## Evidence scope

| Profile | Recorded passing assertions | Scoped cleanup checks |
|---|---:|---:|
| shipment-tracking | 5 | 4 |
| tenant-documents | 8 | 4 |
| worker-recovery | 8 | 4 |
| order-intake | 31 | 5 |
| sales-analytics | 19 | 5 |

These are existing historical reports, not five new executions. The first
three have 10 recorded defect violations detected in known-bad variants.
The other two contain negative input or replay assertions, not separate
defective application controls. Counts are not new ecosystem coverage.

The portfolio validates the benchmark evidence bundle, pins the five raw
report digests, verifies the full registry workload binding for each
cross-service profile, and explicitly links each supported business
requirement to recorded assertion values. The checkout remains trusted.
No execution authenticity, signature verification, IAM enforcement,
current health or production parity is inferred.

## Validation

```sh
python -B -m unittest discover -s tests -p test_application_portfolio.py
python -B -m unittest discover -s tests -p test_ecosystem_mcp.py
```

Nine portfolio and thirteen MCP tests passed on Windows and WSL.
The single/pair requirement matrix checks 1,200 combinations of mandatory
requirements, host preference and target. Broader regression re-run was
interrupted by a connector error. No live emulator calls were made.

## Portable application candidate

See the [portable order blueprint](../portable-order-blueprint/README.md) for shared application logic, actual local SQLite tests, SDK request-model tests, scoped infrastructure and reproducible source packaging. It is a separate candidate, not a new historical emulator operation or production parity proof.
