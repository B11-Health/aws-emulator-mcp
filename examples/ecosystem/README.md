# AWS Ecosystem Intelligence Registry (experimental)

This source-checkout prototype consolidates the recovered AWS-ECOSYSTEM-01
Astra work, a separate native coverage audit, and a new EventBridge-to-SQS
routing experiment. It is not an AWS compatibility certification.

## Query the capability inventory without contacting AWS

From the repository root with Python 3.10+:

```sh
python scripts/ecosystem_registry.py summary
python scripts/ecosystem_registry.py discover --query compute --limit 20
python scripts/ecosystem_registry.py discover --service lambda --query Invoke
python scripts/ecosystem_registry.py operation events TestEventPattern
python scripts/ecosystem_registry.py service bedrock
python scripts/ecosystem_registry.py workloads
python scripts/ecosystem_registry.py catalog
```

Registry v6 adds the [analytics and stream laboratory](../analytics-lab/README.md): 142 distinct recorded operation pairs, 126 primary trace pairs, 122 successful primary responses across 22 SDK identifiers, 19 passing scoped scenarios, 145 assertions and 40 scoped cleanup observations. Native Athena query submission failed twice; the host-mediated SQLite pipeline is explicitly separate. The REVIEW index now contains 282 call records.

Registry v5 adds the [security and infrastructure domain laboratory](../domain-lab/README.md): 121 distinct recorded operation pairs, 106 in the primary index, 103 successful primary responses, 17 passing scoped scenarios, 115 typed assertions and 34 scoped cleanup checks. KMS crypto behavior passed but remains REVIEW with pending key deletion; its 18 calls are indexed separately, bringing REVIEW calls to 240.

Registry v4 adds the [adaptive architecture planner](../adaptive-lab/README.md) and a passing host-mediated order contract. There are 92 distinct recorded operation pairs including REVIEW attempts, 85 in the primary trace index, 82 with successful primary responses, 14 passing scoped scenarios, 95 assertions and 28 named-resource absence checks. The 222 REVIEW calls are exposed separately and do not increase the primary response counts.

Registry v3 adds a separate [serverless laboratory](../serverless-lab/README.md): 82 recorded operation pairs, 79 with successful responses, 13 scoped passing scenarios, 64 recorded assertions, and 23 named-resource absence checks. Seven new REVIEW reports remain visible but are not promoted. The earlier two archives remain unchanged.

The original v1 archive recorded the following historical counts.
The v2 registry additionally loads the separate [infrastructure lab](../infrastructure-lab/README.md): 80 distinct recorded operations, 77 successful response pairs, 12 scoped scenarios, 54 assertions, and 20 named-resource absence checks. The original archive remains unchanged.

The frozen inventory enumerates 456 SDK identifiers and 20,786 operations
from Botocore 1.44.20. Evidence is from native emulator 1.0.322 only. The
registry recognizes 54 distinct service/operation pairs with recorded call
attempts, including 51 with successful responses, across 20 SDK identifiers.
The remaining 20,732 operations lack call-trace observations in this registry.
These are *snapshot-specific observations*, not an AWS-wide coverage percentage.
The nine scoped scenario records include overlapping SSM, Logs and EventBridge
tests from different experiments. They contain 28 recorded assertions and 14
named-resource absence checks, not 28 independent complete application tests.

Service categories are a curated subset; other modeled identifiers are
explicitly uncategorized. The catalog contains all modeled identifiers.

## Read-only MCP companion

Launch `python scripts/ecosystem_mcp.py` as a separate stdio MCP server,
with an absolute path to this source checkout in the client configuration:

```json
{
  "mcpServers": {
    "aws-ecosystem-registry": {
      "command": "python",
      "args": ["ABSOLUTE_PATH_TO_REPO/scripts/ecosystem_mcp.py"]
    }
  }
}
```

The five registry tools are:
`ecosystem_summary`, `ecosystem_discover`, `ecosystem_service`,
`ecosystem_operation`, and `ecosystem_workloads`. Discovery has an explicit
offset and a maximum page of 100 results. The existing MCP dispatcher is reused
in a dedicated process with its tool and function maps replaced, so the
execution tools are unavailable in this process. A Python audit hook rejects
common network and child-process actions; it is not an OS sandbox.
The companion does not need an emulator, Docker, SDK packages or cloud
credentials. It is a source-checkout developer tool, not a change to the
installed default MCP or npm package.

