"""Archived, source-bound pattern evidence for agents, not fresh execution proof."""
import copy,hashlib
import outbox_pattern
from pathlib import Path
import verify_app_evidence as safe
ROOT=Path(__file__).resolve().parents[1]
BASE="examples/atomic-allocation/"
REPORT=BASE+"evidence/ecosys-4c2c84a1aff24d58b4e487de.json"
PINS={
 REPORT:"39c2b2fee6bf37cbf0b3628e7ccac4f489ca9524fbe1fa6ae63293636a15a7ad",
 BASE+"allocation.py":"a0b6f8b41a1faf7d4353a86a463c833f37d2de52681770248577583761f0544a",
 BASE+"run.py":"44044052702ae2a07413bb5760f87c0ef9d02fa91948d4eb463a852158d95a05",
 "examples/infrastructure-lab/isolated_lab.py":"8dd760486668930f1bc859b3fcd8953355a32213aea030c0c1e4b6713df9a1eb",
 "examples/ecosystem/astra/tools/native_contracts.py":"4fa7a6004ed72c7b5027b094530d0dc4445faf048ee41e57065901d43f7fd934"
}
def load(root=ROOT):
    raws={}
    for name,h in PINS.items():
        raw=safe.read_regular(root,name)
        safe.require(hashlib.sha256(raw).hexdigest()==h,"pattern source or evidence digest mismatch: "+name)
        raws[name]=raw
    d=safe.parse_json(raws[REPORT])
    safe.require(d["result"]=="pass" and d["account"]=="000000000000","not a passing local report")
    safe.require(d["applicationSha256"]==PINS[BASE+"allocation.py"] and d["workloadSha256"]==PINS[BASE+"run.py"],"source binding")
    c=d["cases"][0]
    safe.require(len(d["cases"])==1 and c["id"]=="atomic_allocation" and c["behavior"]=="pass" and len(c["checks"])==29,"assertion inventory")
    safe.require(all(safe.equal(x["observed"],x["expected"]) for x in c["checks"]),"assertion mismatch")
    safe.require(c["cleanup"]==[{"resource":d["run"]+" table","absence":"verified"}] and d["teardown"]=={"ownedEmulatorExited":True,"exitCode":0},"cleanup mismatch")
    races=[]
    for race,position in zip(d["races"],(1,0,2)):
        attempts=race["attempts"]
        safe.require(len(attempts)==2 and sorted(x["outcome"]["status"] for x in attempts)==["APPLIED","CONFLICT"],"race verdict")
        tx=[next(x for x in a["calls"] if x["operation"]=="transact_write_items") for a in attempts]
        safe.require(max(x["beginNs"] for x in tx)<min(x["endNs"] for x in tx),"no overlap")
        loser=next(x for x in tx if x["http"]==400)
        reasons=["None"]*3;reasons[position]="ConditionalCheckFailed"
        safe.require(loser["code"]=="TransactionCanceledException" and loser["reasons"]==reasons,"transaction reason mismatch")
        races.append({"name":race["label"],"attempts":2,"winningWrites":1,"losingConditionIndex":position,"losingReasons":reasons})
    safe.require(len(races)==3 and [x["name"] for x in races]==["same driver","same ride","same command"],"race inventory")
    return {"id":"atomic-resource-allocation","status":"RECORDED_LOCAL_EXPERIMENT",
       "useWhen":"One operation must exclusively reserve two logical resources and durably record its command.",
       "examples":["driver dispatch","room booking","seat reservation","inventory reservation"],
       "design":["Use separate resource, owner and command receipt rows with unambiguous keys.",
                 "Condition the resource's version and state; reserve the owner only if absent.",
                 "Write the command fingerprint and result in the same transaction.",
                 "Release only the lock that still belongs to the resource; replay exact commands without another write.",
                 "Do not classify transport errors or unknown cancellation reasons as definite business conflicts."],
       "operationPairs":[{"service":"dynamodb","operation":x} for x in ("PutItem","GetItem","TransactWriteItems")],
       "evidence":{"run":d["run"],"finished":d["finished"],"reportSha256":PINS[REPORT],"reportPath":REPORT,"sourcePins":dict(PINS),"emulatorVersion":d["host"]["build"][0],"sdk":d["sdk"],"assertions":c["checks"],"serialCallRecords":len(d["calls"]),"concurrentCallRecords":sum(len(a["calls"]) for r in d["races"] for a in r["attempts"]),"races":races,"cleanup":c["cleanup"],"readiness":d["readiness"]},
       "limits":["One synthetic table and three two-client races, not all schedules or arbitrary distributed atomicity.",
                 "Command records retained for the life of the table; define retention and tenant scope separately.",
                 "No authenticated caller, deployed route, lost-response injection, cross-region replication or production IAM validation.",
                 "Local readback is separate SDK observation after the competing clients finish, not independently trusted execution proof.",
                 "A readiness timeout occurred before ACTIVE; keep readiness and cleanup checks."],
       "currentHealth":"NOT_CHECKED","executionAuthenticity":"UNVERIFIED","productionParity":"UNVERIFIED","deployment":"HOLD"}

def get(pattern_id):
    if pattern_id=="transactional-event-outbox":return outbox_pattern.load()
    safe.require(pattern_id=="atomic-resource-allocation","unknown pattern ID")
    return load()

def catalog():return [load(),outbox_pattern.load()]
