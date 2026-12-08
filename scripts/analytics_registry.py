"""Pinned analytics archive: two passing contracts, two Athena reviews, one preflight failure."""
import hashlib
from pathlib import Path
import verify_app_evidence as safe
import serverless_registry as sl

MANIFEST_SHA256="3fd464bcd33efb759a886cd1313167914bc18a1fd9715018689f6435b2ab467a"
PARENT="0f1a8b10b5b582a48df4018a752dd130556837fe"
RUNS={
 "ecosys-0bfc1922cf8044c3b4da6898":("host_analytics","host_analytics.py","pass","c709993d1ff6cc1d4c6a5764ed08cc88755b5d090f1731834cc7410e41c82a11"),
 "ecosys-3d3fbf0fcfba4fe8a75a25ee":("stream_readback","analytics_lab.py","pass","fa97e2dfdff37dedb7b981e8fdf589ecf11988032baf0acdad562076bd5c7b9a"),
 "ecosys-9f8534a3e4284206bce6c2bc":("athena_diagnostic","athena_diagnostic.py","review","e8528b2c5143d56faa60cfe2786800d39491a1618094204968d3a782d3461adc"),
 "ecosys-b5565ff6912a4f9cb832dd5a":("lake_query","analytics_lab_v1.py","blocked","a39e6abaaa616d7ae79aed0881d7add3922d31e33c180cfac344b4e28e0c332e"),
 "ecosys-fde53fe4626a40d080d77271":("lake_query","analytics_lab.py","review","61fc1e8d687de43e1baefc2b45dd38c9a879a891c6116c0f8b2c3d41305872e5"),
}
class InvalidAnalyticsEvidence(ValueError):pass
def require(ok,msg):
    if not ok:raise InvalidAnalyticsEvidence(msg)
def sha(data):return hashlib.sha256(data).hexdigest()
def ref(run):return "examples/analytics-lab/evidence/"+run+".json"

def expected(run,case):
    if case=="stream_readback":
        sequence=[str(491796733634463000000000000000000+i) for i in range(3)]
        return ({"stream active":"ACTIVE","one shard":1,"shard count":1,"unique sequence receipts":3,
          **{"receipt shard "+str(i):"shardId-000000000000" for i in range(3)},
          "ordered payload digests":[sha(x) for x in (b"sale-1,east,10",b"sale-2,west,7",b"sale-3,east,15")],
          "readback sequence identities":sequence,"partition identity":["synthetic-orders"]*3,"no extra records after negative":[]},[run+" stream"])
    db=run.replace("-","_")
    if case in ("lake_query","athena_diagnostic"):
        return ({"source bytes digest":sha(b"region,amount\neast,10\nwest,7\neast,15\nwest,3\n"),"catalog database":db,
          "catalog location":"s3://"+run+"/input/","catalog schema":[["region","string"],["amount","int"]],"bucket empty before deletion":[]},
          [db+" table",db+" database",run+" bucket"])
    require(case=="host_analytics","unknown case")
    unique=[["sale-1","east",10],["sale-2","west",7],["sale-3","east",15],["sale-4","west",3]]
    rows=unique+[unique[1]]
    totals=[["east",25,2],["west",10,2]]
    return ({"stream active":"ACTIVE","single shard":1,"unique stream receipts":5,
       "stream payloads exact":rows,"stream sequence identities":[str(491796733714930000000000000000000+i) for i in range(5)],
       "stream partition identities":["synthetic-sales"]*5,
       "lake bytes exact":"id,region,amount\nsale-1,east,10\nsale-2,west,7\nsale-3,east,15\nsale-4,west,3\nsale-2,west,7\n",
       "catalog database":db,"catalog source location":"s3://"+run+"/input/",
       "catalog source schema":[["id","string"],["region","string"],["amount","int"]],
       "CSV header matches catalog":["id","region","amount"],"cataloged records exact":rows,
       "durable unique sales":unique,"invalid batch rejected":True,"transaction rollback exact":unique,
       "replay unchanged":unique,"SQL grouped totals":totals,
       "published analytics exact":{"regions":totals,"uniqueSales":4},"bucket empty before deletion":[]},
       [run+" local SQLite",db+" table",db+" database",run+" bucket",run+" stream"])

