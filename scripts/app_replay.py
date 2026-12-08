"""Run a trusted application's replay case. Only the caller selects the environment."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import uuid


def read_case(path):
    if not path.is_file():
        raise ValueError("Expected a regular JSON case file")
    with path.open("rb") as stream:
        raw = stream.read(65537)
    if len(raw) > 65536:
        raise ValueError("Case exceeds 64 KiB")
    case = json.loads(raw)
    commands = {"prepare", "worker", "verify", "cleanup"}
    if not isinstance(case, dict) or set(case) - commands - {"version", "timeoutSeconds"}:
        raise ValueError("Unexpected case format")
    if type(case.get("version")) is not int or case["version"] != 1:
        raise ValueError("Expected case version 1")
    if not {"worker", "verify"} <= case.keys():
        raise ValueError("Both worker and verify commands are required")
    if ("prepare" in case) != ("cleanup" in case):
        raise ValueError("Provide both prepare and cleanup for case-owned resources")
    for name in commands & case.keys():
        argv = case[name]
        if not isinstance(argv, list) or not argv or not all(isinstance(v, str) and "\0" not in v for v in argv) or not argv[0]:
            raise ValueError(f"{name} must be an argument list beginning with a program name")
    timeout = case.get("timeoutSeconds", 30)
    if type(timeout) is not int or not 1 <= timeout <= 300:
        raise ValueError("timeoutSeconds must be an integer between 1 and 300")
    return case, hashlib.sha256(raw).hexdigest()


def run_group(argv, copies, env, cwd, timeout):
    """Start each foreground command before waiting. Bound the group's total time."""
    processes = []
    deadline = time.monotonic() + timeout
    try:
        for _ in range(copies):
            processes.append(subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                              stdout=sys.stderr, stderr=sys.stderr, start_new_session=True))
        return [p.wait(timeout=max(0, deadline - time.monotonic())) for p in processes]
    except BaseException:
        for p in processes:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        for p in processes:
            p.wait()
        raise


def replay(case, digest, cwd):
    run_id = uuid.uuid4().hex
    env = dict(os.environ, MCP_REPLAY_ID=run_id)
    report = {"version": 1, "caseSha256": digest, "runId": run_id, "passed": False, "steps": []}

    def step(label, command, expected=0, copies=1):
        row = {"step": label}
        report["steps"].append(row)
        try:
            codes = run_group(case[command], copies, env, cwd, case.get("timeoutSeconds", 30))
        except subprocess.TimeoutExpired:
            row.update(passed=False, error="timeout")
        except OSError as exc:
            row.update(passed=False, error=type(exc).__name__, errno=exc.errno)
        else:
            row.update(exitCodes=codes, passed=codes == [expected] * copies)
        return row["passed"]

    try:
        if "prepare" in case and not step("prepare", "prepare"):
            return report
        # A verifier must explicitly distinguish an unmet assertion from a crash.
        if not step("beforeWorkers", "verify", expected=3):
            return report
        if not step("concurrentWorkers", "worker", copies=2):
            return report
        if not step("afterConcurrentWorkers", "verify"):
            return report
        if not step("lateRetry", "worker"):
            return report
        report["passed"] = step("afterLateRetry", "verify")
    finally:
        if "cleanup" in case and not step("cleanup", "cleanup"):
            report["passed"] = False
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path, help="reviewed JSON case; commands run in its directory")
    args = parser.parse_args()
    if os.name != "posix":
        parser.error("Run the case on Linux, WSL or macOS")
    try:
        case, digest = read_case(args.case)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    def interrupt(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupt)
    try:
        report = replay(case, digest, args.case.resolve().parent)
    except KeyboardInterrupt:
        return 130
    print(json.dumps(report, separators=(",", ":")))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
