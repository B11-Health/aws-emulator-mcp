# AI-requested native experiments (Studio v0.6)

The AI can request a fixed Kinesis experiment; the local operator reviews
and runs it. Chat does not gain general shell, filesystem, emulator or
deployment execution authority.

## Try it on the reviewed development host

Start Studio with the existing external private SQLite state database.
Connect a trusted local stdio MCP client to:

    python -B scripts/studio_chat_mcp.py --port 8790 --allow-lab-requests

Without --allow-lab-requests the request-creation tool is absent.
Ask your AI:

> Request the reviewed Kinesis stream-readback experiment. Show me the
> request contract and digest. Do not approve or execute it yourself.

The new studio_request_lab tool creates a ten-minute pending ticket.
studio_lab_requests lists ticket state and the exact contract. You can
also request or cancel a pending ticket in Studio's Native lab page.
No browser or MCP action can approve or launch it.

Review the exact contract and copy the local approval command shown in
Studio, replacing PATH_TO_YOUR_STATE_DB with your own database path:

    python -B scripts/studio_lab_requests.py --state PATH_TO_YOUR_STATE_DB approve-run --request REQUEST_ID --digest CONTRACT_SHA256

This is the only new launch entrypoint. It approves and consumes one
request, checks the pinned binary and source bytes, copies the three
reviewed source files to a new external request directory, and invokes
the existing stream runner in a disposable Linux network/PID namespace.
The runner is limited to 35 seconds and the request to a 90-second
local run window. No arbitrary recipe, command, endpoint or source path
is accepted. The preinstalled native emulator 1.0.322, Boto3/Botocore
1.44.20, Ubuntu WSL/Linux, unprivileged namespace support and the existing
host-specific /home/codeg installation paths are required. The Windows
preview supports simple local-drive paths without spaces. The launcher
does not install dependencies, download packages or use real AWS.

See live ticket stages in Studio. Refresh runs after completion, or ask
the AI to call studio_lab_runs. A passing report is stored in SQLite with
its request ID and SHA-256; raw report, stdout/stderr and exact reviewed
source copies remain outside the checkout. The previous imported reports
are kept separately. No automatic retry. Pending tickets expire; a failed,
held or consumed ticket cannot run again.

## Actual observed development demonstration

The assistant initiated an MCP request and executed the local operator
CLI under the user's development authorization. This is not authenticated
human identity or independent execution proof.

First attempt: request a3685901f3a4b26a1ec3c92a produced a passing native
stream report, but the original host-time acceptance check refused it
because the WSL clock was ahead. The ticket remains HOLD. Its exact raw
report is retained, not promoted or overwritten.

Second attempt: request 8e29dee50f90248b3adf4fd9, run
ecosys-20bfe24b93d94536b612052e. 11 assertions, 19 recorded SDK calls,
one verified scoped cleanup, owned emulator exit 0; 3.969 seconds.
The corrected gate measured runner UTC before/after launch along with
host UTC sample bounds, checked modest clock offset and elapsed drift,
and accepted the report only within the measured runner interval.
A repeated approval was refused. The new report and both ticket states
survived a Studio restart alongside the four workers and prior projects.
See native-lab/observed-request.json and both raw reports.

![Request dashboard](preview-lab-requests.png)

## Limits and trust

The same local OS user controls the SQLite ledger, verifier, runner,
binary and clocks. Source snapshots and before/after fingerprints do
not fully pin the SDK dependency closure or eliminate TOCTOU; there is no
hostile-user sandbox or independent signing authority. Clock samples are
local observations, not external trusted timestamps. Freshness and
single-use are scoped to this ledger and checkout; copying or rewriting
local state can bypass them. A crashed operator can leave raw artifacts;
inspect those before starting another run. Model-supplied requests are
not authorization. This is one synthetic stream contract, not general
Kinesis compatibility or cloud execution. Release remains HOLD.

The downloadable v0.4 package is unchanged. Native plugin installation,
cross-platform native execution, general application building and AWS
production deployment remain unverified.

    python -B -m unittest discover -s tests -p 'test_studio_lab*.py'

The tests use controlled fixtures for the negative controls; the two
actual native runs are separately documented. Browser checks inspect the
live held/completed records, five viewport sizes and isolated UI
request/cancel behavior. No browser experiment launch is exposed.
