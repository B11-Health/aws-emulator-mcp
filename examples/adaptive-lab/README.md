# Adaptive cloud architecture planner (experimental)

Registry v4 adds one reviewed host-mediated order-processing recipe and a
deterministic offline planner. The planner selects a single reviewed recipe
that covers every requested capability, subject to explicit architecture
constraints. It never executes, deploys, or certifies a production application.

## Reproduce the host-mediated order proof

The fixed synthetic application uses API Gateway TestInvokeMethod with
AWS_PROXY to invoke a real Lambda handler. A trusted host coordinator validates
its result, then calls DynamoDB PutItem with attribute_not_exists(id).
CloudFormation provisions the table. The host independently reads the complete
small table through the SDK after each request. Two sequential orders persisted,
a duplicate returned 409 and preserved the original, and an invalid quantity
returned 400 with no new record. The run recorded 31 typed assertions and five
scoped absence checks; the owned emulator exited successfully.

This is explicitly NOT Lambda-to-DynamoDB networking, Step Functions
orchestration, a deployed HTTP endpoint, concurrent workload or crash-recovery
proof. The adapter introduces a trusted host runtime and a separate storage
write; it cannot substitute for an AWS-native requirement without approval.
The test does not prove behavior across ambiguous commit or process failure.
No IAM enforcement, filesystem sandboxing, or production parity is claimed.

With the pinned preinstalled emulator, cached SDK and Linux namespace support,
run from this directory with a fresh output folder:

```sh
mkdir -p /tmp/mcp-adaptive-replay
unshare -Urnpf --kill-child --mount-proc -- \
  /home/codeg/.local/share/aws-emulator-mcp-agent-benchmark/venv/bin/python \
  -I -B "$PWD/host_order_lab.py" /tmp/mcp-adaptive-replay
```

The archived report and runner are pinned by the manifest, together with
validated hashes of the reused earlier runner, helper and handler. Do not
rewrite the historical report or expose this as an arbitrary execution tool.

## Planner examples

From the repository root:

```sh
python scripts/architecture_planner.py --catalog
python scripts/architecture_planner.py gateway_lambda_test,order_persistence,duplicate_rejection
python scripts/architecture_planner.py gateway_lambda_test,order_persistence,duplicate_rejection --allow-host
python scripts/architecture_planner.py gateway_lambda_test,order_persistence --allow-host --target production
python scripts/architecture_planner.py workflow_lambda_task
python scripts/architecture_planner.py event_filter_delivery,order_persistence --allow-host
python scripts/ecosystem_registry.py operation stepfunctions StartExecution
```

All requirement IDs are mandatory, unique and selected from the catalog. No
implicit combination of separate passing tests qualifies as an end-to-end
architecture. Host-mediated recipes are disallowed by default. Allowing one
permits a local design recommendation only, not execution or deployment.
The planner binds each positive recipe to a reviewed workload ID, scope,
report, assertion and cleanup counts, and returns the snapshot manifests.

| Verdict | Meaning |
|---|---|
| RECORDED_LOCAL_FIT | One reviewed historical recipe covers every requested capability under the constraints |
| REQUIRES_HOST_APPROVAL | A matching host-mediated recipe exists, but host mediation was not allowed |
| BLOCKED_BY_RECORDED_FAILURE | A matching proposed recipe has relevant archived integration failures |
| REQUIRES_TESTING | A matching proposed recipe lacks passing workload evidence |
| NO_SINGLE_RECIPE | No single reviewed recipe covers all requested requirements |
| PRODUCTION_PARITY_UNVERIFIED | Production selection is withheld regardless of local fit |

The planner is a curated contract selector, not an arbitrary application
synthesizer. A historical fit is not a fresh test result or authorization.

## Read-only MCP companion v0.4.0

The existing companion adds two tools: architecture_catalog and architecture_plan.
Example arguments for architecture_plan:

```json
{
  "requirements": "gateway_lambda_test,order_persistence,duplicate_rejection",
  "allow_host": true,
  "target": "local"
}
```

The companion remains offline, with exactly seven read-only tools. AWS
execution tools are not available through it.

## QA and negative evidence

Q-07 independently reviewed the preceding serverless archive. Registry v4
indexes 222 call records from seven REVIEW reports separately from the primary
trace index, including three HTTP-successful StartExecution calls whose
workflow runs failed. Operation results expose reviewCounts and
reviewObservations with run-level execution, business and cleanup context.
These calls are not counted as additional successful workload evidence.
The parsed frozen report content is also pinned against in-memory mutation,
in addition to the byte-level manifest. This does not implement generic
validation or authentication of arbitrary newly submitted evidence.

The workflow integration exceptions have unresolved root causes. Failure
reports do not establish absence of partial effects before cleanup. The
planner retains these limitations instead of labeling the entire services
unsupported.

```sh
python -B -m unittest discover -s tests -p test_architecture_planner.py
python -B -m unittest discover -s tests -p "test_ecosystem*.py"
```

## v5 extension

The [domain lab](../domain-lab/README.md) adds narrow secrets, VPC and container control-plane recipes, plus REQUIRES_LIFECYCLE_REVIEW for the KMS contract. The planner accepts up to 512 characters and eight unique mandatory requirement IDs. All advertised recipes are now representable. No change to the archived adaptive experiment.
