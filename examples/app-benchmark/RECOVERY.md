# Crash after commit, before acknowledgement

Run a trusted Boto3 worker in a separate Python process against local SQS and DynamoDB. The worker writes one business effect, emits a receipt to the local parent, and exits with code 73 before acknowledging the message. The runner observes the durable effect via MCP server helpers, sets the original message visibility to zero, and launches a second worker. The good worker uses a conditional DynamoDB update; the defective control omits that condition.

The verifier requires the same message ID and body, successful retry, and exactly one durable effect. The defective control must produce two effects, with no other assertion failures. Both variants require named queue/table absence after cleanup.

From the repository root, with the native emulator running and Boto3 installed:

```sh
PYTHONPATH=src python -m aws_emulator_mcp.cli sdk-run -- python scripts/app_recovery.py
python -m unittest discover -s tests -p test_app_recovery.py
```

[Recorded local evidence](evidence/crash-after-commit.json) includes observed values and source SHA-256 hashes. All eight positive assertions passed, the intended duplicate-effect violation was detected, and four named-resource absence checks passed.

Limitations: explicit process exit is a controlled crash simulation; visibility is reset deliberately rather than waiting for natural expiry. The immediate receive is not a proof of queue-wide absence. This is not OS-enforced sandboxing, a real payment system, a concurrency stress test, or production AWS parity.
