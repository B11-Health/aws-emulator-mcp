# Serverless integration laboratory

These experiments extend the historical ecosystem registry on emulator
1.0.322 and Boto3/Botocore 1.44.20. Every invocation uses a disposable
loopback-only Linux network namespace, PID namespace, fresh temporary HOME,
emulator-issued synthetic credentials, verified TLS and telemetry disabled.
This is not filesystem isolation or live AWS parity.

## Recorded outcomes

| Experiment | Verdict | Observed behavior |
|---|---|---|
| Lambda with direct TLS DynamoDB write, first attempt | REVIEW | DescribeTable read timeout; DeleteTable ResourceInUseException; resource absence not verified |
| Lambda storage, bounded readiness retry | REVIEW | Table ready; function invocation Runtime.ImportModuleError; all three scoped resources absent |
| Lambda storage, diagnostic | REVIEW | Missing Python _ssl extension; all three scoped resources absent |
| Gateway AWS_PROXY, first attempt | REVIEW | Nine assertions pass; cleanup name lookup rejected pagination field; API absence unverified |
| Gateway AWS_PROXY, corrected cleanup | PASS | Ten typed assertions; 201 for both orders, 400 for invalid quantity; exact API ID, Lambda and role absence verified |
| Step Functions optimized Lambda task | REVIEW | CloudFormation table provisioned; first execution FAILED with Lambda.AWSLambdaException; five scoped absence checks verified |
| Step Functions direct Lambda ARN task | REVIEW | Same execution failure; table absence not verified after stack deletion |
| Step Functions DynamoDB task alone | REVIEW | First execution FAILED with DynamoDB.AmazonDynamoDBException; four scoped absence checks verified |

All eight reports record successful owned-emulator process exit. This is
separate from named-resource cleanup. The failures do not establish a
general service-wide unsupported verdict or prove the root cause of workflow
service integrations. Neither failed workflow performs a verified durable
order write. The network-capable handler was not made to skip TLS validation.

The successful gateway test uses actual Lambda code, not a MOCK response.
It invokes the REST API method with TestInvokeMethod, not a deployed stage.
IAM metadata and permission registration are not evidence of authorization
enforcement. The fixed business handler is intentionally pure computation.

## Reproduce the passing contract

With the pinned locally installed emulator, cached SDK virtual environment,
Linux/WSL user/network/PID namespace support and iproute2, from this directory:

```sh
mkdir -p /tmp/mcp-serverless-replay
unshare -Urnpf --kill-child --mount-proc -- \
  /home/codeg/.local/share/aws-emulator-mcp-agent-benchmark/venv/bin/python \
  -I -B "$PWD/orchestration_lab.py" gateway_compute /tmp/mcp-serverless-replay
```

The archived source revisions preserve the earlier review attempts. Do not
rerun them against the shared emulator or rewrite historical evidence.
They require the same trusted local environment; the archive is not an
execution interface for arbitrary code. The other fixed diagnostic runners
and exact report references are available in the manifest.

## Registry v3

`scripts/serverless_registry.py` pins 17 archived inputs (nine sources,
eight reports), verifies the runner/helper and handler ZIP hashes, exact
typed business results, the complete ordered passing trace, and cleanup
scope. The seven REVIEW results remain visible with explicit failure and
cleanup metadata but are not promoted into passing workloads or counted as
new successful operation observations. The older two archives remain intact.

Q-06 independently reproduced the old protocol fixes and found that
unordered trace checks could overlook deleted or reordered observations.
The older infrastructure traces now also have exact ordered frozen
digests. This protects those specific snapshots, not arbitrary new evidence
or runtime execution authenticity. The old Gateway MOCK listing predicate
remains historical; the new proxy runner uses exact resource ID deletion
and absence lookup, with bounded pagination for reconciliation.

From the repository root:

```sh
python scripts/ecosystem_registry.py summary
python scripts/ecosystem_registry.py operation lambda Invoke
python scripts/ecosystem_registry.py operation stepfunctions StartExecution
python scripts/ecosystem_registry.py workloads
python -B -m unittest discover -s tests -p test_serverless_registry.py
```

Production parity and execution authenticity remain UNVERIFIED.
