"""Versioned domain evidence: three passing control-plane/stateful contracts and KMS REVIEW."""
import hashlib
from pathlib import Path
import verify_app_evidence as safe
import serverless_registry as sl

MANIFEST_SHA256="eebc187ad69285e7ad9871e08ca0ab7ec5df175d87744c6a067ba420425488a8"
PARENT="359502dbfcc1a17c3a49741010d9c75f956d46e2"
RUNS={
 "ecosys-1283d189aa2a4be3b62eb0af":("network_topology","pass","7b36f43d664740291393ff7455d8ec6ec22c5e1d3773c4887f84b956dd0dd313"),
 "ecosys-9a2463ec273e4294b5399453":("container_metadata","pass","f1beb1e3dc0fda257a19cc9e6deb4315b48b2af4f810a24d146b0c05f1527008"),
 "ecosys-bf88a2c9ef4a4d07afc9e8ef":("secrets_lifecycle","pass","e1425f8464ebff4256de4d707f608b755656412bac96fdc420ce746c56927eb7"),
 "ecosys-c93674725a9241bb87276641":("kms_context","review","f90f310e93a8891e8ba380fdaa7b6bfeb9bdd6ff87307d52b6457bbef350a2d6"),
}
class InvalidDomainEvidence(ValueError):pass
def require(ok,msg):
    if not ok:raise InvalidDomainEvidence(msg)
def sha(raw):return hashlib.sha256(raw).hexdigest()
def ref(run):return "examples/domain-lab/evidence/"+run+".json"

def expected(run,case):
    if case=="secrets_lifecycle":
        a=["11111111-1111-4111-8111-111111111111",sha(b"synthetic-config-alpha")]
        b=["22222222-2222-4222-8222-222222222222",sha(b"synthetic-config-beta")]
        return {"secret version one":a[0],"secret identity":run,"initial value hash":a,
          "current rotated value":b,"previous retained value":a,"negative read preserved current":b},[run+" secret"]
    if case=="network_topology":
        rule=[["tcp",443,443,["10.42.1.0/24"]]]
        return ({"named VPC absent":[],"VPC CIDR":"10.42.0.0/16","subnet initially absent":[],
          "subnet belongs to VPC":["vpc-00000000000000080","10.42.1.0/24"],"security group initially absent":[],
          "scoped ingress metadata":rule,"duplicate did not add ingress":rule,"ingress removed":[]},
          [run+" security group",run+" subnet",run+" vpc"])
    if case=="container_metadata":
        return ({"repository identity":"arn:aws:ecr:us-east-1:000000000000:repository/"+run+"-images",
          "repository immutable tag setting":"IMMUTABLE","cluster identity":"arn:aws:ecs:us-east-1:000000000000:cluster/"+run,
          "cluster active":"ACTIVE","cluster no running tasks":0,"repository no images":[]},
          [run+" cluster",run+"-images repository"])
    require(case=="kms_context","unknown domain case")
    digest=sha(b"synthetic invoice payload")
    return ({"key enabled":"Enabled","alias points to key":"8c8fc81d-a634-45eb-b536-c17b95693a2e",
          "ciphertext differs from input":True,"roundtrip digest":digest,"correct context still decrypts":digest,"key disabled":"Disabled"},
          [run+" alias",run+" key"])

