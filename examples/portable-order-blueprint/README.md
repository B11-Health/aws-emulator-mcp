# Portable order intake blueprint

A shared, strict business handler with two storage adapters: actual SQLite
for offline local development and a candidate Boto3 DynamoDB adapter for
AWS Lambda. This is an extension of the historical host-mediated order
lab, not evidence that native Lambda-to-DynamoDB calls now work on the
emulator or AWS. The AWS artifact is a deployment candidate with HOLD
status, not a deployable release certification.

## Local development

Python 3.10+ with its standard library is sufficient for the local CLI.
Use a new database path in an operator-owned directory:

```sh
python examples/portable-order-blueprint/local_order.py --db orders-local.db init
python examples/portable-order-blueprint/local_order.py --db orders-local.db submit --id order-1 --quantity 2
python examples/portable-order-blueprint/local_order.py --db orders-local.db submit --id order-1 --quantity 9
python examples/portable-order-blueprint/local_order.py --db orders-local.db inspect
```

The first submission returns 201 (850 cents). The second returns 409 and
does not replace the original. Inspect returns the persisted rows.
Initialization refuses to overwrite an existing database.

## Request and response contract

The API Gateway HTTP API v2.0 adapter accepts POST /orders, JSON content
type, an unencoded body of at most 4096 UTF-8 bytes, and exactly two
fields: an ASCII order ID (1-64 characters) and integer quantity (1-10).
The fixed synthetic unit price is 425 cents. Duplicate JSON keys,
nonfinite values, extra fields, malformed encoding, bool/float quantities
and unexpected event shapes are rejected before storage.

201 means the adapter acknowledged a write. 400 means invalid input.
409 means the ID already exists; it does not prove the existing order
matches the submitted payload. 503 means the outcome is unknown: a write
might have committed before a transport error. Do not automatically issue
a different ID; retry the same ID, and reconcile a conflict with an
authorized read of the original record. This blueprint has no public
read endpoint or reconciliation service. It is single-tenant and uses
synthetic orders, not payments or real customer information.

## AWS candidate

The JSON CloudFormation template describes nine resources:

- DynamoDB table with an ID hash key, on-demand capacity, encryption,
  point-in-time recovery and explicit Retain policies.
- Lambda function, explicit role, and pre-created log group with retention.
- HTTP API, AWS_PROXY integration, AWS_IAM-authenticated POST /orders
  route, default stage, and exact route-scoped Lambda invoke permission.

The role policy allows PutItem only on the named table plus log stream
writes scoped to the function's log group. No caller identity is granted
execute-api permission by this template. This is a static scope review,
not tested IAM enforcement. The endpoint is a proposed authenticated AWS
HTTP route, not a privately networked endpoint. The function does not
authenticate arbitrary directly invoked event objects; control who can
invoke it. The template retains the table on deletion/replacement, which
requires an operator cleanup and cost plan.

The source ZIP does not contain boto3 or its transitive dependencies.
The two SDK versions in runtime-requirements.txt were exercised with the
cached SDK. They are not a resolved, hashed runtime dependency lock.

## Build an immutable source candidate

From the repository root, use a fresh output directory:

```sh
python scripts/build_portable_order.py build --out candidate-order
python scripts/build_portable_order.py verify --out candidate-order
```

This writes source-only.zip, template.json, runtime-requirements.txt,
and manifest.json. The ZIP contains exactly the core and Lambda adapter,
with fixed timestamps and uncompressed entries. Both operating systems
produced the same ZIP digest:
0e7eecf5e5207f790a5beb557ddf8dc672852fb490d94d001843f205f39a48f3.

The verifier compares exact bytes to the trusted source checkout.
The structural template gate rejects a broadened role, missing route
authorization, broad invoke permission, mutable artifact reference,
wrong table key or runtime, altered retention and extra resources.
It is not CloudFormation schema validation or cryptographic attestation.
The builder never uploads, deploys, provisions or calls AWS.

## Recorded local validation

reference/observed-local.json records a real local CLI execution, including
201, 409, 400, 201 and exact durable rows. The unit tests separately
exercise eight simultaneous-start SQLite requests for one ID: exactly one
201, seven 409, and one matching row. A simulated lost reply after an actual
SQLite commit leaves one durable record after a same-ID retry.

The cached Boto3/Botocore 1.44.20 Stubber tests check the exact conditional
PutItem request, error mappings, lazy initialization, and execution of
the handler imported from the actual source ZIP, without network calls.
Stubbed responses are not observed AWS responses. Neither local SQLite
contention nor a stubbed transport failure proves DynamoDB concurrency,
native Lambda networking, AWS IAM authorization or cross-service recovery.

```sh
python -B -m unittest discover -s tests -p 'test_portable_order*.py' -v
```

## Production gate: HOLD

Before any authorized deployment, resolve and vendor all dependencies
with verified hashes; independently validate the exact template against
AWS schemas and the target runtime; then test a deployed authenticated
HTTP route, real native conditional writes, separate IAM allow/deny
principals, contention, uncertain commits, cost/retention and rollback.
The historical native Lambda network dependency failure remains a
recorded limitation. This blueprint makes the migration contract explicit,
not magically verified. No live AWS or emulator calls were made here.
