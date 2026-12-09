"""Pattern, receipt and protocol regressions; no cloud execution."""
import hashlib,json,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
sys.path.insert(0,str(ROOT/"examples/atomic-allocation"))
import development_patterns as patterns
from allocation import Allocation,typed,rejected

class ClientErrorFixture(Exception):
    def __init__(self,reasons):
        self.response={"Error":{"Code":"TransactionCanceledException"},"ResponseMetadata":{"HTTPStatusCode":400},
                       "CancellationReasons":[{"Code":x} for x in reasons]}

class AllocationTests(unittest.TestCase):
    def test_three_records_in_one_transaction(self):
        c=Mock();c.get_item.return_value={}
        a=Allocation(c,"test-table")
        self.assertEqual(a.change("assign","r","d",0,"cmd"),{"status":"APPLIED","version":1})
        items=c.transact_write_items.call_args.kwargs["TransactItems"]
        self.assertEqual([list(x) for x in items],[["Update"],["Put"],["Put"]])
        self.assertEqual(items[0]["Update"]["ConditionExpression"],"#s=:before AND #v=:v AND #d=:owner")
        self.assertEqual(items[1]["Put"]["Item"],typed({"id":"driver#d","ride":"r"}))
        self.assertEqual(items[1]["Put"]["ConditionExpression"],"attribute_not_exists(id)")
        self.assertEqual(items[2]["Put"]["ConditionExpression"],"attribute_not_exists(id)")
        receipt=items[2]["Put"]["Item"]
        digest=hashlib.sha256(b'{"action":"assign","command":"cmd","driver":"d","ride":"r","version":0}').hexdigest()
        self.assertEqual(receipt,typed({"id":"command#cmd","digest":digest,"action":"assign","ride":"r","driver":"d","version":1}))
        c.get_item.return_value={"Item":receipt}
        c.transact_write_items.reset_mock()
        self.assertEqual(a.change("assign","r","d",0,"cmd")["status"],"REPLAY")
        self.assertEqual(a.change("assign","other","d",0,"cmd")["status"],"CONFLICT")
        c.transact_write_items.assert_not_called()
    def test_release_bound_to_exact_ride(self):
        c=Mock();c.get_item.return_value={}
        Allocation(c,"test-table").change("finish","r","d",1,"finish")
        items=c.transact_write_items.call_args.kwargs["TransactItems"]
        lock=items[1]["Delete"]
        self.assertEqual(lock["Key"],typed({"id":"driver#d"}))
        self.assertEqual(lock["ConditionExpression"],"#r=:ride")
        self.assertEqual(lock["ExpressionAttributeValues"],{":ride":{"S":"r"}})
    def test_unknown_commit_propagates(self):
        c=Mock();c.get_item.return_value={};c.transact_write_items.side_effect=TimeoutError("unknown")
        with self.assertRaises(TimeoutError):Allocation(c,"test-table").change("assign","r","d",0,"cmd")
        self.assertEqual(c.transact_write_items.call_count,1)
    def test_cancellation_reasons_fail_closed(self):
        for reasons in ([],["None"]*3,["TransactionConflict","None","None"],["ConditionalCheckFailed","ValidationError","None"]):
            c=Mock();c.get_item.return_value={};e=ClientErrorFixture(reasons);c.transact_write_items.side_effect=e
            self.assertFalse(rejected(e))
            with self.assertRaises(ClientErrorFixture):Allocation(c,"test-table").change("assign","r","d",0,"cmd")
        c=Mock();c.get_item.return_value={};c.transact_write_items.side_effect=ClientErrorFixture(["None","ConditionalCheckFailed","None"])
        self.assertEqual(Allocation(c,"test-table").change("assign","r","d",0,"cmd")["status"],"CONFLICT")
    def test_invalid_ids_versions_no_calls(self):
        c=Mock();a=Allocation(c,"test-table")
        for args in (("assign","r","NONE",0,"c"),("assign","r","d",True,"c"),("assign","r#other","d",0,"c"),("other","r","d",0,"c")):
            with self.assertRaises(ValueError):a.change(*args)
        self.assertEqual(c.mock_calls,[])

class PatternTests(unittest.TestCase):
    def test_pinned_evidence(self):
        p=patterns.get("atomic-resource-allocation")
        self.assertEqual(len(p["evidence"]["assertions"]),29)
        self.assertEqual([r["losingConditionIndex"] for r in p["evidence"]["races"]],[1,0,2])
        self.assertEqual(p["evidence"]["concurrentCallRecords"],15)
        self.assertEqual(p["deployment"],"HOLD")
        self.assertEqual(p["executionAuthenticity"],"UNVERIFIED")
    def test_tampered_archive_rejected(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t)
            for name in patterns.PINS:
                f=root/name;f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes((ROOT/name).read_bytes())
            f=root/patterns.REPORT;f.write_bytes(f.read_bytes()+b" ")
            with self.assertRaises(ValueError):patterns.load(root)
    def test_protocol_pattern_and_plan(self):
        def call(i,name,args):return {"jsonrpc":"2.0","id":i,"method":"tools/call","params":{"name":name,"arguments":args}}
        plan={"application":"Booking","requirements":[{"id":"one","invariant":"One owner per room","acceptanceTest":"Race two requests and read state."}],"operations":[{"service":"dynamodb","operation":"TransactWriteItems","requirements":["one"]}]}
        rows=[call(1,"development_pattern",{"pattern_id":"atomic-resource-allocation"}),call(2,"development_pattern",{"pattern_id":"unknown"}),call(3,"development_review",{"plan_json":json.dumps(plan)})]
        r=subprocess.run([sys.executable,"-B",str(ROOT/"scripts/ecosystem_mcp.py")],input="\n".join(map(json.dumps,rows))+"\n",capture_output=True,text=True,encoding="utf-8",timeout=20)
        self.assertEqual(r.returncode,0,r.stderr);out=list(map(json.loads,r.stdout.splitlines()))
        self.assertFalse(out[0]["result"]["isError"]);self.assertTrue(out[1]["result"]["isError"])
        review=json.loads(out[2]["result"]["content"][0]["text"])
        self.assertEqual(review["requirements"][0]["testStatus"],"NOT_RUN")
        self.assertEqual(review["operationReview"][0]["additionalScopedEvidence"]["pattern"],"atomic-resource-allocation")
        self.assertEqual(review["deployment"],"HOLD")
if __name__=="__main__":unittest.main()
