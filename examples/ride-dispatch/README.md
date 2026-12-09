# Ride dispatch: actual local application slice

Portable DynamoDB-backed create, accept, start, complete and cancel
operations use conditional state/version updates and the assigned driver ID.
A trusted application entrypoint must authenticate the actor. This is not
a complete rideshare product, cross-ride driver lock, durable command history,
payments, location tracking, notifications or deployment infrastructure.

## Observations

First run ecosys-d628ce6fff1a4b678c79eb98: CreateTable responded,
then DescribeTable timed out. DeleteTable returned ResourceInUseException;
named table absence unverified. Owned emulator exited. The failed report
and exact first runner snapshot remain in evidence/.

Second run ecosys-437b726ea362410bba9f4778: bounded explicit readiness
polling and scoped cleanup. Readiness sequence READ_TIMEOUT, ACTIVE.
All 23 assertions passed and the named table absence was verified.
44 serial SDK call records plus two separate overlapping SDK update
invocation intervals. Driver-1 won HTTP 200; driver-2 received HTTP 400
ConditionalCheckFailedException. A separate consistent GetItem read
observed one winning assignment. The winning driver completed the ride.
Immediate replay, conflicting creation, invalid location input,
wrong-driver actions, stale versions and terminal regression were checked.
The concurrent loser's recovery read is not counted in the serial trace.

This is one successful two-client overlap on one synthetic ride, not
linearizability under every schedule or driver uniqueness across rides.
Client-side invocation overlap does not establish server scheduling.
Immediate transition replay is limited to the last command. Cancellation
is implemented but not exercised in the live contract. Transport errors
propagate rather than being mislabeled as conditional conflicts.

Native emulator 1.0.322, cached Boto3/Botocore 1.44.20, local account
000000000000, isolated loopback network and disposable PID namespace.
Network isolation is not filesystem confinement. No real AWS was used.
Execution authenticity and production parity remain unverified.

## Reproduce on the reviewed host

Use the existing native emulator and cached SDK setup in the analytics
lab, its documented namespace launcher, a fresh output directory,
and the pinned helper sources. The fixed runner is not a cross-platform
installer or arbitrary command executor.

rides.py is the portable application code; run.py is the local harness.
plan.json is the proposed requirements and operation inventory.
The evidence directory retains exact report bytes and first runner.

    python -B -m unittest discover -s tests -p test_agent_development.py

Unit tests use mocks for call structure and invalid inputs; live
application evidence is separate.
