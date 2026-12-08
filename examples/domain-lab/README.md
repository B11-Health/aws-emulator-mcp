# Security and infrastructure domain laboratory

Four fixed synthetic experiments against native AWS Emulator 1.0.322 and
Boto3/Botocore 1.44.20. Each uses a separate disposable loopback-only Linux
network namespace, PID namespace, temporary HOME, emulator-issued credentials,
verified TLS and telemetry disabled. No live AWS, external network, real
secrets or downloaded runtime dependencies were used.

## Outcomes

| Contract | Report | Typed assertions | Scoped cleanup observations |
|---|---|---:|---:|
| secrets_lifecycle | PASS | 6 | 1 |
| network_topology | PASS | 8 | 3 |
| container_metadata | PASS | 6 | 2 |
| kms_context | REVIEW | 6 | alias absent; key PendingDeletion |

Secrets Manager: create a synthetic String secret, write a new version,
retrieve AWSCURRENT and AWSPREVIOUS with exact value digests, reject an
absent version stage, verify current unchanged, then force-delete the
synthetic secret and verify DescribeSecret rejects it. This is not automatic
rotation, protected real-secret storage, KMS integration or IAM enforcement.

KMS: create a symmetric key and alias, encrypt/decrypt a fixed synthetic
payload, verify exact plaintext digest, reject wrong context and modified
ciphertext with InvalidCiphertextException, disable key and reject further
encryption with DisabledException. Delete alias and schedule key deletion
with a seven-day pending window. The key state was PendingDeletion, not
permanent absence; the run is deliberately REVIEW although all six typed
behavior assertions and three negative API controls passed. Do not shorten
or bypass deletion semantics. The owned disposable emulator exited cleanly.
No claim of HSM backing, cryptographic implementation strength, actual
tenant isolation or production-grade access control is made.

EC2: create a tagged VPC, subnet and security group; verify the subnet's VPC
and CIDR, authorize a scoped ingress rule, reject duplicate ingress and
observe the rule removal. Cleanup uses scoped filtered lookups and delete
calls. This does not test actual packets, connectivity, traffic enforcement,
network ACLs or compute instances.

ECR/ECS: create an empty repository with IMMUTABLE tag configuration and
an ECS cluster; read back identities, status and empty counts; reject
duplicate repository creation; remove repository and deactivate/delete
cluster. ECS cleanup accepts INACTIVE or MISSING, not necessarily permanent
record absence. No actual image push/pull, tag overwrite, task execution or
container data plane was tested.

All four owned emulator processes exited successfully. Named-resource
absence, logical resource deactivation and pending deletion are distinct
cleanup outcomes.

## Reproduction

From this directory in Linux/WSL, with the pinned preinstalled emulator and
SDK virtual environment and unprivileged namespace support:

```sh
mkdir -p /tmp/mcp-domain-replay
unshare -Urnpf --kill-child --mount-proc -- \
  /home/codeg/.local/share/aws-emulator-mcp-agent-benchmark/venv/bin/python \
  -I -B "$PWD/domain_lab.py" secrets_lifecycle /tmp/mcp-domain-replay
```

Other exact case names: network_topology, container_metadata, kms_context.
KMS intentionally exits with REVIEW. Use a fresh output directory and
preserve historical archive bytes. The trusted runner is not an arbitrary
execution interface. Network/PID isolation is not filesystem confinement.

## Registry v5 and planner

The new manifest pins five archived inputs, with ordered trace and complete
parsed report content validation, expected typed values, source identity
and explicit closure scope. Three passing contracts are added to the
registry. The 18 KMS call records are separately indexed as REVIEW, with
SCOPED_BEHAVIOR_PASSED and KEY_PENDING_DELETION context; they are not
counted as positive primary observations or a fourth passing workload.

```sh
python scripts/ecosystem_registry.py summary
python scripts/ecosystem_registry.py operation kms Encrypt
python scripts/architecture_planner.py secret_version_lifecycle
python scripts/architecture_planner.py vpc_config_lifecycle
python scripts/architecture_planner.py container_control_plane
python scripts/architecture_planner.py kms_context_crypto
```

The last plan returns REQUIRES_LIFECYCLE_REVIEW, not a crypto failure or
a selected passing recipe. Container execution, IAM enforcement, real
relational transactions and Bedrock inference remain separate unmet
requirements. The planner's bounded requirement input now supports up to
512 characters and eight unique catalog IDs, so every advertised recipe
can be expressed without relaxing other MCP string bounds.

```sh
python -B -m unittest discover -s tests -p test_domain_registry.py
python -B -m unittest discover -s tests -p test_architecture_planner.py
```

All claims are historical, exact-snapshot observations. Execution
authenticity and production parity remain UNVERIFIED.
