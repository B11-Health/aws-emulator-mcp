"""Pure diagnostic policy for one synthetic analytics recipe. No I/O or mutation."""
import hashlib,json,re
def canon(x):return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
def sha(b):return hashlib.sha256(b).hexdigest()
def same(a,b):return canon(a)==canon(b)
def need(ok,msg):
    if not ok:raise ValueError(msg)
def expected(run,challenge):
    need(type(run) is str and re.fullmatch(r"ecosys-[a-f0-9]{24}",run),"run identity")
    need(type(challenge) is str and re.fullmatch(r"[a-f0-9]{32}",challenge),"challenge identity")
    unique=[[f"sale-{i}-{challenge}",r,n] for i,r,n in [(1,"east",10),(2,"west",7),(3,"east",15),(4,"west",3)]]
    rows=unique+[unique[1]]
    csv=("id,region,amount\n"+"".join(",".join(map(str,row))+"\n" for row in rows)).encode()
    summary=canon({"challenge":challenge,"regions":[["east",25,2],["west",10,2]],"uniqueSales":4})
    return {"local STS identity":"000000000000","stream state":["ACTIVE",1],"complete shard inventory":[1,False],
      "exact event bytes":[sha(json.dumps(x,separators=(",",":")).encode()) for x in rows],
      "strict sequence order":True,"partition keys":["synthetic-sales"]*5,"bounded trailing events":[],
      "complete object inventory":[["input/sales.csv","results/summary.json"],False,False],
      "exact source object":sha(csv),"exact published result":sha(summary),"catalog database":run.replace("-","_"),
      "catalog source":"s3://"+run+"/input/","catalog schema":[["id","string"],["region","string"],["amount","int"]],
      "durable rows":unique,"independent SQL aggregates":[["east",25,2],["west",10,2]]}
def classify(ob,run,challenge,source,ns,receipts):
    """Return only a fixed action, never parameters or executable code from evidence."""
    hold=lambda why:{"decision":"HOLD","action":None,"reason":why}
    try:
        want=expected(run,challenge)
        need(type(ob) is dict and set(ob)=={"calls","challenge","checks","failedChecks","mode","netNamespace","pid","pidNamespace","result","run","schemaVersion","scope","sequenceReceipts","sourceSha256"},"observation schema")
        need(type(source) is str and re.fullmatch(r"[a-f0-9]{64}",source),"trusted source digest")
        need(type(ns) is dict and same([ns["interfaces"],ns["mainRoutes"],ns["innerPid"]],[["lo"],[],1]),"namespace scope")
        need(type(ns["netNamespace"]) is str and re.fullmatch(r"net:\[\d+\]",ns["netNamespace"]) and type(ns["pidNamespace"]) is str and re.fullmatch(r"pid:\[\d+\]",ns["pidNamespace"]),"namespace identity")
        need(type(receipts) is list and type(ob["sequenceReceipts"]) is list,"receipt type")
        need(same([ob["schemaVersion"],ob["run"],ob["challenge"],ob["mode"],ob["sourceSha256"],ob["netNamespace"],ob["pidNamespace"]],
              [1,run,challenge,"live",source,ns["netNamespace"],ns["pidNamespace"]]),"observer binding")
        need(ob["scope"]=="separate read-only process; same OS trust domain","observer scope")
        need(type(ob["pid"]) is int and ob["pid"]>1,"observer pid")
        need(same(ob["sequenceReceipts"],receipts) and len(receipts)==5 and all(type(x) is str and re.fullmatch(r"[0-9]{1,129}",x) for x in receipts)
             and all(int(a)<int(b) for a,b in zip(receipts,receipts[1:])),"receipt binding")
        checks=ob["checks"];need(type(checks) is list and len(checks)==len(want),"check count")
        observed={};failed=[]
        for row,(name,val) in zip(checks,want.items()):
            need(set(row)=={"name","observed","expected","pass"} and row["name"]==name and same(row["expected"],val),"check schema or expected value")
            ok=same(row["observed"],val)
            need(row["pass"] is ok,"check verdict")
            observed[name]=row["observed"]
            if not ok:failed.append(name)
        need(same(ob["failedChecks"],failed) and ob["result"]==("mismatch" if failed else "pass"),"verdict")
        inventory=observed["complete object inventory"];summary=observed["exact published result"]
        need(type(inventory) is list and len(inventory)==3 and type(inventory[0]) is list and all(type(x) is str for x in inventory[0]),"inventory shape")
        missing=summary=="MISSING"
        need(missing or type(summary) is str and re.fullmatch(r"[a-f0-9]{64}",summary),"summary hash")
        calls=ob["calls"]
        need(type(calls) is list and 12<=len(calls)<=17,"trace bound")
        pre=[("sts","GetCallerIdentity"),("kinesis","DescribeStreamSummary"),("kinesis","ListShards"),("kinesis","GetShardIterator")]
        post=[("s3","ListObjectsV2"),("s3","GetObject"),("s3","GetObject"),("glue","GetDatabase"),("glue","GetTable")]
        ops=pre+[("kinesis","GetRecords")]*(len(calls)-9)+post
        exp=[dict(service=s,operation=o,http=200) for s,o in ops]
        if missing:exp[-3].update(http=404,code="NoSuchKey")
        need(same(calls,exp),"read-only trace mismatch")
        if not failed:return {"decision":"HEALTHY","action":None,"reason":"all invariants matched"}
        if failed==["exact published result"] and not missing:
            return {"decision":"REPAIR","action":"REBUILD_SUMMARY","reason":"summary digest mismatch with intact sources"}
        if failed==["complete object inventory","exact published result"] and missing and same(inventory,[["input/sales.csv"],False,False]):
            return {"decision":"REPAIR","action":"REBUILD_SUMMARY","reason":"summary missing with intact sources"}
        return hold("unapproved or ambiguous mismatch")
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError):return hold("invalid or incomplete observation")
