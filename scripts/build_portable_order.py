"""Build and verify a source-only order blueprint candidate, entirely offline.

This is a narrow structural guard for one template, not cfn-lint or AWS
CloudFormation validation. Never uploads artifacts or deploys a stack.
"""
import argparse,hashlib,io,json,sys,zipfile
from pathlib import Path
import verify_app_evidence as safe
ROOT=Path(__file__).resolve().parents[1]
LAB=ROOT/"examples/portable-order-blueprint"
SOURCE=("lambda_entry.py","order_core.py")
OUTPUT={"source-only.zip","template.json","runtime-requirements.txt","manifest.json"}
REVIEWED_RUNTIME=b"boto3==1.44.20\nbotocore==1.44.20\n"

def need(ok,msg):
    if not ok:raise ValueError(msg)
def equal(a,b):
    return json.dumps(a,sort_keys=True,separators=(",",":"),allow_nan=False)==json.dumps(b,sort_keys=True,separators=(",",":"),allow_nan=False)
def check(a,b,msg):need(equal(a,b),msg)
def sha(b):return hashlib.sha256(b).hexdigest()
def ref(x):return {"Ref":x}
def sub(x):return {"Fn::Sub":x}
def attr(a,b):return {"Fn::GetAtt":[a,b]}
def properties(r,name,type):
    check(r[name]["Type"],type,"resource type: "+name)
    return r[name]["Properties"]

def validate_template(t):
    need(type(t) is dict and set(t)=={"AWSTemplateFormatVersion","Description","Parameters","Resources","Outputs"},"template fields")
    check(t["AWSTemplateFormatVersion"],"2010-09-09","template version")
    check(set(t["Parameters"])=={"ArtifactBucket","ArtifactKey","ArtifactVersion","FunctionName"},True,"parameter inventory")
    r=t["Resources"]
    expected={"OrdersTable","OrderLogGroup","OrderRole","OrderFunction","OrdersApi","OrderIntegration","OrderRoute","OrderStage","AllowGatewayInvoke"}
    need(type(r) is dict and set(r)==expected,"resource inventory")
    # Exact key and data-retention policy for this blueprint.
    table=properties(r,"OrdersTable","AWS::DynamoDB::Table")
    check(table,{"BillingMode":"PAY_PER_REQUEST","AttributeDefinitions":[{"AttributeName":"id","AttributeType":"S"}],
        "KeySchema":[{"AttributeName":"id","KeyType":"HASH"}],"SSESpecification":{"SSEEnabled":True},
        "PointInTimeRecoverySpecification":{"PointInTimeRecoveryEnabled":True}},"table configuration")
    check([r["OrdersTable"].get("DeletionPolicy"),r["OrdersTable"].get("UpdateReplacePolicy")],["Retain","Retain"],"table retention")
    logs=properties(r,"OrderLogGroup","AWS::Logs::LogGroup")
    check(logs,{"LogGroupName":sub("/aws/lambda/${FunctionName}"),"RetentionInDays":30},"log group configuration")
    role=properties(r,"OrderRole","AWS::IAM::Role")
    trust={"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}
    statements=[{"Effect":"Allow","Action":"dynamodb:PutItem","Resource":attr("OrdersTable","Arn")},
        {"Effect":"Allow","Action":["logs:CreateLogStream","logs:PutLogEvents"],"Resource":sub("arn:${AWS::Partition}:logs:${AWS::Region}:${AWS::AccountId}:log-group:/aws/lambda/${FunctionName}:log-stream:*")}]
    check(role,{"AssumeRolePolicyDocument":trust,"Policies":[{"PolicyName":"OrderWriteOnly","PolicyDocument":{"Version":"2012-10-17","Statement":statements}}]},"role scope")
    fn=properties(r,"OrderFunction","AWS::Lambda::Function")
    check(fn,{"FunctionName":ref("FunctionName"),"Runtime":"python3.12","Handler":"lambda_entry.lambda_handler",
        "Role":attr("OrderRole","Arn"),"Architectures":["x86_64"],"Timeout":10,"MemorySize":256,
        "Code":{"S3Bucket":ref("ArtifactBucket"),"S3Key":ref("ArtifactKey"),"S3ObjectVersion":ref("ArtifactVersion")},
        "Environment":{"Variables":{"ORDERS_TABLE":ref("OrdersTable")}}},"function contract")
    check(r["OrderFunction"]["DependsOn"],["OrderLogGroup"],"log provisioning order")

    check(properties(r,"OrdersApi","AWS::ApiGatewayV2::Api"),{"Name":sub("${FunctionName}-api"),"ProtocolType":"HTTP"},"HTTP API")
    check(properties(r,"OrderIntegration","AWS::ApiGatewayV2::Integration"),{"ApiId":ref("OrdersApi"),"IntegrationType":"AWS_PROXY",
        "IntegrationUri":attr("OrderFunction","Arn"),"PayloadFormatVersion":"2.0","TimeoutInMillis":12000},"integration contract")
    check(properties(r,"OrderRoute","AWS::ApiGatewayV2::Route"),{"ApiId":ref("OrdersApi"),"RouteKey":"POST /orders","AuthorizationType":"AWS_IAM",
        "Target":sub("integrations/${OrderIntegration}")},"authenticated route")
    check(properties(r,"OrderStage","AWS::ApiGatewayV2::Stage"),{"ApiId":ref("OrdersApi"),"StageName":"$default","AutoDeploy":True,
        "DefaultRouteSettings":{"ThrottlingBurstLimit":10,"ThrottlingRateLimit":5}},"stage contract")
    check(r["OrderStage"]["DependsOn"],["OrderRoute","AllowGatewayInvoke"],"stage provisioning order")
    arn=sub("arn:${AWS::Partition}:execute-api:${AWS::Region}:${AWS::AccountId}:${OrdersApi}/$default/POST/orders")
    check(properties(r,"AllowGatewayInvoke","AWS::Lambda::Permission"),{"Action":"lambda:InvokeFunction",
        "FunctionName":attr("OrderFunction","Arn"),"Principal":"apigateway.amazonaws.com","SourceArn":arn},"invoke permission scope")
    for name,row in r.items():
        keys={"Type","Properties"}
        if name=="OrdersTable":keys|={"DeletionPolicy","UpdateReplacePolicy"}
        if name in ("OrderFunction","OrderStage"):keys.add("DependsOn")
        need(set(row)==keys,"unexpected resource fields: "+name)
    params=t["Parameters"]
    for name,expected in {
        "ArtifactBucket":{"Type":"String","MinLength":3,"MaxLength":63},
        "ArtifactKey":{"Type":"String","MinLength":1,"MaxLength":1024},
        "ArtifactVersion":{"Type":"String","MinLength":1,"AllowedPattern":"(?!null$).+"},
        "FunctionName":{"Type":"String","AllowedPattern":"[A-Za-z0-9_-]{1,64}"},
    }.items():
        need(type(params[name].get("Description")) is str,"parameter description")
        check({k:v for k,v in params[name].items() if k!="Description"},expected,"parameter contract: "+name)
    check(t["Outputs"],{"ApiEndpoint":{"Value":attr("OrdersApi","ApiEndpoint")},
        "OrdersTableName":{"Value":ref("OrdersTable")},
        "CallerInvokeArn":{"Description":"Exact route ARN for separately managed caller policy. No caller is granted permission by this template.","Value":arn}},"output scope")
    return {"status":"PASS","scope":"fixed template structure only","resources":len(r)}

def source_zip(files):
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w",compression=zipfile.ZIP_STORED) as archive:
        for name,raw in sorted(files.items()):
            info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0))
            info.create_system=3
            info.external_attr=(0o100644<<16)
            archive.writestr(info,raw)
    return out.getvalue()

