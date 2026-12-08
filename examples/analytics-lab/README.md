# Analytics and stream laboratory

Observed with native AWS Emulator 1.0.322, Boto3/Botocore 1.44.20, and
a new disposable loopback-only Linux network/PID namespace for each run.
Host SQL uses SQLite 3.45.1, not RDS or Athena. No live AWS calls.

| Contract | Verdict | Typed assertions | Scoped cleanup |
|---|---|---:|---:|
| stream_readback | PASS | 11 | 1 |
| host_analytics | PASS | 19 | 5 |
| lake_query | REVIEW | 5 partial | 3 |
| athena_diagnostic | REVIEW | 5 partial | 3 |
| first lake_query preflight | BLOCKED | 0 | no resources created |

The Kinesis contract writes three records into a single shard and compares
payload digests, sequence receipts and partition keys on readback. A
nonexistent-stream write is rejected. This is bounded sequential behavior,
not resharding, throughput or concurrent producer evidence.

The host-mediated pipeline reads five Kinesis records, writes CSV to S3,
checks exact readback bytes and the Glue schema/location, and loads that data
into a local file-backed SQLite table. The identical duplicate is ignored
under a unique key. A batch inserting one valid and one invalid record is
rolled back; a fresh connection observes the original four rows. Replaying
the same input preserves those rows. SQL returns east=25 (2 sales) and
west=10 (2 sales); the exact JSON result is written to S3 and read back.
This does not establish crash recovery, conflicting duplicate resolution,
distributed transaction atomicity, Glue ETL, RDS or native Athena execution.

The original lake query and a minimal SELECT 1 without database context
both returned HTTP 400 SerializationException from StartQueryExecution,
before a query ID was returned. Cause unverified. Neither constitutes
SQL execution evidence. Both verified named resource absence. The first
attempt was a runner NameError after the STS response and before resource
mutation; it remains archived. All five owned emulator processes exited.

## Reproduce

From this directory in WSL with the pinned local emulator, cached SDK and
unprivileged namespaces:

```sh
mkdir -p /tmp/mcp-analytics-replay
unshare -Urnpf --kill-child --mount-proc -- \
  /home/codeg/.local/share/aws-emulator-mcp-agent-benchmark/venv/bin/python \
  -I -B "$PWD/host_analytics.py" /tmp/mcp-analytics-replay
```

For the streaming contract use analytics_lab.py stream_readback before the
output directory. The two Athena experiments are archived separately; do
not overwrite their reports. The fixed runner is not an arbitrary code
execution interface. Network/PID isolation is not filesystem confinement.

## Registry v6 and planner

The nine manifest-listed inputs include four source files and five reports.
Only the two passing contracts add primary evidence. The two Athena REVIEW
reports contribute 42 separate call records, and the blocked preflight is
retained in history without promoting calls. All reports are bound to the
reviewed source and complete parsed-content digest.

```sh
python scripts/ecosystem_registry.py summary
python scripts/ecosystem_registry.py operation athena StartQueryExecution
python scripts/architecture_planner.py stream_ordered_readback
python scripts/architecture_planner.py stream_lake_sql,local_sql_rollback --allow-host
python scripts/architecture_planner.py athena_sql_execution --allow-host
python -B -m unittest discover -s tests -p test_analytics_registry.py
```

Host mediation must be expressly allowed for the analytics recipe. The
planner cannot replace a mandatory Athena or native relational database
requirement with SQLite. The full reviewed workload row is now pinned for
each positive recipe, including its limitations and evidence kind. This
is a fixed-snapshot check, not authenticated user authorization or dynamic
evidence ingestion.

Independent Q-09 reproduced historical domain-runner weaknesses using
mocked responses: omitted pagination checks on child EC2 listings and ECR
image inventory, and IPv4-only ingress projection. Those archived claims
are narrowed in the domain registry; no actual live resource leak was
observed. Reusable strict cleanup/ingress predicates require new tests.

Production parity and execution authenticity remain UNVERIFIED.
