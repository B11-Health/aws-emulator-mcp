"""Strict recorded-observation gate for the reviewed closed-loop recipe."""
import verify_live_observation as v
import verify_app_evidence as safe

REF="examples/observation-lab/evidence/ecosys-f25847a1b28d4f8a8a150dad.json"
REF_SHA="cbb7ea939755a40f02c94b346558bad041646f399a0153740ebaf4b0f8d53f6c"

def expected_producer(d):
    name,nonce=d["run"],d["challenge"]
    live,absent,corrupt=v.expected(name,nonce)
    unique=live["durable rows"]
    rows=unique+[unique[1]]
    seq=d["observations"][0]["observation"]["sequenceReceipts"]
    csv="id,region,amount\n"+"".join(",".join(map(str,r))+"\n" for r in rows)
    summary=v.canon({"challenge":nonce,"regions":live["independent SQL aggregates"],"uniqueSales":4}).decode()
    out={"stream active":"ACTIVE","single shard":1,"complete shard inventory":False,
         "unique stream receipts":5,"exact stream bytes":live["exact event bytes"],"strict receipt order":True,
         "stream sequence identities":seq,"stream partition identities":live["partition keys"],"lake bytes exact":csv,
         "catalog database":live["catalog database"],"catalog source location":live["catalog source"],
         "catalog source schema":live["catalog schema"],"CSV header matches catalog":["id","region","amount"],
         "cataloged records exact":rows,"durable unique sales":unique,
         "valid first insert visible inside transaction":[f"sale-5-{nonce}","east",99],
         "invalid second insert check constraint":"SQLITE_CONSTRAINT_CHECK","transaction rollback exact":unique,
         "replay unchanged":unique,"SQL grouped totals":live["independent SQL aggregates"],"published analytics exact bytes":summary}
    def stage(label,mode):
        neg=label=="corrupt_summary"
        names=list(absent if mode=="absent" else live)
        errors=["exact published result"] if neg else []
        ns=d["isolation"]["details"]
        vals={"observer exit":3 if neg else 0,"observer result":"mismatch" if neg else "pass",
            "identity":[name,nonce,mode],"observer source":d["observerSha256"],
            "namespace":[ns["netNamespace"],ns["pidNamespace"]],"separate process":True,
            "exact observation set":names,"computed mismatch list":errors,"observer failure list":errors,
            "typed observation verdicts":[x not in errors for x in names]}
        if mode=="live":vals["producer/observer sequence agreement"]=seq
        out.update({label+" "+k:val for k,val in vals.items()})
    stage("baseline","live");stage("corrupt_summary","live")
    out["observer read corrupted bytes"]=corrupt
    stage("restored","live");out["complete empty bucket"]=[[],False,False];stage("post_cleanup","absent")
    return [{"name":k,"observed":x,"expected":x} for k,x in out.items()]

def producer_trace(calls,ref):
    v.need(type(calls) is list and len(calls)<=80,"producer trace bound")
    groups=[]
    for row in ref:
        if groups and groups[-1][0]==row:groups[-1][1]+=1
        else:groups.append([row,1])
    # The observed reference contains optional successful delete-readiness
    # polls. Final two not-found observations must always be present.
    i=0
    for row,count in groups:
        low=high=count
        if row["service"]=="kinesis" and row["result"]=="responded":
            if row["operation"]=="DescribeStreamSummary":
                if row["phase"]=="positive":low,high=1,12
                elif row["phase"]=="cleanup":low,high=0,11
            elif row["operation"]=="GetRecords" and row["phase"]=="positive":low,high=1,6
        n=0
        while i<len(calls) and v.canon(calls[i])==v.canon(row):i+=1;n+=1
        v.need(low<=n<=high,"producer trace mismatch: "+row["phase"]+"/"+row["operation"])
    v.need(i==len(calls),"unexpected producer trace suffix")

def verify(d,nonce):
    out=v.verify(d,nonce)
    raw=safe.read_regular(v.ROOT,REF)
    v.same(v.sha(raw),REF_SHA,"trusted trace reference")
    ref=safe.parse_json(raw)
    v.same(sorted(d),sorted(ref),"report schema")
    v.same(sorted(d["cases"][0]),sorted(ref["cases"][0]),"case schema")
    v.same(d["cases"][0]["checks"],expected_producer(d),"complete producer assertion mismatch")
    producer_trace(d["calls"],ref["calls"])
    for field in ("baseCommit","region","schemaVersion","probes"):
        v.same(d[field],ref[field],"static field: "+field)
    for ob,refob in zip(d["observations"],ref["observations"]):
        v.same(sorted(ob),sorted(refob),"stage schema")
        v.same(sorted(ob["observation"]),sorted(refob["observation"]),"observer schema")
    return out
