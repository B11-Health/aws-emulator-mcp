"""Controlled TestEventPattern comparison; all fields except time use fixed values per decision."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

# Use precisely the reviewed sibling file even under python -I.
path = Path(__file__).with_name("native_contracts.py")
spec = importlib.util.spec_from_file_location("mission_native", path)
n = importlib.util.module_from_spec(spec)
spec.loader.exec_module(n)

def main():
    r = n.Run(Path(sys.argv[1]))
    try:
        r.data["diagnosticSha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        r.data["host"] = n.preflight()
        sys.addaudithook(n.guard_socket)
        r.session = n.make_session()
        if r.call("sts","GetCallerIdentity").get("Account") != n.ACCOUNT:
            raise n.SafetyStop("local account mismatch")
        r.data["account"] = n.ACCOUNT
        r.case, r.phase = "pattern-differential", "observe"
        r.data["samples"] = []
        for stamp in ("2026-12-08T09:00:00.123456+00:00","2026-12-08T09:00:00.123456Z","2026-12-08T09:00:00Z","2026-12-08T09:00:00+00:00"):
            for decision in ("approved","draft"):
                event = {"version":"0", "id":"ba51ed5a-e563-4d4c-a057-b684781a249b", "source":"mission.review",
                         "account":n.ACCOUNT,"detail-type":"Review","time":stamp,"region":n.REGION,
                         "resources":[],"detail":{"decision":decision}}
                pattern = {"source":["mission.review"],"detail":{"decision":["approved"]}}
                row = {"time":stamp,"decision":decision,"expected":decision=="approved"}
                r.data["samples"].append(row)
                try:
                    row["result"] = r.call("events","TestEventPattern",EventPattern=json.dumps(pattern),Event=json.dumps(event))["Result"]
                except n.ClientError as exc:
                    row["code"] = exc.response["Error"]["Code"]
                    # This fixed, read-only operation receives synthetic input only.
                    row["reason"] = exc.response["Error"].get("Message","")[:240]
        r.data["result"] = "pass" if all(s.get("result") is s["expected"] for s in r.data["samples"]) else "review"
    finally:
        r.data["finished"] = n.UTC()
        r.flush()
    print(r.path,r.data["result"])
    return int(r.data["result"]!="pass")
if __name__ == "__main__":
    raise SystemExit(main())
