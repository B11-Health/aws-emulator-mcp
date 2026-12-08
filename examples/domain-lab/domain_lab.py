"""Fixed synthetic security and infrastructure contracts, isolated native emulator."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import time
HERE=Path(__file__).resolve().parent
parent=HERE.parent/"infrastructure-lab/isolated_lab.py"
spec=importlib.util.spec_from_file_location("isolated_lab",parent)
lab=importlib.util.module_from_spec(spec)
spec.loader.exec_module(lab)
ACCOUNT=lab.ACCOUNT
REGION=lab.REGION

def secrets_lifecycle(r,n):
    name=r.name
    def absent():r.missing("secretsmanager","DescribeSecret",{"ResourceNotFoundException"},SecretId=name)
    absent()
    def delete():
        r.call("secretsmanager","DeleteSecret",SecretId=name,ForceDeleteWithoutRecovery=True)
        for _ in range(10):
            try:absent();return
            except n.CheckFailure:time.sleep(.25)
        raise n.CheckFailure("secret absence deadline")
    r.cleanup(name+" secret",delete,absent)
    r.phase="positive"
    a="synthetic-config-alpha";b="synthetic-config-beta"
    v1="11111111-1111-4111-8111-111111111111";v2="22222222-2222-4222-8222-222222222222"
    created=r.call("secretsmanager","CreateSecret",Name=name,SecretString=a,ClientRequestToken=v1)
    r.check("secret version one",created["VersionId"],v1)
    desc=r.call("secretsmanager","DescribeSecret",SecretId=name)
    r.check("secret identity",desc["Name"],name)
    def read(stage):
        result=r.call("secretsmanager","GetSecretValue",SecretId=name,VersionStage=stage)
        return [result["VersionId"],hashlib.sha256(result["SecretString"].encode()).hexdigest()]
    r.check("initial value hash",read("AWSCURRENT"),[v1,hashlib.sha256(a.encode()).hexdigest()])
    r.call("secretsmanager","PutSecretValue",SecretId=name,SecretString=b,ClientRequestToken=v2)
    r.check("current rotated value",read("AWSCURRENT"),[v2,hashlib.sha256(b.encode()).hexdigest()])
    r.check("previous retained value",read("AWSPREVIOUS"),[v1,hashlib.sha256(a.encode()).hexdigest()])
    r.phase="negative"
    r.missing("secretsmanager","GetSecretValue",{"ResourceNotFoundException","InvalidRequestException"},SecretId=name,VersionStage="MCP_ABSENT")
    r.check("negative read preserved current",read("AWSCURRENT"),[v2,hashlib.sha256(b.encode()).hexdigest()])

def kms_context(r,n):
    # AWS KMS schedules key deletion, not immediate permanent deletion.
    # Retain explicit key closure status; never call PendingDeletion absence.
    name=r.name
    alias="alias/"+name
    def alias_absent():r.missing("kms","DescribeKey",{"NotFoundException"},KeyId=alias)
    alias_absent()
    key={"id":None}
    def close_key():
        if key["id"] is None:raise n.CheckFailure("key receipt unavailable")
        r.call("kms","ScheduleKeyDeletion",KeyId=key["id"],PendingWindowInDays=7)
    def key_absent():
        if key["id"] is None:raise n.CheckFailure("key receipt unavailable")
        info=r.call("kms","DescribeKey",KeyId=key["id"])["KeyMetadata"]
        r.data["keyClosure"]={"keyState":info["KeyState"],"permanentAbsence":"NOT_VERIFIED"}
        raise n.CheckFailure("scheduled deletion is not permanent absence")
    r.cleanup(name+" key",close_key,key_absent)
    r.phase="positive"
    meta=r.call("kms","CreateKey",Description=name,KeyUsage="ENCRYPT_DECRYPT",KeySpec="SYMMETRIC_DEFAULT",Origin="AWS_KMS")["KeyMetadata"]
    key["id"]=meta["KeyId"]
    r.check("key enabled",r.call("kms","DescribeKey",KeyId=key["id"])["KeyMetadata"]["KeyState"],"Enabled")
    r.cleanup(name+" alias",lambda:r.call("kms","DeleteAlias",AliasName=alias),alias_absent)
    r.call("kms","CreateAlias",AliasName=alias,TargetKeyId=key["id"])
    r.check("alias points to key",r.call("kms","DescribeKey",KeyId=alias)["KeyMetadata"]["KeyId"],key["id"])
    plaintext=b"synthetic invoice payload"
    context={"tenant":"synthetic-a","document":name}
    encrypted=r.call("kms","Encrypt",KeyId=alias,Plaintext=plaintext,EncryptionContext=context)["CiphertextBlob"]
    r.check("ciphertext differs from input",bool(encrypted) and encrypted!=plaintext,True)
    decrypted=r.call("kms","Decrypt",CiphertextBlob=encrypted,EncryptionContext=context,KeyId=key["id"])["Plaintext"]
    r.check("roundtrip digest",hashlib.sha256(decrypted).hexdigest(),hashlib.sha256(plaintext).hexdigest())
    r.phase="negative"
    r.missing("kms","Decrypt",{"InvalidCiphertextException"},CiphertextBlob=encrypted,EncryptionContext={"tenant":"synthetic-b","document":name},KeyId=key["id"])
    mutated=encrypted[:-1]+bytes([encrypted[-1]^1])
    r.missing("kms","Decrypt",{"InvalidCiphertextException"},CiphertextBlob=mutated,EncryptionContext=context,KeyId=key["id"])
    r.check("correct context still decrypts",hashlib.sha256(r.call("kms","Decrypt",CiphertextBlob=encrypted,EncryptionContext=context,KeyId=key["id"])["Plaintext"]).hexdigest(),hashlib.sha256(plaintext).hexdigest())
    r.call("kms","DisableKey",KeyId=key["id"])
    r.check("key disabled",r.call("kms","DescribeKey",KeyId=key["id"])["KeyMetadata"]["KeyState"],"Disabled")
    r.missing("kms","Encrypt",{"DisabledException","KMSInvalidStateException"},KeyId=key["id"],Plaintext=plaintext,EncryptionContext=context)

def network_topology(r,n):
    name=r.name; owned={}
    def named_vpcs():
        result=r.call("ec2","DescribeVpcs",Filters=[{"Name":"tag:Name","Values":[name]}])
        lab.require(not result.get("NextToken"),"unexpected VPC pagination")
        return result["Vpcs"]
    r.check("named VPC absent",named_vpcs(),[])
    def delete_vpc():
        for v in named_vpcs():r.call("ec2","DeleteVpc",VpcId=v["VpcId"])
    def absent_vpc():
        if named_vpcs():raise n.CheckFailure("VPC remains")
    r.cleanup(name+" vpc",delete_vpc,absent_vpc)
    r.phase="positive"
    tags=lambda kind:[{"ResourceType":kind,"Tags":[{"Key":"Name","Value":name}]}]
    vpc=r.call("ec2","CreateVpc",CidrBlock="10.42.0.0/16",TagSpecifications=tags("vpc"))["Vpc"]["VpcId"]
    r.check("VPC CIDR",r.call("ec2","DescribeVpcs",VpcIds=[vpc])["Vpcs"][0]["CidrBlock"],"10.42.0.0/16")
    def child(kind,op,delete,ids,key,field,params):
        r.phase="precondition"
        filters=[{"Name":"vpc-id","Values":[vpc]},{"Name":"tag:Name","Values":[name]}]
        def items():return r.call("ec2",op,Filters=filters)[field]
        r.check(kind+" initially absent",items(),[])
        def remove():
            for x in items():r.call("ec2",delete,**{key:x[ids]})
        def absent():
            if items():raise n.CheckFailure(kind+" remains")
        r.cleanup(name+" "+kind,remove,absent)
        r.phase="positive"
        return r.call("ec2",params[0],**params[1])
    subnet=child("subnet","DescribeSubnets","DeleteSubnet","SubnetId","SubnetId","Subnets",
        ("CreateSubnet",{"VpcId":vpc,"CidrBlock":"10.42.1.0/24","TagSpecifications":tags("subnet")}))["Subnet"]["SubnetId"]
    info=r.call("ec2","DescribeSubnets",SubnetIds=[subnet])["Subnets"][0]
    r.check("subnet belongs to VPC",[info["VpcId"],info["CidrBlock"]],[vpc,"10.42.1.0/24"])
    group=child("security group","DescribeSecurityGroups","DeleteSecurityGroup","GroupId","GroupId","SecurityGroups",
        ("CreateSecurityGroup",{"VpcId":vpc,"GroupName":name,"Description":"Synthetic web ingress","TagSpecifications":tags("security-group")}))["GroupId"]
    rule={"IpProtocol":"tcp","FromPort":443,"ToPort":443,"IpRanges":[{"CidrIp":"10.42.1.0/24"}]}
    r.call("ec2","AuthorizeSecurityGroupIngress",GroupId=group,IpPermissions=[rule])
    def observe_rule():
        info=r.call("ec2","DescribeSecurityGroups",GroupIds=[group])["SecurityGroups"][0]
        return [[p["IpProtocol"],p["FromPort"],p["ToPort"],sorted(x["CidrIp"] for x in p.get("IpRanges",[]))] for p in info["IpPermissions"]]
    r.check("scoped ingress metadata",observe_rule(),[["tcp",443,443,["10.42.1.0/24"]]])
    r.phase="negative"
    r.missing("ec2","AuthorizeSecurityGroupIngress",{"InvalidPermission.Duplicate"},GroupId=group,IpPermissions=[rule])
    r.check("duplicate did not add ingress",observe_rule(),[["tcp",443,443,["10.42.1.0/24"]]])
    r.phase="positive"
    r.call("ec2","RevokeSecurityGroupIngress",GroupId=group,IpPermissions=[rule])
    r.check("ingress removed",observe_rule(),[])
    # No instances or network packets are created; metadata semantics only.

def container_metadata(r,n):
    name=r.name
    repo=name+"-images";cluster=name
    def repo_absent():r.missing("ecr","DescribeRepositories",{"RepositoryNotFoundException"},repositoryNames=[repo])
    def cluster_absent():
        d=r.call("ecs","DescribeClusters",clusters=[cluster])
        if d.get("clusters") and any(x.get("status")!="INACTIVE" for x in d["clusters"]):raise n.CheckFailure("cluster active")
        if not d.get("clusters") and not any(x.get("reason")=="MISSING" for x in d.get("failures",[])):raise n.CheckFailure("missing cluster not established")
    repo_absent();cluster_absent()
    r.cleanup(repo+" repository",lambda:r.call("ecr","DeleteRepository",repositoryName=repo,force=False),repo_absent)
    r.phase="positive"
    e=r.call("ecr","CreateRepository",repositoryName=repo,imageTagMutability="IMMUTABLE")["repository"]
    d=r.call("ecr","DescribeRepositories",repositoryNames=[repo])["repositories"][0]
    r.check("repository identity",d["repositoryArn"],e["repositoryArn"])
    r.check("repository immutable tag setting",d["imageTagMutability"],"IMMUTABLE")
    r.phase="negative"
    r.missing("ecr","CreateRepository",{"RepositoryAlreadyExistsException"},repositoryName=repo)
    r.phase="positive"
    r.cleanup(cluster+" cluster",lambda:r.call("ecs","DeleteCluster",cluster=cluster),cluster_absent)
    c=r.call("ecs","CreateCluster",clusterName=cluster)["cluster"]
    got=r.call("ecs","DescribeClusters",clusters=[cluster])["clusters"][0]
    r.check("cluster identity",got["clusterArn"],c["clusterArn"])
    r.check("cluster active",got["status"],"ACTIVE")
    r.check("cluster no running tasks",got["runningTasksCount"],0)
    r.check("repository no images",r.call("ecr","ListImages",repositoryName=repo)["imageIds"],[])
    # This proves control-plane resource metadata, not a container runtime.

import os, subprocess, tempfile
def run(case,folder):
    isolation=lab.namespace()
    binary_version=subprocess.check_output([str(lab.BINARY),"-v"],text=True,timeout=4).strip().splitlines()
    lab.require(binary_version[0]==lab.PINNED_VERSION and binary_version[-1]==lab.PINNED_COMMIT,"unexpected emulator build")
    with tempfile.TemporaryDirectory(prefix="mcp-isolated-home-") as d:
        home=Path(d)
        # Keep the child environment deliberately small and credential-free.
        os.environ.clear()
        os.environ.update(HOME=str(home),PATH="/usr/bin:/bin",LANG="C.UTF-8",AWS_EC2_METADATA_DISABLED="true")
        process=subprocess.Popen([str(lab.BINARY),"--bind","127.0.0.1","--port","9297","--telemetry","off","--auth","on","--idle-timeout","20"],
                                 env=dict(os.environ),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        n=None;r=None
        try:
            lab.wait_ready(process,home)
            n=lab.load_helpers()
            r=n.Run(folder)
            r.data["workloadSha256"]=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
            r.data["host"]={"build":binary_version,"binarySha256":hashlib.sha256(lab.BINARY.read_bytes()).hexdigest(),
                            "caFileSha256":hashlib.sha256(n.CA.read_bytes()).hexdigest(),
                            "telemetryFlag":"off","listenerPid":process.pid}
            r.data["isolation"]={"network":"loopback-only Linux network namespace","process":"disposable PID namespace","filesystem":"not sandboxed","details":isolation}
            r.data["requestedCase"]=case
            r.data["runnerBaseSha256"]=hashlib.sha256(parent.read_bytes()).hexdigest()
            lab.require(n.boto3.__version__==n.botocore.__version__=="1.44.20","SDK version mismatch")
            sys.addaudithook(n.guard_socket)
            r.session=n.make_session()
            lab.require(r.call("sts","GetCallerIdentity")["Account"]==ACCOUNT,"unexpected STS identity")
            r.data["account"]=ACCOUNT
            fn={"secrets_lifecycle":secrets_lifecycle,"kms_context":kms_context,"network_topology":network_topology,"container_metadata":container_metadata}[case]
            r.execute(lab.lambda_runner(n,fn))
            c=r.data["cases"][0]
            r.data["result"]="pass" if c["behavior"]=="pass" and c["checks"] and c["cleanup"] and all(x["absence"]=="verified" and "deleteError" not in x for x in c["cleanup"]) else "review"
        except Exception as exc:
            if r is None:raise
            r.data.update(result="blocked",error=type(exc).__name__,reason=type(exc).__name__)
        finally:
            if process.poll() is None:
                process.terminate()
                try:process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill();process.wait(timeout=3)
            if r is not None:
                r.data["teardown"]={"ownedEmulatorExited":process.poll() is not None,"exitCode":process.returncode,
                                   "namespaceExitExpected":True,"sameSessionCleanupRequiredForPass":True}
                if not r.data["teardown"]["ownedEmulatorExited"]:r.data["result"]="review"
                r.data["finished"]=n.UTC();r.flush()
        print(r.path,r.data["result"])
        return int(r.data["result"]!="pass")





if __name__=="__main__":
    if len(sys.argv)!=3 or sys.argv[1] not in ("secrets_lifecycle","kms_context","network_topology","container_metadata") or not Path(sys.argv[2]).is_dir():raise SystemExit("usage: domain_lab.py CASE EXISTING_EVIDENCE_DIRECTORY")
    sys.exit(run(sys.argv[1],Path(sys.argv[2]).resolve()))
