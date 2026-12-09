# AWS Emulator Studio v0.6

Studio is the local-first visual workspace for the agent-native cloud engineering project.

## One-command quickstart

Run `python -B scripts/studio_quickstart.py` from the source checkout to launch the persistent dashboard and four local review workers. Use `python -B scripts/studio_quickstart.py config` in another terminal for local MCP client definitions. See the [developer quickstart](../../docs/STUDIO_QUICKSTART.md). No live emulator is installed by this launcher.

## Launch (dashboard only)

From the repository root, run:

```sh
python -B scripts/studio.py --port 8788
```

Open http://127.0.0.1:8788 on the same machine. Python 3.10+; no frontend
build, AWS account, live agent connection or additional package installation
is needed for the evidence workspace.

## Workspace

- Overview: recorded capability, workload and business application counts.
- Mission Control: select a reviewed application, configure the planning target
  and explicit host preference, run individual steps or a complete review,
  pause after a request, inspect actual step outputs and export a handoff.
- Engineering Desk: mandatory business and technical requirement assessment.
- Applications: exact historical assertion bindings and limitations.
- AWS Capabilities: searchable paginated service catalog.
- Diagnostics: pinned historical failure evidence and advisory recommendations.
- Build Candidate: recompute the source package and template manifest.
- Activity: actual local tool responses, durations and HOLD gates.

Mission Control is a browser-session sequence of existing read-only tool
actions, not a distributed task scheduler. A mission stops when the
assessment does not return RECORDED_LOCAL_FIT. An order mission checks the
source candidate; a sales analytics mission replays archived diagnosis.
All missions retain deployment HOLD. Closing the tab stops further
requests; pause is cooperative between steps, not cancellation of an
in-flight request. Export the handoff before closing the session.

The visible architecture, evidence, QA and build roles are local tools.
External autonomous agents, live resource execution, production deployment,
authentication for remote users, persisted multi-user projects and live
cloud monitoring are not implemented. Modeled service inventory does not
establish implementation or AWS compatibility.

## Boundary and testing

The HTTP server binds only to 127.0.0.1. A strict Host check and local
Origin/session token protect the action endpoint from ordinary cross-origin
requests. This is a trusted local-user development server, not a hardened
internet service. Only allowlisted actions and static assets are served.
No arbitrary command execution, file reads, cloud calls or repair actions
are offered. Source checkout integrity is assumed. The backend does not
persist activity; exports are local JSON snapshots, not signed attestations.

```sh
python -B -m unittest discover -s tests -p test_studio.py -v
```

The browser QA report records actual headless Chrome interactions against a
real loopback server. Eight pages fit 320, 390, 768, 1024 and 1440 pixel
viewports without document horizontal overflow. Browser preview images
are screenshots, not generated mockups. This is not a comprehensive
accessibility or security audit.

![Mission Control](preview-mission.png)

## Persistent Command Center

See [Command Center v0.3](COMMAND_CENTER.md) for the optional persistent SQLite queue, role-scoped worker processes, task lease verification, operator controls and actual worker review screenshots. Launch with --state to enable it. External autonomous AI agents remain disconnected.

## Model-facing Agent Desk

See [Agent Desk v0.4](AGENT_DESK.md) for the persistent advisory workflow and restricted stdio MCP adapter. On-demand model sessions can claim an assigned review and submit unverified text; autonomous execution and background model integration remain unimplemented.

## Native emulator results

[Native Lab View](NATIVE_LAB.md) displays separately imported native stream experiments. No dashboard execution or production authorization.

## AI-requested native experiments

See [Lab requests](LAB_REQUESTS.md) for the local operator-approved fixed native stream test, real request stages, report binding and preserved HOLD evidence.
