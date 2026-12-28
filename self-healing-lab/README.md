# Self-healing cloud application lab

Second bounded milestone of the AI Cloud Reliability Engineer. One synthetic caller request is committed atomically with its outbox record; no caller retry. Recovery processes are started with a namespace only, read the durable pending-work scan, and use conditional leases with monotonically increasing fencing epochs. This is a fixed, inspected local application scenario, not arbitrary agent source execution.

## Observed 2026-12-28 UTC

Signed native AWS Emulator v1.0.1413 (build `47cd440f2852ade117ac2b7ea026572c55edcd26`, executable SHA-256 `6b6eeaa57d768cf00e6ca67a57562b63d5369eda7b37684ea621c96ceba43507`) and Boto3 1.44.20 / Botocore 1.44.23. All SDK requests use authenticated HTTPS loopback and synthetic account `000000000000`. No real AWS calls.

Three completed native executions (direct supervisor, MCP, and CLI gate) independently ran the same fixed scenario. Each passed all **34** separately observed assertions, with four actual worker subprocess terminations (exit 73), one caller submission, 4 concurrent contenders, exactly one successful conditional lease claim, 3 rejected claims, 2 physical SQS messages with distinct IDs, and 1 durable business effect. Both queue and table were verified absent after cleanup; all processes stopped; the synthetic credential home was removed.

Crash sequence:
1. Intake transaction persists order + pending outbox, then the process exits. Caller never retries.
2. A dispatcher discovers the row, claims epoch 1, and exits before sending. Another worker sees the active lease and does not steal it.
3. After expiration, a dispatcher discovers the row, claims epoch 2, sends, and exits before recording `SENT`. Stale epoch 1 finalization is refused.
4. After expiration, four restarted dispatchers observe the same eligible row before a test barrier releases them; exactly one claims epoch 3 and sends. Other conditional claims fail. A stale epoch 2 finalize attempt is refused.
5. Consumer applies ledger + business effect in one DynamoDB transaction and exits before queue ack. Restarted consumers acknowledge two physical deliveries; durable effect count remains one. Both independent queue-drain observations are empty; future dispatcher sees no unfinished work.

The first development execution returned HOLD: an unaliased `owner` attribute was rejected as a DynamoDB reserved word. The handler was corrected by aliasing attributes. The partial run cleaned its resources, and the completed tests reran from scratch. `initial-hold-summary.json` retains the specific failure class and cleanup without host paths. The three completed reports and the gate decision are included. Sixteen offline gate/MCP controls passed, including source drift, false green, hidden retry, unexpected engine, competing winner, worker leak, missing evidence, and cleanup failure. An MCP failure preserves any available report.

## Run the reusable scoped gate

```sh
bash ../compatibility-lab/fetch_verified.sh 1.0.1413 /tmp/selfheal-engine
python3 -m venv /tmp/selfheal-sdk
/tmp/selfheal-sdk/bin/pip install -r ../compatibility-lab/requirements.txt
/tmp/selfheal-sdk/bin/python -B -m unittest -v test_gate.py
/tmp/selfheal-sdk/bin/python -B gate.py run "$(cat /tmp/selfheal-engine/binary.path)" > fresh-gate.json
/tmp/selfheal-sdk/bin/python -B gate.py verify evidence-mcp.json
```

`gate.py run` performs a fresh execution; report-only `verify` checks the supplied report's exact expected scenario, actual declared engine and source bytes, invariant observations, worker outcomes, and scoped cleanup. It does **not** authenticate arbitrary reports or certify freshness. `ELIGIBLE_LOCAL_CONTRACT` means this one fixed local contract passed; it grants neither merge nor deployment authority. A missing, mismatched, or incomplete result emits HOLD with a nonzero exit.

## Agent interface

```sh
/tmp/selfheal-sdk/bin/python -B self_heal_mcp.py --engine "$(cat /tmp/selfheal-engine/binary.path)" --allow-local-run
```

MCP stdio `self_heal_plan` is read-only, `self_heal_gate` runs the fixed synthetic test once per explicitly host-approved session. Neither accepts caller-specified endpoints, source, credentials, order identifiers or resource names. The original MCP server remains untouched; the earlier separate reliability companion was a local prototype. `prior_app.py` is an exact copy of the preceding audited application's local SDK client and idempotent consumer. The new supervisor owns the disposable process, verifies exact binary bytes, and does not expose a general code execution tool.

## Limits / next step

This is controlled process-level failure injection, not an emulator-native network fault injector. Recovery workers are restarted by the lab supervisor; they autonomously scan and claim pending/expired work without caller retry, but there is no production daemon, general scheduling guarantee, or hostile-code isolation. One bounded row, short wall-clock leases, forced contention barrier, local emulator semantics; at-least-once SQS remains at-least-once. A stale dispatcher can still emit a duplicate after losing its lease, so consumer idempotency is essential. Production designs need indexed work discovery, clock/lease analysis, backoff, poison message handling, crash fuzzing, observability, and separate production fidelity testing. No AWS endorsement implied. The related public RFC is https://github.com/B11-Health/aws-emulator-mcp/issues/60#issuecomment-6975823101; this is a proposed review candidate, not a published npm release.
