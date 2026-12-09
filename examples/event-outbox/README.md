# Transactional event outbox: durable event-driven application pattern

This example uses ordinary DynamoDB and SQS SDK operations and does not
depend on Studio. It is a scoped order-fulfillment slice, not a complete
notification or fulfillment platform.

## Design

1. Conditionally commit an order row and a pending outbox row in one
   DynamoDB transaction. Bind the event ID to canonical payload bytes.
2. Publish a known event to SQS before marking it SENT. An interrupted
   relay may send the same payload more than once.
3. Verify an incoming message against the durable outbox payload. Commit
   one effect row and one receipt row in a transaction, then acknowledge
   the message. A matching existing receipt and effect allow a replay
   acknowledgment without another durable effect.
4. Treat inconsistent payloads or records as HOLD; do not acknowledge.
   Unknown transport and transaction failures propagate instead of being
   represented as definite conditional conflicts.

## Actual local observation

Native emulator 1.0.322 and Boto3/Botocore 1.44.20, account 000000000000,
disposable loopback-only Linux network and PID namespaces. Run
ecosys-ed0f999474e645c08bbbd587. Raw SHA-256
5ae16d902024cac359016780a39e622c0e3514fa89477a1697f17b27226dcf97.

31 passing assertions, 79 serial SDK call records (57 DynamoDB, 21 SQS,
one STS), elapsed report time 15.082 seconds. A table-readiness timeout
preceded ACTIVE. Both named queue and table absence checks passed;
owned emulator exited 0.

The two injected interruptions were exceptions raised after successful
SDK responses, not killed processes or lost acknowledgments. Following
the first interruption, the outbox remained pending and retry produced
a second distinct SQS message with the same body. Following the second
interruption, the effect and receipt already existed but the original
message was not acknowledged. The second send and forced redelivery of
the first message each returned REPLAY. A payload mismatch remained
unacknowledged, as confirmed by forced visibility reset and readback.
The harness explicitly deleted that synthetic invalid test message.

A consistent unpaginated scan observed exactly one order, one SENT
outbox event, one effect and one receipt. Two final receive polls found
no visible messages. This is not proof of perpetual queue emptiness.
Producer duplicate and collision controls established the two tested
transaction refusals left no orphan order or outbox row.

## Use via MCP

Ask development_pattern for transactional-event-outbox in the offline
ecosystem companion. The tool verifies the raw report and four source
pins. development_review returns matching pattern evidence for proposed
operations, keeping every new acceptance test NOT_RUN. It can report both
atomic-resource-allocation and transactional-event-outbox for the same
operation. The historical registry totals and base native MCP toolset
are unchanged.

## Limits

Known-event relay only: discovery, durable scheduling, concurrency,
retry budgets and monitoring are unimplemented. No natural timed
redelivery, genuine process termination, lost network reply injection,
or multi-worker stress was tested in this run. The observed effect is a
database row, not an external payment, notification, or exactly-once
delivery guarantee. No caller authentication, tenant isolation, DLQ,
retention policy or production IAM enforcement. The SDK message wrapper
is trusted to supply a valid receipt handle. Network namespace isolation
is not filesystem confinement. Recorded consistency is not independent
execution authenticity or production compatibility. Release remains HOLD.

Use the existing documented isolated native lab and pinned SDK/emulator
with a new evidence directory to reproduce. outbox.py is portable
application code; run.py is the host-specific experiment harness.

    python -B -m unittest discover -s tests -p test_outbox_pattern.py

The eight offline tests include transaction shape, interruption order,
unknown commit handling, payload rejection, raw evidence tamper refusal,
and actual stdio MCP protocol calls. They are separate from live evidence.
