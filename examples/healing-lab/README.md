# Offline diagnostic policy laboratory

This diagnostic-only experiment evaluates observed state for the fixed
synthetic analytics application in the observation and closed-loop labs.
It does not execute repairs, grant mutation authority, or make any AWS
calls. The proposed live repair runner was blocked and is not included.

## Decision boundary

The classifier recomputes all 15 expected observation values from the
reviewed run identity and challenge. It requires a strict observation
envelope, source and namespace binding, ordered stream receipt identities,
a bounded read-only API trace, and internally consistent verdicts.

| Observation | Advisory decision |
|---|---|
| All 15 checks match | HEALTHY, no action |
| Only published result digest differs | REPAIR recommendation: REBUILD_SUMMARY |
| Summary missing, exact source-only object inventory, HTTP 404 NoSuchKey | REPAIR recommendation: REBUILD_SUMMARY |
| Unexpected object, incomplete listing, source or database mismatch, ambiguous error, or malformed evidence | HOLD |

REPAIR is a recommendation only. It is not permission to write to S3,
execute arbitrary commands, or start a cloud workload. A future execution
integration would need a fresh trusted observation, separate authorization,
a bounded action policy, race/ownership checks and post-repair verification.

## Observed and simulated evidence

The two archived actual observation runs both classify as HEALTHY, REPAIR,
HEALTHY. The previous closed-loop experiment restored its deliberately
corrupted summary; the new diagnostic policy has not driven a live repair.

The offline tests also evaluated two exhaustive finite matrices:
- All 32,768 combinations of one fixed perturbation per observation check:
  1 HEALTHY, 1 REPAIR recommendation, 32,766 HOLD.
- All 8,192 combinations of additional check perturbations with the
  synthetic missing-summary condition fixed:
  1 REPAIR recommendation, 8,191 HOLD.

Together: 40,960 simulated combinations, two repair recommendations, one
healthy decision and 40,957 HOLD decisions. These are neither live faults
nor proof over arbitrary input values. Missing-summary and unexpected-object
conditions are synthetic mutations of recorded evidence.

## Offline replay

From the repository root, use the externally retained exact report hash
and challenge. The replay command validates the historical closed-loop
gate and returns the diagnostic decisions for recorded live observations.

```sh
python scripts/diagnostic_replay.py \
  --report examples/observation-lab/evidence/ecosys-f25847a1b28d4f8a8a150dad.json \
  --expected-report-sha256 cbb7ea939755a40f02c94b346558bad041646f399a0153740ebaf4b0f8d53f6c \
  --expected-challenge fd7205ca75d75d7e136c1ed48df598a1
```

The exact output is machine-readable JSON with repairAuthority=NONE,
liveRepairExecution=NOT_TESTED, executionAuthenticity=UNVERIFIED and
productionParity=UNVERIFIED. It is historical replay, not current health.
A report hash does not prove who generated the report; a trusted source
checkout and independently retained reference values are required.

## Tests

```sh
python -B -m unittest discover -s tests -p test_repair_policy.py
python -B -m unittest discover -s tests -p test_diagnostic_replay.py
```

15 new offline tests passed on Windows and Linux. The selected previous
observer and closed-loop suites also passed (47 total Linux tests;
35 passed and 12 skipped on Windows). No new live runs, production
deployments, or changes to historical evidence. The untested live
observer draft is not included in this diagnostic-only milestone.

## MCP companion v0.7.0

See [agent-facing diagnostic intelligence](MCP.md) for pinned archived runs and read-only diagnosis tools. No repair authority is granted.
