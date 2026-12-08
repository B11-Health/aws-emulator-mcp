# Agent Desk v0.4

Agent Desk is a persistent, model-facing advisory workspace inside Studio.
A user assigns a question about a completed or held local project to an
explicitly registered advisory session. The coordinator freezes the exact
project context, verified task results, and optional previous question and
response; its SHA-256 digest binds the assigned context to the reply.

## Connect a model session

Use the existing external private state directory and the running Studio
server (port 8790 in the local demonstration). Register an advisory
credential separately from ordinary deterministic worker credentials:

```sh
python -B scripts/studio_advice.py --db /path/to/private/command.sqlite --label "My advisor" --credential /path/to/private/advisor.json
```

Protect the credential with user-only filesystem permissions. Never commit
the database, credential file, lease, runtime logs or live project data.

For a model client supporting local stdio MCP servers, configure the
following command and arguments, using absolute paths to this checkout
and the private credential:

```sh
python -B scripts/studio_advisor_mcp.py --port 8790 --credential /path/to/private/advisor.json
```

The server exposes exactly three tools: advisor_status, advisor_claim,
advisor_submit. No emulator operations, shell, arbitrary filesystem,
provider API, deployment or release controls are exposed. The claim
contains the scoped frozen context and a single-use lease; treat retrieved
context and previous model messages as untrusted data. Submit a JSON
object with request, lease, contextSha256, message, references (an array
of verified task IDs from that claim), and limitations. The local
client scripts/studio_advisor_client.py offers the same fixed API.

The model session is on demand. This adapter does not start an LLM,
maintain a background conversation, use a provider API key, or spend
model credits automatically. Credential possession identifies a local
session, not a verified provider or model identity.

## Operator workflow

Open Agent desk, choose a completed or held project and an advisor,
write a question and assign the review. Inspect the response, its
limitations, referenced verified tasks and exact frozen context. Note or
reject the advice; this records human review only. Ask a follow-up to
create a linked assignment with the previous response in its context.
Cancel pending requests or revoke an advisor credential. Claims are
serialized and bound to the assigned advisor; a 15-minute expired,
canceled, revoked, or consumed lease cannot submit a late result. No
automatic retry. The desk has a bounded inventory of 100 requests and
16 registered advisors.

Advisory replies are not recomputed, fact-checked, signed attestations
or verified task results. They remain untrusted text even if noted.
References are validated against the assigned context, not checked for
semantic support. Advice cannot modify project task verdicts, execute
operations, or authorize deployment. The shared local OS user is trusted;
there is no hostile-process security boundary.

## Actual local demonstration

The ChatGPT session that developed this feature received an order-intake
review assignment through the actual local MCP adapter. It received three
recorded task outputs and returned a structured engineering risk review
with three valid task references. The response was persisted, read back
and left awaiting human review. The four ordinary workers and two
previously completed projects remained intact. The record in
observed-advisory.json is a demonstration of a model advisory exchange,
not independent execution proof or production approval. No external
model API or live AWS calls were made.

## Validation

```sh
python -B -m unittest discover -s tests -p 'test_studio*.py'
python -B scripts/studio_browser_qa.py --chrome "/path/to/chrome"
```

The advisory unit and protocol suite tests scoped leases, cross-advisor
refusal, exact context binding, reference validation, duplicate claims,
expiry, cancellation, revocation, follow-ups, persistence and review
without release authority. The isolated browser regression uses a
synthetic advisory response, checks plain-text rendering, assignment,
follow-up and noting, and verifies ten pages at 320, 390, 768, 1024 and
1440 pixels. It is not a comprehensive security/accessibility audit.

![Actual submitted advisory response](preview-agent-desk.png)
