# Agent-native AWS development

**The AI assistant is the primary interface. AWS Emulator MCP is the local
engineering layer. Studio is optional observability, not a second console.**

The objective is portable AWS applications verified locally before separately
authorized cloud-specific testing. Local evidence reduces uncertainty; it
does not guarantee application quality or AWS production parity.

## The engineering loop

1. Understand: define mandatory business invariants, failure behavior,
   security boundaries and measurable acceptance tests.
2. Architect: inventory exact AWS service/operation pairs, data ownership
   and consistency decisions. Distinguish modeled from observed capabilities.
3. Establish the local laboratory: discover connected tools and use
   emulator_doctor and emulator_identity. Never use real AWS credentials
   or endpoints. Broad aws_sdk_invoke requires the isolated Docker lab.
4. Build ordinary AWS SDK application code and infrastructure definitions.
   Inject configuration; separate test harnesses from business logic.
   Run code in a trusted local coding environment, using documented sdk-run
   or the isolated lab. Do not invent a generic execution tool.
5. Challenge business effects, invalid inputs, retries, concurrency,
   authorization and recovery. Independently read durable state.
6. Diagnose and iterate. Preserve failed reports. Creation is not
   readiness, and timeout is not absence. Verify scoped cleanup.
7. Prepare source, dependency locks, IaC, tests and exact evidence.
   Cloud-specific checks and deployment need separate authorization.

## Agent-facing MCP

Connect the existing emulator MCP using the installation guide.
Also connect the offline companion in a local stdio MCP client:

    python -B scripts/ecosystem_mcp.py

development_guide returns the engineering workflow and tool map.
development_review accepts a plan_json string with application,
requirements (id, invariant, acceptanceTest), and operations (service,
operation, requirements). See examples/ride-dispatch/plan.json.

The reviewer validates requirement bindings and looks up recorded
operation observations. Unknown operations stay unknown. All proposed
tests are NOT_RUN. Planning is not execution or approval. The companion
does not execute processes or access the network. Existing registry
evidence and native MCP are unchanged.

Suggested prompt:

> Build my AWS application locally. Use the agent-native development
> guide. Translate requirements into testable invariants, review exact
> AWS operations, implement portable code, run local tests, preserve
> failures and verify cleanup. Do not deploy or call real AWS. Show
> observed results and remaining gaps.

## Example and observability

See [the actual ride-dispatch experiment](../examples/ride-dispatch/README.md).
The optional observer should display measured resource topology,
operations, actor attribution, evidence and failure/cleanup events.
Planned topology must be distinct from observed topology. Never
fabricate agent actions or resource connections.

Next: broader tested AWS contracts, portable multi-service application
building, client connection and a passive topology feed. Studio is
unchanged. Native ChatGPT installation, automatic arbitrary application
execution, production compatibility and security are unverified.

## Reusable atomic allocation pattern

For reservations, bookings and dispatch, ask MCP for development_pattern (pattern_id: atomic-resource-allocation). The [native transaction benchmark](../examples/atomic-allocation/README.md) tests three competing transaction schedules and durable replay with a single-table resource/owner/receipt pattern. Reuse the design and write fresh application-specific tests; do not reuse its verdict. The operation review exposes this evidence separately from the older historical registry.

## Reliable event delivery

[Transactional outbox](../examples/event-outbox/README.md) combines DynamoDB transactions with SQS delivery and durable consumer receipts. Ask development_pattern for transactional-event-outbox. The 31-assertion local experiment tests injected interruptions, duplicate sends, forced redelivery and exact durable state. Reuse the design, not the verdict. New tests remain NOT_RUN; no exactly-once external delivery claim.
