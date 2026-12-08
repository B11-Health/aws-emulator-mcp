"""Pinned diagnostic archive for the offline MCP companion.

This catalog exposes historical recommendations, never live health or
authorization. The signed-loop report is checked for recorded consistency
only; this module does not verify its signature or inspect a live ledger.
"""
import copy
import hashlib
from pathlib import Path
import verify_app_evidence as safe

ROOT=Path(__file__).resolve().parents[1]
POLICY="examples/healing-lab/repair_policy.py"
POLICY_SHA="e5367f617d7ac6090fd5b24be0723f6e4ccc91d4974d164acd70485bda3be988"
ARCHIVE={
    "ecosys-ed573a8f10d6411ebf5f0f10":(
        "examples/observation-lab/evidence/ecosys-ed573a8f10d6411ebf5f0f10.json",
        "3424f15637cd7643702e9653ac66c11a73a9cfccb4d4b0587e97cbd3c787602c",
        "93674207fb85893db9080a6c325098df","separate_process_observation"),
    "ecosys-f25847a1b28d4f8a8a150dad":(
        "examples/observation-lab/evidence/ecosys-f25847a1b28d4f8a8a150dad.json",
        "cbb7ea939755a40f02c94b346558bad041646f399a0153740ebaf4b0f8d53f6c",
        "fd7205ca75d75d7e136c1ed48df598a1","separate_process_observation"),
    "ecosys-3367ad2702014b4e833178f3":(
        "examples/closed-loop/demo/bundle/report.json",
        "ef485becd787e77e41d724069546002429666b05dac23204ae36d07de2f48fa7",
        "d86926fe2cc82b208f297f1970422e3a","closed_loop_report_only"),
}
LIMITS={"repairAuthority":"NONE","liveRepairExecution":"NOT_TESTED",
        "executionAuthenticity":"UNVERIFIED","productionParity":"UNVERIFIED",
        "currentHealth":"NOT_CHECKED","signatureVerification":"NOT_CHECKED",
        "ledgerAcceptance":"NOT_CHECKED","archiveTrust":"PINNED_CHECKOUT_ONLY"}

def require(ok,message):
    if not ok:raise ValueError(message)

def build():
    # This checks archive bytes, not the integrity of the running interpreter
    # or a malicious checkout. No request can supply a path, report or code.
    require(hashlib.sha256(safe.read_regular(ROOT,POLICY)).hexdigest()==POLICY_SHA,"diagnostic policy digest mismatch")
    import diagnostic_replay as replay
    records={}
    for run,(path,digest,challenge,kind) in sorted(ARCHIVE.items()):
        raw=safe.read_regular(ROOT,path)
        result=replay.replay(raw,digest,challenge)
        require(result["run"]==run and result["policySha256"]==POLICY_SHA,"diagnostic identity mismatch")
        require(result["historicalConsistency"]=="PASS" and result["repairAuthority"]=="NONE","diagnostic scope mismatch")
        require([x["stage"] for x in result["decisions"]]==["baseline","corrupt_summary","restored"],"diagnostic stage order")
        require([x["decision"] for x in result["decisions"]]==["HEALTHY","REPAIR","HEALTHY"],"diagnostic decision mismatch")
        require([x["recommendation"] for x in result["decisions"]]==[None,"REBUILD_SUMMARY",None],"diagnostic recommendation mismatch")
        records[run]={**result,"report":path,"evidenceKind":kind,**LIMITS}
    return records

def catalog(records):
    return {"schemaVersion":1,"policySha256":POLICY_SHA,"recipe":"observed_analytics",
        "cases":[{k:r[k] for k in ("run","report","reportSha256","challenge","evidenceKind")} for r in records.values()],
        "decisionMeaning":{"HEALTHY":"All recorded checks matched; not current health.",
            "REPAIR":"Advisory fixed summary rebuild only; no authority to execute.",
            "HOLD":"Ambiguous or inconsistent evidence; no action recommended."},
        "syntheticCoverage":{"binaryFaultCombinations":32768,"missingSummaryCombinations":8192,
            "repairRecommendations":2,"healthyDecisions":1,"holdDecisions":40957,
            "scope":"Previously tested finite synthetic matrices, not live faults or proof over arbitrary input."},
        "supportedFaults":{"recorded":["corrupted summary"],"syntheticOnly":["missing summary","unexpected object","contradictory sources"]},
        **LIMITS}

def review(records,run_id):
    require(type(run_id) is str and run_id in records,"unknown archived diagnostic run; use diagnostic_catalog")
    return copy.deepcopy(records[run_id])
