# Command Center v0.3

Persistent local engineering coordination for Studio. Four role-scoped
workers claim fixed read-only tasks from a SQLite queue. Worker outputs
are compared to fresh server-side recomputation before a task is
accepted. A project never grants execution, repair or deployment
authority. These reference workers are ordinary Python processes, not
LLM-powered autonomous agents.

## Launch a new local workspace

Use a new operator-owned directory outside the repository for the
SQLite state file and worker credentials. Keep credentials private; on
Windows use a directory with appropriate user-only ACLs. Do not commit
the database, credentials or runtime logs.

```sh
python -B scripts/studio_control.py --db /path/to/private/command.sqlite init
python -B scripts/studio_control.py --db /path/to/private/command.sqlite register --label "Architecture worker" --role Architecture --credential /path/to/private/architecture.json
python -B scripts/studio.py --port 8790 --state /path/to/private/command.sqlite
```

Register Evidence, Build and QA in the same way, using distinct
credential files. In separate local terminal sessions run the worker
for each registered role:

```sh
python -B scripts/studio_worker.py --port 8790 --credential /path/to/private/architecture.json
```

Open http://127.0.0.1:8790 and select Command center. Queue a project
against one of the existing reviewed applications. Host permission is
a planning preference. Production assessment and missing permission
remain HOLD. Workers poll for fixed tasks, not arbitrary instructions.
Stop workers with their own terminal controls when no longer needed.

## Operator controls and state

Project creation, pause, resume, cancel, worker revocation and verified
output inspection are available in the dashboard. A pause allows the
current read-only task to finish but prevents the next claim. Cancel
and revocation invalidate active leases; they do not forcibly interrupt
an in-flight process. The worker stops if its credential is refused.
Worker presence is a server-observed poll within eight seconds, not a
continuous connection or independent identity attestation.

SQLite transactions serialize claims. A task lease is bound to one
registered worker and its role. Failed, expired, canceled or mismatched
tasks are not automatically retried. Project dependencies prevent later
tasks from running until all prior tasks complete. Complete means
review complete, not release approval. Persistent activity shows the
latest 100 events; limits are 100 projects and 32 registered credentials.

## Evidence

The local launch ran four separate worker processes for two synthetic
application reviews (order intake and sales analytics). All six tasks
completed, with fresh server-side comparison of each worker response.
Both projects persisted across an actual server restart; all four
workers resumed polling. See observed-worker-review.json and the
actual desktop and mobile screenshots.

![Command Center](preview-command-center.png)

The optional isolated Chrome regression checks real project creation,
pause, resume and cancel, plus nine pages at five actual viewport
widths. It uses an isolated browser profile and temporary state.
A local Chrome installation and websocket-client are required:

```sh
python -B scripts/studio_browser_qa.py --chrome "/path/to/chrome"
python -B -m unittest discover -s tests -p 'test_studio*.py'
```

## Trust boundary

The server is loopback-only and intended for one trusted local OS user.
Browser actions require the local Origin and session token; workers use
separate role-scoped bearer credentials. The local operator can inspect
or change the database and code, so this is not a hostile-worker security
sandbox, externally authenticated agent identity, a remote multi-user
service, or proof of independent cloud execution. Result comparison
verifies recorded local tool output, not the worker's causal execution
history. A process can stop or be disconnected; lease expiry is detected
on subsequent coordinator activity. External LLM integration, secure
remote access, live cloud execution, and production parity remain
unimplemented. No live AWS calls were made.
