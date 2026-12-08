# Start here: use Studio from your AI assistant

**Studio is the dashboard. Your existing AI client is the main interface.**
This source-branch preview is not a new npm release or a publicly listed
ChatGPT plugin.

## 1. Get the local workspace

Install Git and Python 3.10 or newer. On macOS/Linux substitute python3
for python if necessary. Run these commands from your development machine:

```sh
git clone --depth 1 --branch feat/studio-first-run https://github.com/B11-Health/aws-emulator-mcp.git
cd aws-emulator-mcp
python -B scripts/studio_quickstart.py
```

One launcher prepares the external private workspace at
~/.aws-emulator-studio, opens the dashboard on http://127.0.0.1:8790,
and starts four deterministic local review workers. Keep the terminal
open. Ctrl+C stops the launcher and its owned worker processes.
Restarting reuses the state and credentials. Existing unrelated state
directories are refused. Use --state-dir and --port to choose a fresh
workspace and unused port. On Windows use a private user-owned directory
with appropriate ACLs. Do not share or commit credential files or state.

No npm install, Docker, AWS account or model API key is needed for this
**offline review workspace**. This step does not install or run the AWS
emulator, and cannot generate arbitrary applications.

## 2. Connect your AI client

In another terminal in the same checkout, run:

```sh
python -B scripts/studio_quickstart.py config
```

Use the generated mcpServers entries in a compatible local stdio MCP
client (e.g., Claude Desktop or the native VS Code Copilot harness).
Merge the entries rather than replace unrelated configuration. The
command does not change client settings. With a custom state directory
or port use the same options before config. Three local server definitions:

- aws-ecosystem: discover historical capabilities and application evidence.
- aws-studio: inspect projects, queue a fixed application review, read its
  task outputs, list advisors and assign a question. These tools use the
  trusted local operator's authority; review write actions.
- aws-advisor: claim assigned context and submit unverified advisory text.
  The credential is kept on disk; no API key or token is printed.

A local coding client can also launch each absolute command and argument
list directly. Client UI and approval settings vary. Confirm actual
tools/list and tools/call before considering a client connected.

Try this prompt after connecting:

> Use AWS Studio and AWS Ecosystem MCP. Find a reviewed order-intake
> application. With my permission, queue a local review with trusted host
> coordination allowed. Show me the task results and explain what remains
> unverified. Do not deploy.

The result should appear as a real persistent project in Command center.
For an advisory review, select the completed project and the registered
Local AI advisor in Agent desk, assign a question, and ask the AI client
to use advisor_claim and advisor_submit. Model sessions run on demand;
the launcher does not start or pay for a model. Advice is never verified
execution evidence or deployment approval.

## 3. ChatGPT web and desktop

ChatGPT web does not directly connect to localhost or a stdio command.
Supported accounts/workspaces can create a custom MCP plugin using
Plugins > + > Add custom MCP server, then choose a Secure MCP Tunnel
or a properly authenticated HTTPS MCP endpoint. Use the official
[connection guide](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)
and [Secure MCP Tunnel setup](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels).
Do not publicly expose Studio or forward its browser operator token.
Configure a restricted stdio MCP adapter using the documented tunnel
client; review permissions and verify an actual tool call.
The new Studio adapters have **not** been independently connected through
a ChatGPT web tunnel or installed as a public ChatGPT plugin.

ChatGPT Desktop supports local MCP plugins where available; distribution
and installation of a packaged desktop plugin are separate work.
See the [official packaging guide](https://developers.openai.com/plugins/build/plugins).
The existing legacy Secure QA web connector is read-only and is not the
full Studio or emulator tool set.

## 4. Run actual emulator-backed AWS tests (separate setup)

Install Node.js 20+ and local Docker with Linux containers. From this
checkout:

```sh
node bin/aws-emulator-mcp.mjs preflight
node bin/aws-emulator-mcp.mjs doctor
node bin/aws-emulator-mcp.mjs config copilot
```

Preflight does not build the image. Doctor may require a signed upstream
emulator download and Docker image build; see the existing
[desktop setup guide](DESKTOP_INSTALL.md). Add the generated local
aws-emulator-local MCP entry to the client (the launcher command is Node
with the absolute bin/aws-emulator-mcp.mjs path and argument mcp).
Then ask the assistant to run a reviewed emulator test and show actual
assertions and cleanup. Only reviewed emulator capabilities are proven.
Do not supply real AWS credentials.

The quickstart's Studio workflow and existing Docker emulator tools are
separate adapters. Studio does not yet stream arbitrary live emulator
calls or autonomously generate/deploy arbitrary applications.

## Tested here

The first-run test creates a new workspace in a temporary directory with
spaces in its path, launches the actual four workers and local server,
uses the generated stdio MCP command to queue a reviewed application,
reads a completed task, and assigns a real advisory request. It verifies
the HOLD gate and preserves state across repeated setup. This is a
project-maintained local test, not an independent clean-machine install
or a verified client-specific installation.
