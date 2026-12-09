# Unified Agent MCP v0.2 — one connection

The AI assistant is the primary interface. Studio is optional. This gateway
combines the existing offline engineering/evidence companion and an explicitly
selected existing local emulator adapter without combining their processes.
It introduces no generic shell or application execution tool.

## Try it from the source branch

Requires Git and Python 3.10+; use the source checkout, not the older Studio
ZIP or npm release.

    git clone --depth 1 --branch feat/agent-unified-mcp https://github.com/B11-Health/aws-emulator-mcp.git
    cd aws-emulator-mcp
    python -B scripts/unified_mcp.py --config

Merge the generated single mcpServers entry into a supported local stdio
MCP client. Default offline mode exposes the actual 15 development, pattern,
historical coverage, architecture, diagnostic and application tools. It
does not start or require an emulator.

### Native Linux / WSL

Install and start the existing native emulator using the documented native
setup. Verify it locally using the existing doctor. Run the gateway on the
same Linux/WSL host:

    python3 -B src/aws_emulator_mcp/cli.py doctor
    python3 -B scripts/unified_mcp.py --native --config

Use the generated command in a client on that host. For a Windows-hosted
client targeting the Ubuntu WSL checkout, use a single stdio command with
the actual Windows WSL executable, distro name, Linux Python executable
and absolute WSL path, for example:

    wsl.exe -d Ubuntu -- python3 -B /mnt/c/PATH/aws-emulator-mcp/scripts/unified_mcp.py --native

Replace PATH with the actual directory. The MCP config is generated inside
Linux; the Windows wrapper is a manual configuration example, not a
verified installation inside a particular client.

Native mode combines the 15 offline tools and 27 curated native tools.
The exact native inventory is checked; emulator_start/emulator_stop are
intentionally omitted. Native tools target the already running local
HTTPS emulator and use its generated credentials. Broad Docker-only
SDK tools are not enabled. This is a trusted local development mode,
not a network/process/filesystem sandbox. Review mutation permissions
and isolate application workloads. Tool exposure is not proof that every
operation or lab is implemented successfully.

### Docker (optional, not tested in this update)

Follow docs/DESKTOP_INSTALL.md for the existing local Docker launcher.
It can download and build the verified upstream emulator image.

    node bin/aws-emulator-mcp.mjs preflight
    node bin/aws-emulator-mcp.mjs doctor
    python -B scripts/unified_mcp.py --live --config

This chooses the existing isolated Docker backend instead of native.
There is no model-callable backend switch. Startup fails if the requested
backend fails; it does not silently downgrade. Real Docker integration
and descendant-container lifecycle are unverified in this update.

### First conversation

> Use development_guide to turn my application into concrete invariants.
> Look up relevant development_pattern evidence. Verify the actual local
> emulator identity. Run a scoped reviewed lab where available. Build
> portable code with standard AWS SDKs, test the business effects, preserve
> failures and verify cleanup. No real AWS or deployment.

Use the trusted coding host and the existing sdk-run/app-case workflows
for your own application code. This gateway does not expose arbitrary
code execution or an automatic general-purpose app compiler. For
ChatGPT web, a supported private MCP connection remains a separate step;
no native ChatGPT plugin, tunnel or public endpoint is installed.

## Actual acceptance evidence

On Windows, the real offline companion returned 15 tools and the
31-assertion historical outbox pattern. WSL native mode returned 42 tools,
healthy HTTPS loopback and STS account 000000000000 on the existing
native emulator (read-only inspection). A separate disposable Linux
network/PID namespace, private temporary HOME and pinned native emulator
1.0.322 performed the actual gateway acceptance experiment. One MCP
stdio session listed 42 tools, retrieved the development guide and
historical pattern, verified identity, and ran s3-recovery. Six positive
steps passed, expected missing-receipt HTTP 404 observed, and three
cleanup checks passed. A separate bucket listing was empty. The owned
emulator exited 0. No real AWS was used. Lifecycle start and broad SDK
invoke calls were refused. See examples/unified-mcp/observed-native.json.

The historical pattern result is not a fresh outbox run. The S3 lab
validates only its scoped operations. The runner is pinned to the reviewed
development host; no universal installation claim.

    python -B -m unittest discover -s tests -p test_unified_mcp.py -v

11/11 on Windows and 11/11 on WSL Ubuntu, including actual offline
stdio, fixture-based timeout/failure/collision, native catalog,
frame limits, strict JSON and configuration. The native acceptance
runner is separate (qa_unified_native.py, run only under the documented
isolated namespace setup).

## Boundaries

Requests are serialized and routed by actual startup catalog ownership.
Backend errors are preserved. A timeout or malformed backend reply marks
that backend unavailable; the gateway never retries or reroutes an
uncertain operation. AWS-prefixed inherited environment variables are
removed (except the explicit native emulator port). The trusted host and
existing backends remain the security boundary; this is not general
secret isolation. Backend processes close on stdin EOF with bounded
termination fallback. No server-side requests, progress notifications,
cancellation or dynamic catalog updates. Do not expose it publicly.
Actual MCP client installation, Docker lifecycle, broader application
execution, independent execution attestation and AWS parity remain
unverified. Deployment remains HOLD.
