"""Pinned local outbox experiment evidence (not a live health assertion)."""
import hashlib
from pathlib import Path
import verify_app_evidence as safe
ROOT=Path(__file__).resolve().parents[1]
BASE="examples/event-outbox/"
REPORT=BASE+"evidence/ecosys-ed0f999474e645c08bbbd587.json"
PINS={REPORT:"5ae16d902024cac359016780a39e622c0e3514fa89477a1697f17b27226dcf97",
 BASE+"outbox.py":"66c8d0486d3f1a7d405b788a45910d049122fafafbf4ecba98a84ed1b4278f31",
 BASE+"run.py":"ac9a602626248fa12290d7687e63ccbb78c0bd4144623ce56ca976af2137d83c",
 "examples/infrastructure-lab/isolated_lab.py":"8dd760486668930f1bc859b3fcd8953355a32213aea030c0c1e4b6713df9a1eb",
 "examples/ecosystem/astra/tools/native_contracts.py":"4fa7a6004ed72c7b5027b094530d0dc4445faf048ee41e57065901d43f7fd934"}
def load(root=ROOT):
    raws={}
    for name,h in PINS.items():
        raw=safe.read_regular(root,name)
        safe.require(hashlib.sha256(raw).hexdigest()==h,"outbox evidence or source digest mismatch: "+name)
        raws[name]=raw
    d=safe.parse_json(raws[REPORT]);c=d["cases"][0]
    safe.require(d["result"]=="pass" and d["account"]=="000000000000" and len(d["cases"])==1 and c["id"]=="outbox_delivery" and c["behavior"]=="pass","local report mismatch")
    safe.require(d["applicationSha256"]==PINS[BASE+"outbox.py"] and d["workloadSha256"]==PINS[BASE+"run.py"],"source binding")
    safe.require(len(c["checks"])==31 and all(safe.equal(x["observed"],x["expected"]) for x in c["checks"]),"assertion mismatch")
    checks={x["name"]:x["observed"] for x in c["checks"]}
    safe.require(checks["second send deduplicated"]==checks["redelivery deduplicated"]=="REPLAY","replay mismatch")
    safe.require(checks["distinct queue sends"][1] is True and checks["mismatched event held"]=="HOLD","delivery verdict mismatch")
    safe.require([x["id"] for x in checks["exact final durable inventory"]]==["effect#event1","order#order1","outbox#event1","receipt#event1"],"durable inventory")
    safe.require(c["cleanup"]==[{"resource":d["run"]+" queue","absence":"verified"},{"resource":d["run"]+" table","absence":"verified"}] and d["teardown"]=={"ownedEmulatorExited":True,"exitCode":0},"cleanup mismatch")
    return {"id":"transactional-event-outbox","status":"RECORDED_LOCAL_EXPERIMENT",
      "useWhen":"Commit business state and its event together; tolerate duplicate delivery without repeating a durable database effect.",
      "examples":["order fulfillment","ride events","inventory updates","booking notifications"],
      "design":["Atomically put business and immutable outbox rows with conditional writes.",
                "Send before marking the event sent; retry may publish duplicates.",
                "Use an event ID and exact payload fingerprint; check durable producer provenance.",
                "Commit the database effect and consumer receipt together, then acknowledge the queue.",
                "Preserve mismatched events without acknowledging; implement explicit poison handling."],
      "operationPairs":[{"service":s,"operation":o} for s,ops in (("dynamodb",["GetItem","TransactWriteItems","UpdateItem","Scan"]),("sqs",["SendMessage","ReceiveMessage","DeleteMessage","ChangeMessageVisibility"])) for o in ops],
      "evidence":{"run":d["run"],"finished":d["finished"],"reportPath":REPORT,"reportSha256":PINS[REPORT],"sourcePins":dict(PINS),"assertions":c["checks"],"serialCallRecords":len(d["calls"]),"cleanup":c["cleanup"],"readiness":d["readiness"],"sdk":d["sdk"],"emulatorVersion":d["host"]["build"][0]},
      "limits":["Known-event relay, not a scheduler or complete discovery/retry service.",
                "Injected exceptions at acknowledged boundaries, not killed processes or lost network acknowledgements.",
                "Forced visibility reset, not naturally timed redelivery; two final polls do not prove permanent queue emptiness.",
                "One synthetic event and serial producer/consumer operations; no concurrent relay stress.",
                "One durable database effect; not exactly-once delivery or exactly-once external side effects.",
                "No tenant scope, authentication, DLQ, ordering, retention or production IAM proof."],
      "executionAuthenticity":"UNVERIFIED","currentHealth":"NOT_CHECKED","productionParity":"UNVERIFIED","deployment":"HOLD"}
