# Isolated infrastructure and computation lab

This extension to the ecosystem registry records three fixed, synthetic
experiments against AWS Emulator 1.0.322 (commit
7753983c6e495ec3612695b1336bf4936fc7b7fd) and Boto3/Botocore 1.44.20.
It does not test live AWS.

## Observed results

| Case | Typed assertions | Scoped absence checks | Meaning |
|---|---:|---:|---|
| lambda_compute | 11 | 2 | Upload Python ZIP; exact pricing outputs for two inputs; invalid quantity produces function error; missing function rejected; delete function and role |
| cloudformation_stack | 8 | 3 | Create SNS topic and SQS queue via stack, verify child APIs and message, update queue visibility from 30 to 43 seconds, reject malformed template, delete stack and verify child absence |
| gateway_mock | 7 | 1 | Create REST API/resource/method/MOCK integration, invoke with TestInvokeMethod, verify HTTP 200 and synthetic response body, reject missing resource, delete API |

Negative API calls are additionally recorded in the operation traces.
The CloudFormation case checks child resources directly; it never deletes
them separately to conceal a stack deletion failure. The API Gateway case
does not invoke a deployed stage or Lambda, nor test authorization.

## Reproduce in a disposable Linux namespace

Historical source `isolated_lab.py` uses the preinstalled emulator binary
at `/home/codeg/.local/bin/aws-emulator` and the recovered reviewed Astra
helper. The recorded host used the existing cached SDK virtual environment.
Adjust the absolute binary path only in a separate copy and regenerate
evidence if reproducing on another host. Do not rewrite the archived reports.

The experiment requires Linux/WSL with unprivileged user, network and PID
namespaces, iproute2, and the pinned locally installed emulator and SDK.
No package downloads or Docker were used. From this directory in WSL,
create a new output directory for each invocation, then run:

```sh
mkdir -p /tmp/mcp-infra-replay
unshare -Urnpf --kill-child --mount-proc -- \
  /home/codeg/.local/share/aws-emulator-mcp-agent-benchmark/venv/bin/python \
  -I -B "$PWD/isolated_lab.py" lambda_compute /tmp/mcp-infra-replay
```

Repeat with `cloudformation_stack` or `gateway_mock`.
The runner requires PID 1, only the loopback interface and no main-table
network routes; it uses a new temporary HOME, fresh emulator credentials,
telemetry off, local TLS and the synthetic STS account. The original
shared emulator is not used. The runner terminates only its owned emulator
process; the disposable PID namespace ends when its init process exits.

This is network and process namespace isolation, not filesystem confinement,
a hardened sandbox for hostile code, or evidence of production security.
The fixed handler is trusted, pure arithmetic, and performs no I/O. Only
the reviewed workload is supported. No IAM enforcement, AWS compute
environment parity, or comprehensive service support is asserted.

## Evidence registry v2

The second manifest pins five inputs, independently of Astra's original
23-file archive. `scripts/infrastructure_registry.py` validates the
manifest, runner/helper/handler ZIP fingerprints, namespace observations,
expected typed values, fixed operation/phase/status traces and exact
cleanup scope. The prior archive remains unchanged.

```sh
python scripts/ecosystem_registry.py summary
python scripts/ecosystem_registry.py operation lambda Invoke
python scripts/ecosystem_registry.py service cloudformation
python scripts/ecosystem_registry.py workloads
python scripts/ecosystem_mcp.py
```

These historical checks do not authenticate execution. The fixed reviewed
snapshots are not an automatic promotion mechanism for arbitrary new
agent-submitted reports. The MCP companion remains read-only.

## Offline regressions

```sh
python -B -m unittest discover -s tests -p "test_ecosystem*.py"
python -B -m unittest discover -s tests -p test_infrastructure_registry.py
```

The companion also rejects lone Unicode surrogates, nonfinite JSON numeric
values, and overlong tool strings, and emits UTF-8 protocol output on Windows.
