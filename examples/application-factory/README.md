# Proof-carrying application factory (local prototype)

Two fixed executable recipes, using the v6 capability registry and the
previously reviewed native emulator 1.0.322 / SDK 1.44.20. The launcher
does not accept arbitrary scripts, service operations, endpoints or live AWS.

## Contract lifecycle

1. Prepare a contract with mandatory catalog requirement IDs. The planner
   must select one reviewed executable recipe; no implicit composition.
2. Review the complete contract and retain its exact SHA-256 independently.
   Host mediation is false by default. The digest argument is a local
   operator approval check, not authenticated user authorization.
3. Execute explicitly in Linux/WSL with that digest and a new output directory.
   The launcher checks the ten-minute validity window, pinned binary, copies
   three reviewed runner/helper files into a private temporary source tree,
   launches a bounded 25-second loopback/PID namespace, and preserves a
   receipt plus raw report.
4. Verify offline with the independently retained contract digest. The
   verifier reconstructs the contract, validates the actual report against
   the reviewed typed assertions, checks dynamic run/sequence IDs, ordered
   call trace (only bounded polling may vary), cleanup and process exit,
   source and binary bindings, and the recorded launch time window.

The verifier may run on Windows or Linux, without emulator or SDK packages.
The launcher requires the known local WSL paths, Python 3.11+,
preinstalled pinned binary/SDK, iproute2, and unprivileged namespaces.

## Commands

From repository root (use a fresh output location for each attempt):

```sh
python scripts/application_factory.py prepare \
  --requirements stream_lake_sql,identical_event_replay,local_sql_rollback \
  --allow-host --out /tmp/analytics-contract.json
```

Review the contract and use its displayed SHA-256 as the external approval
argument. In the authorized local Linux environment:

```sh
python scripts/execute_factory.py \
  --contract /tmp/analytics-contract.json \
  --approve-sha256 REVIEWED_CONTRACT_SHA256 \
  --out-dir /tmp/analytics-bundle

python scripts/application_factory.py verify \
  --bundle /tmp/analytics-bundle \
  --expected-contract-sha256 REVIEWED_CONTRACT_SHA256
```

For the native Kinesis readback recipe, use
`--requirements stream_ordered_readback` without host approval.
Mandatory Athena or RDS requirements cannot be replaced with SQLite.

## Recorded fresh bundles

The two actual runs below were produced using the launcher and separately
verified by offline CLI processes on Windows and WSL. The contract digests
are recorded here outside their bundles for reproducibility, not as a
signature or an independently authenticated authorization.

| Bundle | Contract SHA-256 | Assertions | Cleanup |
|---|---|---:|---:|
| evidence/stream | 8fe115b8d7ca7fedd1597e656f5d3c92f300772a8b3b3ca0a67db7b8c0cef9dd | 11 | 1 |
| evidence/analytics | 802cbfb29b9112852b76a95c22ba529a33e12cca72a7a978cc4e3f3e0ca338ba | 19 | 5 |

Verify historical bundles with these exact digests on this source version.
Contracts are source-version-bound; later code changes require newly
prepared contracts and fresh executions. Their execution window is checked
against the recorded launch, not the current verification date.
No expansion of registry v6 counts: these are new executions of existing
recipes, not new service-operation coverage.

## Scope and independent QA limitations

PASS means fresh recorded local contract consistency only. The runner,
local launcher, checkout and host clock are trusted. A nonce and a digest
are not proof of freshness, user identity, or a cryptographic signature.
The output directory is exclusive, but there is no atomic global nonce
consumption ledger, authenticated authorization, external attestor, or
independent live observer. A fabricated consistent report could still pass.
The report does not embed a verifier-issued challenge. The source staging
reduces path substitution risk, but same-user races, mutable binary/SDK
dependencies and filesystem isolation are not fully addressed. Do not use
this prototype as an autonomous deployment or production acceptance gate.

Q-10 independently reviewed the previous analytics runners. The new verifier
rejects descending sequence receipts, but the original runner does not test
complete shard pagination or bounded trailing arrivals; its negative SQLite
test does not prove that the first insert succeeded before the second failed.
The final S3 empty listing does not verify pagination completeness, and
structured JSON comparisons do not establish exact serialized event/output
bytes. Athena negative failure classification is unresolved. These runner
gaps require new instrumented contracts, not retroactive changes to the
archived reports. The verifier requires exit code zero even if a producer
reports PASS on nonzero exit. No exactly-once, crash-recovery, concurrent
producer, live AWS parity, or authorization-enforcement claim.

```sh
python -B -m unittest discover -s tests -p test_application_factory.py
```

## Local supervisor experiment

See the [supervisor lab](../supervisor-lab/README.md) for external single-use ledger and signed evidence statements. This does not establish independent execution proof or human identity.
