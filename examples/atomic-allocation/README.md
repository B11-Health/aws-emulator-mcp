# Atomic resource allocation: a reusable AWS application pattern

This example is deliberately independent of Studio. It strengthens the
earlier single-ride state machine with a multi-item DynamoDB transaction.
Use ordinary AWS SDK calls and a trusted local coding host.

## Design

A single table holds three disjoint key types:

- ride#ID: resource state, owner and version.
- driver#ID: exclusive active resource ownership.
- command#ID: durable fingerprint and result of one exact command.

An assignment transaction updates the ride only if its expected state,
version and owner match, puts the driver lock only if absent, and puts
a command receipt only if absent. Completion updates the assigned ride,
deletes only a lock that still belongs to that ride, and writes a receipt.
All three writes succeed together or none should take effect.

The application checks an existing receipt before executing; identical
commands return the historical applied version, not current ride state.
Changed payloads using the same command ID conflict. A canceled
transaction is classified as a business conflict only if the three
structured cancellation reasons contain conditional failures and no
other error. Transport or unknown errors propagate; the caller must
reconcile an uncertain outcome rather than assume no commit.

## Observed local contract

Run ecosys-4c2c84a1aff24d58b4e487de, raw SHA-256
39c2b2fee6bf37cbf0b3628e7ccac4f489ca9524fbe1fa6ae63293636a15a7ad.

Native emulator 1.0.322, Boto3/Botocore 1.44.20, local account
000000000000, disposable loopback-only network and PID namespaces.
29 passing assertions, 63 serial SDK call records and 15 separately
recorded concurrent client calls, including six transaction attempts.
Three two-client races each had overlapping invocation intervals,
one success, and a structured conditional cancellation of the loser:

| Race | Failed condition (zero-based) | Independent post-race readback |
| --- | --- | --- |
| Two rides, same driver | 1 (driver lock) | Losing ride remained REQUESTED; no losing receipt |
| Two drivers, same ride | 0 (ride update) | One assigned driver; no loser lock or receipt |
| Different rides/drivers, same command ID | 2 (receipt) | Losing ride remained REQUESTED and losing lock absent |

The run also observed driver release and reallocation, historical
command replay, changed-command rejection, and stale completion
refusal preserving the newer assignment. Table readiness required
a bounded retry after READ_TIMEOUT. Named table absence was verified,
and the owned emulator exited 0. Elapsed report time about 23.8s.

## For agents

Call development_pattern with pattern_id atomic-resource-allocation
on the offline ecosystem MCP companion. It validates the exact raw
report and four source pins and returns the pattern, named assertions,
recorded outcomes and limitations. development_review attaches scoped
evidence to matching operation pairs without promoting historical
registry totals or marking a new application test as passed.

This is not an authentication mechanism, a complete rideshare product,
general distributed atomicity, cross-region transaction proof or
universal linearizability. The receipts have no expiry and no tenant
namespace; production designs must specify retention, identity,
authorization, ambiguous-response reconciliation, quotas, latency and
additional contention/failure schedules. No cloud deployment was tested.
Client interval overlap does not prove server scheduling. The report
and its local source pins establish recorded consistency, not
independent execution authenticity. Deployment remains HOLD.

## Reproduction

allocation.py is portable application code; run.py is the reviewed
host-specific native integration harness. Use the existing documented
isolated native lab setup, pinned emulator and SDK, and a fresh output
directory. The harness never uses real AWS. No new emulator installer
or general code executor is provided.

    python -B -m unittest discover -s tests -p test_development_patterns.py

Unit regressions include exact transaction shape, receipt replay,
invalid inputs, unknown failures, source/report tamper refusal and
actual stdio MCP calls. Mocks do not prove live behavior; the preserved
native report is separate.