def load(root,helper,runner):
    raw=safe.read_regular(root,"manifest.json")
    require(sha(raw)==MANIFEST_SHA256,"domain manifest digest mismatch")
    m=safe.parse_json(raw)
    require(m["parentCommit"]==PARENT and m["sdkVersion"]=="1.44.20" and m["emulatorVersion"]=="Version: 1.0.322","domain snapshot identity")
    expected_files={"domain_lab.py"}|{"evidence/"+k+".json" for k in RUNS}
    require(set(m["files"])==expected_files,"domain archive scope")
    actual={p.name for p in safe.checked_directory(root/"evidence").iterdir() if p.suffix.lower()==".json"}
    require(actual=={k+".json" for k in RUNS},"domain report set")
    files={}
    for name,digest in m["files"].items():
        data=safe.read_regular(root,name)
        require(sha(data)==digest,"domain archive digest mismatch: "+name)
        files[name]=data
    reports=[];workloads=[]
    for run,(case,status,digest) in RUNS.items():
        doc=safe.parse_json(files["evidence/"+run+".json"])
        validate(doc,run,helper,runner,files["domain_lab.py"])
        reports.append((ref(run),doc))
        if status!="pass":continue
        services,tier,limits={
          "secrets_lifecycle":(["secretsmanager"],"stateful","Synthetic String version lifecycle with exact digest readbacks; not KMS integration, real secret storage security or automatic rotation."),
          "network_topology":(["ec2"],"control_plane_lifecycle","Tagged VPC, subnet and security-group metadata; duplicate ingress rejected; no packet flow, routing or enforcement. Cleanup checked by scoped filters; child listings did not guard pagination, and ingress projection covered IPv4 only (not IPv6, group or prefix-list sources)."),
          "container_metadata":(["ecr","ecs"],"control_plane_lifecycle","Empty repository and cluster metadata only; no image push/pull, tag overwrite test, task execution or Docker. ECS cleanup accepts INACTIVE, not permanent record absence. Empty image listing did not guard pagination.")
        }[case]
        c=doc["cases"][0]
        workloads.append(dict(id=case,services=services,tier=tier,assertions=len(c["checks"]),cleanupChecks=len(c["cleanup"]),
            report=ref(run),evidenceKind="recorded_typed_checks_and_ordered_calls",limits=limits,
            isolation="loopback-only network and disposable PID namespaces; not filesystem sandboxed"))
    caveats=[dict(service="kms",operation="ScheduleKeyDeletion",status="pending_key_deletion_review",
        report=ref("ecosys-c93674725a9241bb87276641"),
        detail="Encrypt/decrypt and three negative controls passed; alias absent, key PendingDeletion. Permanent key absence not verified. Disposable emulator exited; no production cryptographic or IAM guarantees.")]
    return workloads,reports,caveats

def validate(doc,run,helper,runner,source):
    case,status,digest=RUNS[run]
    require(sha(sl.canonical(doc))==digest,"domain reviewed report content mismatch")
    require(doc["run"]==run and doc["requestedCase"]==case and doc["result"]==status and doc["schemaVersion"]=="1.0.0","domain run identity")
    require(doc["baseCommit"]==sl.BASE and doc["account"]=="000000000000" and doc["region"]=="us-east-1" and doc["origin"]=="https://127.0.0.1:9297" and doc["sdk"]=="1.44.20" and doc["parity"]=="unmeasured","domain environment mismatch")
    require(doc["sourceSha256"]==sha(helper) and doc["runnerBaseSha256"]==sha(runner) and doc["workloadSha256"]==sha(source),"domain source binding mismatch")
    require(doc["host"]["build"][0]=="Version: 1.0.322" and doc["host"]["build"][-1]=="Commit: 7753983c6e495ec3612695b1336bf4936fc7b7fd" and doc["host"]["telemetryFlag"]=="off","domain emulator identity")
    d=doc["isolation"]["details"]
    require(d["interfaces"]==["lo"] and d["mainRoutes"]==[] and type(d["innerPid"]) is int and d["innerPid"]==1 and doc["isolation"]["filesystem"]=="not sandboxed","domain isolation scope")
    t=doc["teardown"]
    require(t["ownedEmulatorExited"] is True and type(t["exitCode"]) is int and t["exitCode"]==0,"domain teardown")
    require(len(doc["cases"])==1,"domain case count")
    c=doc["cases"][0]
    require(c["id"]==case and c["behavior"]=="pass" and "error" not in c,"domain behavior verdict")
    checks,resources=expected(run,case)
    require(len(c["checks"])==len(checks) and {x["name"] for x in c["checks"]}==set(checks),"domain assertion coverage")
    for x in c["checks"]:
        require(sl.canonical(x["observed"])==sl.canonical(x["expected"])==sl.canonical(checks[x["name"]]),"domain assertion mismatch")
    require([x["resource"] for x in c["cleanup"]]==resources,"domain cleanup scope")
    if case=="kms_context":
        require(doc["keyClosure"]=={"keyState":"PendingDeletion","permanentAbsence":"NOT_VERIFIED"} and c["cleanup"][0]["absence"]=="verified" and c["cleanup"][1]["absence"]=="unverified","KMS closure scope")
        negative=[(x["operation"],x.get("code")) for x in doc["calls"] if x["phase"]=="negative" and x["result"]=="api_error"]
        require(negative==[("Decrypt","InvalidCiphertextException"),("Decrypt","InvalidCiphertextException"),("Encrypt","DisabledException")],"KMS negative controls")
    else:
        require(all(x["absence"]=="verified" and "deleteError" not in x and "verifyError" not in x for x in c["cleanup"]),"domain cleanup not verified")
