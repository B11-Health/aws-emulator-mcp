# Reliability Studio: one reviewed contract, one command, one evidence dashboard

An independent, local-first tooling layer for cloud developers and AI agents. The objective is a reproducible test of what happens when cloud application work is interrupted, not a claim that an emulator replaces AWS validation.

## Start here

Install the package from this reviewed checkout (`npm install -g .`) or invoke `node bin/aws-emulator-mcp.mjs` directly. The new entrypoint is:

```sh
aws-emulator-mcp verify reliability-profiles/self-healing-order.json
```

This is a **read-only** plan. It shows the stable developer-defined contract ID, profile byte hash, reviewed source digests, exact engine identity and required invariants. It does not start an engine or execute source. The contract ID (`order-self-heal.v1`) remains stable across repeated verification attempts; a distinct run ID and immutable profile hash distinguish attempts and revisions. This is an evidence identity, not automatic production event deduplication.

To run the proven native fixture, use disposable x86_64 Linux or WSL:

```sh
bash compatibility-lab/fetch_verified.sh 1.0.1413 /tmp/verify-engine
python3 -m venv /tmp/verify-sdk
/tmp/verify-sdk/bin/pip install -r compatibility-lab/requirements.txt
aws-emulator-mcp verify reliability-profiles/self-healing-order.json --run \
  --engine "$(cat /tmp/verify-engine/binary.path)" \
  --python /tmp/verify-sdk/bin/python --out ./verification-run
```

Open `verification-run/dashboard.html` in a browser: metrics, reviewed architecture, worker timeline, expected versus observed state, engine and evidence identity, cleanup disposition and explicit scope. `verification-run/verification.json` is available to the agent/CI. The output directory must be new. Valid local contract pass exits zero; HOLD exits nonzero. An incomplete runtime or verifier error cannot become green. No deployment authorization is granted.

## Your existing trusted app (preview integration)

The existing `app-case` Docker flow supports a developer-owned Python `handle(clients, inputs)` and an independent reviewed JSON case. The new entrypoint adds an explicit profile to make it reproducible. It is not an arbitrary-source server, automatic repair framework, or whole-repository test discovery.

With handler and case in the same local directory:

```sh
aws-emulator-mcp verify init my-handler.py my-case.json --contract-id my-order.v1 \
  --engine-version 1.0.1413 --out my-profile.json
aws-emulator-mcp verify my-profile.json
aws-emulator-mcp verify my-profile.json --run --allow-trusted-app --out ./app-verification
```

Use `app-case-inspect` for the existing parse-only onboarding. The profile binds exact file bytes, every named independent state check and the expected emulator version. The `init` command writes only the profile, never imports your source. A trusted app run explicitly opts in to the existing local Docker-isolated handler path; the verifier makes immutable temporary copies of reviewed bytes and demands the underlying case evidence and cleanup. Do not run untrusted code. Do not add arbitrary application source execution to PR jobs. The bundled `reliability-profiles/trusted-handler/verify-fixed.json` is a planning example. This new wrapper's native profile and read-only trusted-app planning/refusal controls were tested; full trusted-handler Docker execution through the wrapper remains unverified in this runner (Docker unavailable). The existing app-case implementation is not changed.

## CI integration

`.github/workflows/reliability-verify.yml` defines a read-only-token, hosted Ubuntu pull-request/manual workflow for **only the fixed native profile**. It runs the local CLI and uploads JSON + HTML output; HOLD causes a failed job. It has no deployment or branch-protection rights. To require it at merge, a repository administrator must separately configure the check as required after reviewing the workflow. This workflow was validated through its actual local Node entrypoint and negative controls, not submitted to or run on GitHub Actions. The workflow is proposed for review; a hosted check is required before a CI pass is claimed.

## Observed native result

The real `verify` entrypoint passed the signed v1.0.1413 fixture: 34/34 checks, 1 caller submission, four worker crash exits, 4 contenders, two physical SQS messages, one durable effect, and verified table/queue cleanup. The reviewed gate still treats local evidence as neither independent execution attestation nor release authority. The dashboard intentionally reports HOLD if source/build hashes drift, run output is absent, invariant checks fail, or cleanup is incomplete.
