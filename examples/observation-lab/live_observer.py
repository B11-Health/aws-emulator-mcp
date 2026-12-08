"""Read-only live observer; separate process, same local OS trust domain."""
import hashlib,importlib.util,json,os,re,sqlite3,subprocess,sys,time
from pathlib import Path
from contextlib import closing
HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location("isolated_lab",HERE.parent/"infrastructure-lab/isolated_lab.py")
lab=importlib.util.module_from_spec(spec)
spec.loader.exec_module(lab)
def sha(b):return hashlib.sha256(b).hexdigest()
def require(ok,msg):
    if not ok:raise ValueError(msg)
def canonical(x):return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
def observe(name,challenge,mode):
    require(re.fullmatch(r"ecosys-[0-9a-f]{24}",name) and re.fullmatch(r"[0-9a-f]{32}",challenge),"identity")
    require(mode in ("live","absent") and os.getpid()>1,"mode or PID")
    links=json.loads(subprocess.check_output(["/usr/sbin/ip","-j","link"],timeout=2))
    routes=json.loads(subprocess.check_output(["/usr/sbin/ip","-j","route","show","table","main"],timeout=2))
    require([x["ifname"] for x in links]==["lo"] and routes==[],"network scope")
    n=lab.load_helpers()
    require(n.boto3.__version__==n.botocore.__version__=="1.44.20","SDK version")
    sys.addaudithook(n.guard_socket)
    session=n.make_session()
    allowed={"sts":{"GetCallerIdentity"},"kinesis":{"DescribeStreamSummary","ListShards","GetShardIterator","GetRecords"},"s3":{"HeadBucket","ListObjectsV2","GetObject"},"glue":{"GetDatabase","GetTable"}}
    out={"schemaVersion":1,"run":name,"challenge":challenge,"mode":mode,"pid":os.getpid(),
        "netNamespace":os.readlink("/proc/self/ns/net"),"pidNamespace":os.readlink("/proc/self/ns/pid"),
        "sourceSha256":sha(Path(__file__).read_bytes()),"checks":[],"calls":[],
        "scope":"separate read-only process; same OS trust domain"}
    def call(s,o,**kw):
        require(o in allowed.get(s,set()),"operation not permitted")
        cfg=n.Config(connect_timeout=1,read_timeout=2,retries={"total_max_attempts":1},proxies={},inject_host_prefix=False,ignore_configured_endpoint_urls=True,endpoint_discovery_enabled=False)
        row={"service":s,"operation":o}
        out["calls"].append(row)
        try:
            with closing(session.client(s,endpoint_url=n.ORIGIN,verify=str(n.CA),config=cfg)) as c:
                c.meta.events.register_first("before-send.*.*",n.guard_url)
                v=getattr(c,n.xform_name(o))(**kw)
                row["http"]=v["ResponseMetadata"]["HTTPStatusCode"]
                if s=="s3" and o=="GetObject":
                    with v["Body"] as body:raw=body.read(65537)
                    require(len(raw)<=65536,"object bound")
                    return raw
                return v
        except n.ClientError as e:
            row.update(http=e.response["ResponseMetadata"]["HTTPStatusCode"],code=e.response["Error"]["Code"])
            raise
    def check(name,observed,expected):
        out["checks"].append({"name":name,"observed":observed,"expected":expected,"pass":canonical(observed)==canonical(expected)})
    def absent(s,o,codes,**kw):
        try:call(s,o,**kw)
        except n.ClientError as e:
            require(e.response["Error"]["Code"] in codes and 400<=e.response["ResponseMetadata"]["HTTPStatusCode"]<500,"absence error")
            return True
        return False
    db=name.replace("-","_")
    dbfile=Path(os.environ["HOME"])/"analytics.sqlite3"
    check("local STS identity",call("sts","GetCallerIdentity")["Account"],"000000000000")
    if mode=="absent":
        check("stream absent",absent("kinesis","DescribeStreamSummary",{"ResourceNotFoundException"},StreamName=name),True)
        check("bucket absent",absent("s3","HeadBucket",{"404","NoSuchBucket","NotFound"},Bucket=name),True)
        check("catalog table absent",absent("glue","GetTable",{"EntityNotFoundException"},DatabaseName=db,Name="sales"),True)
        check("catalog database absent",absent("glue","GetDatabase",{"EntityNotFoundException"},Name=db),True)
        check("SQLite files absent",sorted(p.name for p in dbfile.parent.glob("analytics.sqlite3*")),[])
    else:
        unique=[[f"sale-{i}-{challenge}",region,amount] for i,region,amount in [(1,"east",10),(2,"west",7),(3,"east",15),(4,"west",3)]]
        rows=unique+[unique[1]]
        expected=[json.dumps(row,separators=(",",":")).encode() for row in rows]
        csv=("id,region,amount\n"+"".join(",".join(map(str,row))+"\n" for row in rows)).encode()
        summary=canonical({"challenge":challenge,"regions":[["east",25,2],["west",10,2]],"uniqueSales":4})
        state=call("kinesis","DescribeStreamSummary",StreamName=name)["StreamDescriptionSummary"]
        check("stream state",[state["StreamStatus"],state["OpenShardCount"]],["ACTIVE",1])
        v=call("kinesis","ListShards",StreamName=name)
        check("complete shard inventory",[len(v["Shards"]),bool(v.get("NextToken"))],[1,False])
        require(len(v["Shards"])==1 and not v.get("NextToken"),"shard inventory")
        sid=v["Shards"][0]["ShardId"]
        token=call("kinesis","GetShardIterator",StreamName=name,ShardId=sid,ShardIteratorType="TRIM_HORIZON")["ShardIterator"]
        records=[]
        for _ in range(6):
            v=call("kinesis","GetRecords",ShardIterator=token,Limit=100)
            records.extend(v["Records"]);token=v["NextShardIterator"]
            if len(records)>=5:break
            time.sleep(.1)
        check("exact event bytes",[sha(x["Data"]) for x in records],[sha(x) for x in expected])
        seq=[x["SequenceNumber"] for x in records]
        check("strict sequence order",len(seq)==5 and all(re.fullmatch(r"[0-9]{1,129}",x) for x in seq) and all(int(a)<int(b) for a,b in zip(seq,seq[1:])),True)
        out["sequenceReceipts"]=seq
        check("partition keys",[x["PartitionKey"] for x in records],["synthetic-sales"]*5)
        extra=[]
        for _ in range(2):
            time.sleep(.1)
            v=call("kinesis","GetRecords",ShardIterator=token,Limit=100)
            extra.extend(v["Records"]);token=v["NextShardIterator"]
        check("bounded trailing events",[sha(x["Data"]) for x in extra],[])
        listing=call("s3","ListObjectsV2",Bucket=name)
        check("complete object inventory",[sorted(x["Key"] for x in listing.get("Contents",[])),bool(listing.get("IsTruncated")),bool(listing.get("NextContinuationToken"))],[["input/sales.csv","results/summary.json"],False,False])
        check("exact source object",sha(call("s3","GetObject",Bucket=name,Key="input/sales.csv")),sha(csv))
        check("exact published result",sha(call("s3","GetObject",Bucket=name,Key="results/summary.json")),sha(summary))
        check("catalog database",call("glue","GetDatabase",Name=db)["Database"]["Name"],db)
        sd=call("glue","GetTable",DatabaseName=db,Name="sales")["Table"]["StorageDescriptor"]
        check("catalog source",sd["Location"],"s3://"+name+"/input/")
        check("catalog schema",[[x["Name"],x["Type"]] for x in sd["Columns"]],[["id","string"],["region","string"],["amount","int"]])
        require(dbfile.is_file() and not dbfile.is_symlink(),"missing SQLite data")
        with closing(sqlite3.connect(dbfile.as_uri()+"?mode=ro",uri=True,timeout=2)) as con:
            con.execute("PRAGMA query_only=ON")
            check("durable rows",[list(x) for x in con.execute("SELECT id,region,amount FROM sales ORDER BY id")],unique)
            check("independent SQL aggregates",[list(x) for x in con.execute("SELECT region,SUM(amount),COUNT(*) FROM sales GROUP BY region ORDER BY region")],[["east",25,2],["west",10,2]])
    out["failedChecks"]=[x["name"] for x in out["checks"] if not x["pass"]]
    out["result"]="pass" if not out["failedChecks"] else "mismatch"
    return out
if __name__=="__main__":
    try:
        require(len(sys.argv)==4,"usage: live_observer.py RUN CHALLENGE MODE")
        result=observe(*sys.argv[1:])
        print(json.dumps(result,separators=(",",":")))
        sys.exit(0 if result["result"]=="pass" else 3)
    except Exception as e:
        print(json.dumps({"result":"error","error":type(e).__name__}))
        sys.exit(2)
