"""Offline diagnostic replay of reviewed observation reports.

No application execution, resource mutation, or repair authorization.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import closed_loop_gate as gate
import verify_app_evidence as safe

ROOT=Path(__file__).resolve().parents[1]
POLICY=ROOT/"examples/healing-lab/repair_policy.py"
spec=importlib.util.spec_from_file_location("repair_policy",POLICY)
policy=importlib.util.module_from_spec(spec)
spec.loader.exec_module(policy)

def replay(raw,expected_sha,challenge):
    if hashlib.sha256(raw).hexdigest()!=expected_sha:
        raise ValueError("external report digest mismatch")
    d=safe.parse_json(raw)
    verified=gate.verify(d,challenge)
    seq=d["observations"][0]["observation"]["sequenceReceipts"]
    decisions=[]
    for entry in d["observations"]:
        ob=entry["observation"]
        if ob["mode"]!="live":continue
        a=policy.classify(ob,d["run"],challenge,d["observerSha256"],d["isolation"]["details"],seq)
        decisions.append({"stage":entry["stage"],"decision":a["decision"],
                          "recommendation":a["action"],"reason":a["reason"]})
    return {"schemaVersion":1,"run":d["run"],"challenge":challenge,
            "reportSha256":expected_sha,"policySha256":policy.sha(POLICY.read_bytes()),
            "historicalConsistency":verified["status"],"decisions":decisions,
            "repairAuthority":"NONE","liveRepairExecution":"NOT_TESTED",
            "executionAuthenticity":"UNVERIFIED","productionParity":"UNVERIFIED",
            "scope":"Offline replay of recorded separate-process observations, not current application health."}

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--report",type=Path,required=True)
    ap.add_argument("--expected-report-sha256",required=True)
    ap.add_argument("--expected-challenge",required=True)
    a=ap.parse_args()
    try:
        result=replay(safe.read_regular(a.report.parent,a.report.name),a.expected_report_sha256,a.expected_challenge)
        print(json.dumps(result,indent=2))
        return 0
    except (ValueError,RuntimeError,TypeError,KeyError,OSError,OverflowError) as exc:
        print(json.dumps({"status":"HOLD","error":str(exc),"repairAuthority":"NONE"}))
        return 2
if __name__=="__main__":sys.exit(main())