def candidate():
    files={p:safe.read_regular(LAB,p) for p in SOURCE}
    for name,raw in files.items():compile(raw,name,"exec")
    template=safe.read_regular(LAB,"template.json")
    checks=validate_template(safe.parse_json(template))
    runtime=safe.read_regular(LAB,"runtime-requirements.txt")
    need(runtime==REVIEWED_RUNTIME,"reviewed SDK versions differ")
    outputs={"source-only.zip":source_zip(files),"template.json":template,"runtime-requirements.txt":runtime}
    manifest={"schemaVersion":1,"blueprint":"portable-order-intake",
        "status":"HOLD_DEPLOYMENT","executionAuthority":"NONE","productionParity":"UNVERIFIED",
        "sourceFiles":{p:sha(raw) for p,raw in files.items()},
        "files":{p:sha(raw) for p,raw in outputs.items()},
        "templateStructure":checks,"dependenciesPackaged":False,
        "gate":{"artifact":"SOURCE_ONLY","testExecution":"NOT_RUN_BY_BUILDER",
        "required":["resolve and vendor all pinned runtime dependencies with hashes",
          "validate exact template against AWS resource schemas",
          "validate package on target Lambda runtime",
          "authorize staging and verify IAM allow/deny and scoped invoke",
          "exercise deployed HTTP route and native DynamoDB conditional writes",
          "exercise concurrent and ambiguous-commit cases against staging",
          "review retention, costs, rollback, and operator-owned cleanup"]}}
    outputs["manifest.json"]=(json.dumps(manifest,sort_keys=True,indent=2)+"\n").encode()
    return outputs

def build(out):
    outputs=candidate()
    parent=safe.checked_directory(out.parent)
    need(out.name not in ("",".",".."),"invalid output directory")
    out=parent/out.name
    out.mkdir()
    for name,raw in outputs.items():
        with (out/name).open("xb") as fp:fp.write(raw)
    return safe.parse_json(outputs["manifest.json"])

def verify(out):
    out=safe.checked_directory(out)
    need({p.name for p in out.iterdir()}==OUTPUT,"candidate inventory")
    outputs=candidate()
    for name,raw in outputs.items():
        need(safe.read_regular(out,name)==raw,"candidate differs from reviewed source: "+name)
    return {"status":"PASS","scope":"source candidate consistency only","deployment":"HOLD","manifest":safe.parse_json(outputs["manifest.json"])}

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action",choices=("build","verify"))
    ap.add_argument("--out",type=Path,required=True)
    a=ap.parse_args()
    try:
        print(json.dumps(build(a.out) if a.action=="build" else verify(a.out),indent=2));return 0
    except (ValueError,KeyError,TypeError,OSError,RuntimeError,SyntaxError) as exc:
        print(json.dumps({"status":"HOLD","error":str(exc)}));return 2
if __name__=="__main__":sys.exit(main())
