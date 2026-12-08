"""Offline source packaging and fixed infrastructure contract tests."""
import copy,io,json,sys,tempfile,unittest,zipfile,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import build_portable_order as b

class PackageTests(unittest.TestCase):
    def setUp(self):
        self.template=b.safe.parse_json(b.safe.read_regular(b.LAB,"template.json"))
    def test_template_and_source_candidate(self):
        self.assertEqual(b.validate_template(self.template)["resources"],9)
        outputs=b.candidate()
        manifest=json.loads(outputs["manifest.json"])
        self.assertEqual(manifest["status"],"HOLD_DEPLOYMENT")
        self.assertFalse(manifest["dependenciesPackaged"])
        self.assertEqual(manifest["gate"]["testExecution"],"NOT_RUN_BY_BUILDER")
        self.assertEqual(manifest["executionAuthority"],"NONE")
        self.assertEqual(set(outputs),b.OUTPUT)
        self.assertEqual(outputs,b.candidate())
        with zipfile.ZipFile(io.BytesIO(outputs["source-only.zip"])) as z:
            self.assertEqual(z.namelist(),list(b.SOURCE))
            for name in z.namelist():
                self.assertEqual(z.read(name),b.safe.read_regular(b.LAB,name))
                self.assertEqual(b.sha(z.read(name)),manifest["sourceFiles"][name])
                self.assertEqual(z.getinfo(name).date_time,(1980,1,1,0,0,0))
    def test_recorded_reference_matches_sources(self):
        ref=b.LAB/"reference"
        self.assertEqual(b.safe.read_regular(ref,"manifest.json"),b.candidate()["manifest.json"])
        report=b.safe.parse_json(b.safe.read_regular(ref,"observed-local.json"))
        for path,digest in report["sourceFiles"].items():
            self.assertEqual(b.sha(b.safe.read_regular(b.LAB,path)),digest)
        self.assertEqual([x["result"]["statusCode"] for x in report["results"][1:5]],[201,409,400,201])
        self.assertEqual(report["results"][-1]["result"],[["order-1",2,850],["order-2",3,1275]])
        self.assertEqual(report["productionParity"],"UNVERIFIED")
    def test_infrastructure_scope_mutations(self):
        def no_auth(r):r["OrderRoute"]["Properties"]["AuthorizationType"]="NONE"
        def wildcard(r):r["OrderRole"]["Properties"]["Policies"][0]["PolicyDocument"]["Statement"][0]["Resource"]="*"
        def all_actions(r):r["OrderRole"]["Properties"]["Policies"][0]["PolicyDocument"]["Statement"][0]["Action"]="dynamodb:*"
        def broad_invocation(r):r["AllowGatewayInvoke"]["Properties"].pop("SourceArn")
        def mutable_artifact(r):r["OrderFunction"]["Properties"]["Code"].pop("S3ObjectVersion")
        def wrong_key(r):r["OrdersTable"]["Properties"]["KeySchema"][0]["AttributeName"]="orderId"
        def wrong_runtime(r):r["OrderFunction"]["Properties"]["Runtime"]="python3.11"
        def no_retain(r):r["OrdersTable"]["DeletionPolicy"]="Delete"
        def override_table(r):r["OrderFunction"]["Properties"]["Environment"]["Variables"]["ORDERS_TABLE"]="other"
        def extra_policy(r):r["OrderRole"]["Properties"]["ManagedPolicyArns"]=["arn:aws:iam::aws:policy/AdministratorAccess"]
        def extra_route(r):r["PublicRoute"]={"Type":"AWS::ApiGatewayV2::Route","Properties":{}}
        for edit in (no_auth,wildcard,all_actions,broad_invocation,mutable_artifact,wrong_key,wrong_runtime,no_retain,override_table,extra_policy,extra_route):
            t=copy.deepcopy(self.template);edit(t["Resources"])
            with self.assertRaises(ValueError,msg=edit.__name__):b.validate_template(t)
    def test_parameter_and_output_mutations(self):
        for mode in ("null_version","unexpected_output","extra_parameter","condition"):
            t=copy.deepcopy(self.template)
            if mode=="null_version":t["Parameters"]["ArtifactVersion"].pop("AllowedPattern")
            elif mode=="unexpected_output":t["Outputs"]["Extra"]={"Value":"unexpected"}
            elif mode=="extra_parameter":t["Parameters"]["Other"]={"Type":"String"}
            else:t["Resources"]["OrderRoute"]["Condition"]="SkipAuth"
            with self.assertRaises(ValueError,msg=mode):b.validate_template(t)
    def test_build_verify_exclusive_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/"candidate"
            m=b.build(out)
            self.assertEqual(b.verify(out)["status"],"PASS")
            self.assertEqual(b.verify(out)["deployment"],"HOLD")
            before=(out/"manifest.json").read_bytes()
            with self.assertRaises(FileExistsError):b.build(out)
            self.assertEqual((out/"manifest.json").read_bytes(),before)
            self.assertEqual(m,json.loads(before))
    def test_mutated_candidate_rejected(self):
        for filename in sorted(b.OUTPUT):
            with tempfile.TemporaryDirectory() as tmp:
                out=Path(tmp)/"candidate";b.build(out)
                f=out/filename;f.write_bytes(f.read_bytes()+b" ")
                with self.assertRaisesRegex(ValueError,"candidate differs"):b.verify(out)
    def test_unexpected_file_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/"candidate";b.build(out)
            (out/"extra.py").write_text("pass")
            with self.assertRaisesRegex(ValueError,"candidate inventory"):b.verify(out)
    def test_cli_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/"candidate"
            for action in ("build","verify"):
                p=subprocess.run([sys.executable,"-B",str(ROOT/"scripts/build_portable_order.py"),action,"--out",str(out)],capture_output=True,text=True,timeout=10)
                self.assertEqual(p.returncode,0,p.stdout+p.stderr)
                self.assertIn("HOLD",p.stdout)
if __name__=="__main__":unittest.main()
