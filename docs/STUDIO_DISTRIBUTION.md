# Studio distribution preview

Download the ZIP from the [distribution branch](https://github.com/B11-Health/aws-emulator-mcp/tree/feat/studio-distribution/downloads), extract it, and open **Start Studio.cmd** on Windows. On macOS/Linux run `sh start-studio.sh`. Python 3.10+ is the only runtime prerequisite for the offline review workspace. There is no Git clone, pip install, Docker image or AWS account needed for this package.

This is a source-based, unsigned preview, not an operating-system installer.
The local plugin manifest follows the documented portable Agent Plugins
layout. It is not a verified ChatGPT Desktop installation or public
directory listing. Python must be available as `python` for the packaged
MCP entry; adjust the command for clients on hosts that use python3.

## Use from ChatGPT or another AI client

With Studio running on the default local port 8790, the compact chat
adapter can be started by a compatible local stdio MCP client:

```sh
python -B scripts/studio_chat_mcp.py
```

It exposes five read-only tools: application_catalog, application_evidence,
application_assess, studio_status and studio_task_output. They reveal
historical synthetic evidence and local project data. Review the data
boundary before connecting. For a trusted local or private client, append
`--allow-queue` only if the operator wants the sixth tool, studio_queue_review.
It can queue one fixed local review with user consent, not create AWS
resources or deploy anything. No arbitrary shell, file access, advisor
credential or live cloud tools are exposed by this adapter.

For local AI clients needing the full existing local review/advisory
interfaces, run `python -B scripts/studio_quickstart.py config` and merge
the generated definitions. For ChatGPT Desktop/Codex, the included root
plugin.json and mcp.json are a portable local plugin candidate; install
through a supported local marketplace or plugin workflow according to
the [current packaging guide](https://developers.openai.com/plugins/build/plugins).
Public desktop-only MCP submissions require partner approval per the
[desktop submission guide](https://developers.openai.com/plugins/deploy/desktop-only).

### ChatGPT web (private setup, not a public URL)

The official [Secure MCP Tunnel guide](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)
describes the required tunnel ID, organization/workspace association,
runtime API key and permissions. Download the official tunnel-client
from OpenAI, check `tunnel-client help quickstart`, and create a named
local stdio profile. Use an absolute, correctly quoted Python executable
and path to the extracted `scripts/studio_chat_mcp.py` as the MCP command.
Supply runtime secrets locally through the official secure setup flow;
never paste secrets into chat, this ZIP or command logs. Run doctor,
start the profile, and keep it running. In ChatGPT on the web select
Plugins > + > Add custom MCP server > Tunnel, select your private tunnel
and review the connection permissions. Verify a real application_catalog
call and then studio_status. Keep Studio on loopback. Do not expose its
dashboard or browser session token publicly.

We tested local stdio tool calls against an extracted package. The actual
OpenAI tunnel, client account permissions, and ChatGPT plugin installation
are not verified here. No public plugin submission was made. A private
tunnel cannot be used for public plugin distribution.

## Build / verify (maintainers)

From the full source checkout, after committing the reviewed changes:

```sh
python -B scripts/build_studio_distribution.py build --file studio-preview.zip
python -B scripts/build_studio_distribution.py verify --file studio-preview.zip
```

The builder reads only the committed Git snapshot, strips unrelated
distribution and runtime files, and emits exact raw-file SHA-256 hashes
and source commit in bundle-manifest.json. ZIP entries are sorted with
fixed timestamps. Internal hash consistency is not a signature or
publisher authentication. Compare the archive SHA-256 against the
published checksum over a trusted channel. The package is tested from
an extracted folder without a Git checkout, and no existing workspace
is changed.

The archive deliberately does not include the Docker launcher or
the emulator binary; use the full repository and the separate
[emulator setup](STUDIO_QUICKSTART.md#4-run-actual-emulator-backed-aws-tests-separate-setup)
for live AWS emulation.