def load(root,helper,runner):
    raw=safe.read_regular(root,"manifest.json")
    require(sha(raw)==MANIFEST_SHA256,"analytics manifest mismatch")
    m=safe.parse_json(raw)
    require(m["parentCommit"]==PARENT and m["sdkVersion"]=="1.44.20" and m["emulatorVersion"]=="Version: 1.0.322","analytics snapshot identity")
    require(set(m["files"])=={x[1] for x in RUNS.values()}|{"evidence/"+k+".json" for k in RUNS},"analytics archive scope")
    require({p.name for p in safe.checked_directory(root/"evidence").iterdir() if p.suffix.lower()==".json"}=={k+".json" for k in RUNS},"analytics report set")
    files={}
    for name,digest in m["files"].items():
        data=safe.read_regular(root,name)
        require(sha(data)==digest,"analytics archive digest mismatch: "+name)
        files[name]=data
    workloads=[];reports=[]
    for run,(case,source,status,digest) in RUNS.items():
        d=safe.parse_json(files["evidence/"+run+".json"])
        validate(d,run,helper,runner,files[source])
        reports.append((ref(run),d))
        if status!="pass":continue
        services,tier,limits={
          "stream_readback":(["kinesis"],"stream_data_plane","Three sequential records in one shard, exact ordered payload and receipt readback, missing-stream rejection; no resharding, concurrent producers, retention or throughput guarantees."),
          "host_analytics":(["kinesis","s3","glue"],"host_mediated_cross_service","Five sequential records, one identical duplicate, exact S3 input and output, Glue schema metadata, trusted host SQLite 3.45.1 commit/readback, replay and invalid-batch rollback. Not Athena, RDS, Glue ETL, distributed transactions, crash recovery or conflicting duplicate resolution.")
        }[case]
        c=d["cases"][0]
        workloads.append(dict(id=case,services=services,tier=tier,assertions=len(c["checks"]),cleanupChecks=len(c["cleanup"]),report=ref(run),
            evidenceKind="recorded_typed_checks_and_ordered_calls",limits=limits,
            isolation="loopback-only network and disposable PID namespaces; not filesystem sandboxed"))
    caveats=[dict(service="athena",operation="StartQueryExecution",status="query_submission_failed",report=ref(run),
                  detail="Standard SDK returned HTTP 400 SerializationException before query ID; no SQL execution established. Root cause unverified.")
             for run in ("ecosys-fde53fe4626a40d080d77271","ecosys-9f8534a3e4284206bce6c2bc")]
    return workloads,reports,caveats

def validate(d,run,helper,runner,source):
    case,_,status,digest=RUNS[run]
    require(sha(sl.canonical(d))==digest,"analytics reviewed report content mismatch")
    require(d["run"]==run and d["requestedCase"]==case and d["result"]==status and d["schemaVersion"]=="1.0.0","analytics run identity")
    require(d["baseCommit"]==sl.BASE and d["region"]=="us-east-1" and d["origin"]=="https://127.0.0.1:9297" and d["sdk"]=="1.44.20" and d["parity"]=="unmeasured","analytics environment")
    require(d["sourceSha256"]==sha(helper) and d["runnerBaseSha256"]==sha(runner) and d["workloadSha256"]==sha(source),"analytics source binding")
    require(d["host"]["build"][0]=="Version: 1.0.322" and d["host"]["build"][-1]=="Commit: 7753983c6e495ec3612695b1336bf4936fc7b7fd" and d["host"]["telemetryFlag"]=="off","analytics emulator identity")
    iso=d["isolation"]["details"]
    require(iso["interfaces"]==["lo"] and iso["mainRoutes"]==[] and type(iso["innerPid"]) is int and iso["innerPid"]==1 and d["isolation"]["filesystem"]=="not sandboxed","analytics isolation")
    t=d["teardown"]
    require(t["ownedEmulatorExited"] is True and type(t["exitCode"]) is int and t["exitCode"]==0,"analytics teardown")
    if status=="blocked":
        require(d["error"]=="NameError" and d["cases"]==[] and len(d["calls"])==1 and d["calls"][0]["operation"]=="GetCallerIdentity","blocked preflight scope")
        return
    require(d["account"]=="000000000000" and len(d["cases"])==1,"analytics account or case count")
    c=d["cases"][0]
    require(c["id"]==case and c["behavior"]==("pass" if status=="pass" else "failed"),"analytics behavior verdict")
    checks,resources=expected(run,case)
    require(len(c["checks"])==len(checks) and {x["name"] for x in c["checks"]}==set(checks),"analytics assertion set")
    for x in c["checks"]:
        require(sl.canonical(x["observed"])==sl.canonical(x["expected"])==sl.canonical(checks[x["name"]]),"analytics assertion mismatch")
    require([x["resource"] for x in c["cleanup"]]==resources and all(x["absence"]=="verified" and "deleteError" not in x and "verifyError" not in x for x in c["cleanup"]),"analytics cleanup mismatch")
    if status=="review":
        require(c["error"]=="ClientError" and any(x["service"]=="athena" and x["operation"]=="StartQueryExecution" and x["result"]=="api_error" and x["http"]==400 and x["code"]=="SerializationException" for x in d["calls"]),"Athena failure not established")
    if case=="host_analytics":
        require(d["architecture"]=="host-mediated SQLite analytics; not Athena or RDS" and d["sqliteVersion"]=="3.45.1","local SQL architecture identity")
