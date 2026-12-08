# Check a worker under duplicate delivery

Run the same business event through two worker processes, then deliver it once more after both have returned. A separate command reads the resulting state. The driver works with any executable, including a Node worker and a Python verifier. Both workers must finish processing the event, or the verifier must wait for a durable completion signal for each submitted attempt.

## Try the DynamoDB example

Start the native MCP emulator and confirm its identity with `emulator_doctor`. On Linux or WSL, use a Python environment with Boto3 installed. The CLI uses the same SDK environment as `sdk-run`, including the emulator credentials and CA. From the repository root:

```sh
node bin/aws-emulator-mcp.mjs app-replay examples/app-replay/credits.json
node bin/aws-emulator-mcp.mjs app-replay examples/app-replay/duplicate-credit.json
```

The first case credits one unit with a DynamoDB conditional update. The second deliberately omits the condition. Its two workers can both exit successfully while the independent reader observes two credits and fails the case. Each case creates its own table and waits for deletion during cleanup.

## Use your application

Create a version 1 case like [credits.json](credits.json) and set `worker` and `verify` to your own argument lists. Place the case in your application’s working directory. Each command starts in the case directory. All commands receive the same random `MCP_REPLAY_ID`. Use it as an idempotency key or pass it through your application's usual input adapter. Choose a verifier that reads the actual business effect, such as the committed ledger balance. A row that gets overwritten with the same value cannot reveal duplicate notifications or payments.

| Step | Expected result |
| --- | --- |
| Optional `prepare` | Create any case-owned fixtures and exit 0. |
| `verify` before invocation | Exit 3 when the business assertion is unmet. An exception or a pre-existing passing result fails the case. |
| Two `worker` processes | Start both before waiting for either. Each exits 0. Process scheduling determines the actual interleaving. |
| `verify` | Read the effects independently and exit 0 when the assertion holds. |
| One late `worker`, then `verify` | Replay exactly the same command and key. Both exit 0. |
| Optional `cleanup` | Release this run's fixtures, including after a partially failed prepare. A cleanup error fails the case. |

Specify `prepare` and `cleanup` together. The per-step deadline defaults to 30 seconds. Set `timeoutSeconds` between 1 and 300 for slower applications. Commands run in the foreground. The runner sends their output to stderr and writes one JSON report to stdout on completion. It includes the case-file hash, unique run ID and exit codes for each observed step. Record the application revision or image digest alongside the report in CI.

The CLI uses the native Linux or WSL emulator and executes trusted commands locally. Agents can discover the case format in the MCP doctor response. The command driver can also run in a team's staging pipeline as `python3 scripts/app_replay.py CASE.json` with a staging-specific identity and test resources. The standalone driver inherits that pipeline's environment. The bundled credit fixture explicitly targets the local emulator. Cloud IAM, triggers and delivery remain separate staging checks.