## Interpreting the evidence

| Operation status | Meaning |
|---|---|
| modeled_unprobed | SDK model exists; no recorded call trace in this snapshot |
| observed_response | One or more successful HTTP responses in the archived traces |
| mixed_observations | Successful and unsuccessful recorded calls; inspect inputs/errors |
| observed_non_success | Only non-success observations; inspect exact error class |

An expected not-found error is not evidence that an operation is unsupported.
An explicit not-implemented error is kept separately in the observation counts.
Successful stateful, cross-service and workflow-runtime assertions are tracked
at scenario level, not generalized to every operation in a service. Native
prototype cases with boolean checks but no raw call trace are explicitly
marked as such. Execution authenticity, production parity and OS-level
isolation remain unverified.

## Recovered evidence and new routing proof

The manifest pins the exact bytes of the 23 archived inputs and is itself
pinned by the registry source. Original Astra source revisions and all five raw
reports are preserved. The independent cleanup observer binds both original
report hashes and six absence checks per report. A subsequent passing report
does not erase earlier failures. The frozen inventory can be independently
regenerated offline with the recovered inventory generator and the same
installed SDK.

The new EventBridge test configured a dedicated event bus, rule and SQS target,
submitted a draft event and an approved event, and checked that only the
approved marker appeared within five bounded receive calls. Nine assertions
and four scoped cleanup checks passed. This does not prove exactly-once
delivery or IAM enforcement. The initial attempt stopped because it assumed
a loopback-shaped queue identifier. The emulator returned an AWS-shaped
identifier; the real request destination was still constrained by the
reviewed HTTPS/socket guard. The initial queue was subsequently removed
after its ARN was checked, and its absence was verified. The original
blocked report, URL diagnostic and cleanup report are retained; the inline
URL diagnostic's calls are excluded from promotion because its separate
source was not archived.

The Astra diagnostic also records four rejected EventBridge TestEventPattern
inputs using +00:00 and four successful Z-formatted inputs. This is an
observed input-subset limitation, not a proven deviation from live AWS.

## Next portfolio

| Domain | Next evidence gate |
|---|---|
| Serverless | Lambda-to-API-Gateway integration and deployed-stage routing; direct Lambda invocation and MOCK tests now recorded separately |
| Containers | ECR/ECS resource lifecycle; distinguish registration from task execution |
| Relational | RDS metadata and an actual SQL transaction if local data plane exists |
| Security | Scoped KMS and IAM semantics, synthetic secrets only |
| Infrastructure | CloudFormation create/update/delete and independent resource inspection |
| Analytics | Glue catalog/Athena query if local implementation supports it |
| AI/ML | Bedrock-runtime inference only if a real local inference backend is available |

These are proposed tests, not observed capabilities.

## Regression tests

```sh
python -B -m unittest discover -s tests -p "test_ecosystem*.py" -v
```

The registry validates manifest/source byte consistency, scenario-specific
expected values, cleanup scope, report identity and the recorded outcome
classes. It is a historical consistency index, not a general untrusted
evidence ingestion system or signed execution attestation. The source checkout
must be trusted. Archive inputs use exact Git bytes across operating systems.

## Architecture planning (v0.6.0)

The companion also exposes architecture_catalog and architecture_plan. See the [adaptive laboratory](../adaptive-lab/README.md) for explicit host permission, no implicit composition, and production parity gates. Version 0.6.0 exposed seven read-only tools in total.

## Application factory

The [local application factory](../application-factory/README.md) explicitly prepares, launches and verifies two fixed recipes, with portable evidence bundles. It does not expand coverage counts or establish authenticated execution.


## Diagnostic intelligence (v0.7.0)

Version 0.7.0 exposed nine read-only tools, including diagnostic_catalog and diagnostic_review. See [diagnostic MCP](../healing-lab/MCP.md). Historical recommendations do not authorize repairs.


## Application portfolio (v0.8.0)

The companion exposes twelve read-only tools, including application_catalog, application_evidence and application_assess. See [the business application portfolio](../app-benchmark/PORTFOLIO.md). No execution authority or production readiness is implied.


## Visual workspace: Studio

See [AWS Emulator Studio](../studio/README.md) for the local evidence-backed engineering workspace and Mission Control. Live autonomous agent connections and deployment remain unimplemented.
