"""Unit/stdio regressions; live outbox experiment is archived separately."""
import json,sys,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"));sys.path.insert(0,str(ROOT/"examples/event-outbox"))
import outbox_pattern as pattern
from outbox import Outbox,canonical,sha,typed,parse
BODY=canonical({"event":"e","order":"o","quantity":3,"type":"order.created"})
ROW={"id":"outbox#e","body":BODY,"digest":sha(BODY),"state":"PENDING"}
class Tests(unittest.TestCase):
    def setup_store(self):
        db,q=Mock(),Mock()
        return db,q,Outbox(db,q,"table","queue")
    def test_atomic_producer(self):
        db,q,s=self.setup_store()
        self.assertEqual(s.create("o","e",3),"CREATED")
        puts=db.transact_write_items.call_args.kwargs["TransactItems"]
        self.assertEqual([x["Put"]["Item"] for x in puts],[typed({"id":"order#o","event":"e","quantity":3}),typed(ROW)])
        self.assertTrue(all(x["Put"]["ConditionExpression"]=="attribute_not_exists(id)" for x in puts))
        q.send_message.assert_not_called()
    def test_send_before_mark(self):
        db,q,s=self.setup_store();db.get_item.return_value={"Item":typed(ROW)}
        def stop():raise RuntimeError("interrupted")
        with self.assertRaises(RuntimeError):s.publish("e",stop)
        q.send_message.assert_called_once_with(QueueUrl="queue",MessageBody=BODY)
        db.update_item.assert_not_called()
    def test_commit_before_ack(self):
        db,q,s=self.setup_store();db.get_item.return_value={"Item":typed(ROW)}
        def stop():raise RuntimeError("interrupted")
        with self.assertRaises(RuntimeError):s.consume({"Body":BODY,"ReceiptHandle":"r"},stop)
        puts=db.transact_write_items.call_args.kwargs["TransactItems"]
        self.assertEqual([x["Put"]["Item"]["id"] for x in puts],[{"S":"effect#e"},{"S":"receipt#e"}])
        q.delete_message.assert_not_called()
    def test_mismatched_payload_never_acked(self):
        db,q,s=self.setup_store();db.get_item.return_value={"Item":typed(ROW)}
        bad=canonical({"event":"e","order":"o","quantity":8,"type":"order.created"})
        self.assertEqual(s.consume({"Body":bad,"ReceiptHandle":"r"}),"HOLD")
        db.transact_write_items.assert_not_called();q.delete_message.assert_not_called()
    def test_invalid_payloads(self):
        db,q,s=self.setup_store()
        for b in ('{"event":"e","event":"x"}',BODY.replace('"quantity":3','"quantity":true'),BODY+" ",BODY.replace('"quantity":3','"quantity":NaN')):
            with self.assertRaises(ValueError):s.consume({"Body":b,"ReceiptHandle":"r"})
        self.assertEqual(db.mock_calls,[]);self.assertEqual(q.mock_calls,[])
    def test_unknown_commit_is_not_acknowledged(self):
        db,q,s=self.setup_store();db.get_item.return_value={"Item":typed(ROW)};db.transact_write_items.side_effect=TimeoutError("unknown")
        with self.assertRaises(TimeoutError):s.consume({"Body":BODY,"ReceiptHandle":"r"})
        q.delete_message.assert_not_called()
    def test_exact_pins(self):
        p=pattern.load()
        self.assertEqual(len(p["evidence"]["assertions"]),31)
        self.assertEqual(p["evidence"]["serialCallRecords"],79)
        self.assertEqual(p["deployment"],"HOLD")
        with tempfile.TemporaryDirectory() as t:
            root=Path(t)
            for name in pattern.PINS:
                f=root/name;f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes((ROOT/name).read_bytes())
            f=root/pattern.REPORT;f.write_bytes(f.read_bytes()+b" ")
            with self.assertRaises(ValueError):pattern.load(root)
    def test_mcp_review(self):
        def call(i,name,args):return {"jsonrpc":"2.0","id":i,"method":"tools/call","params":{"name":name,"arguments":args}}
        plan={"application":"Fulfillment","requirements":[{"id":"one","invariant":"One durable effect","acceptanceTest":"Retry after interrupted commit."}],"operations":[{"service":"sqs","operation":"SendMessage","requirements":["one"]},{"service":"dynamodb","operation":"TransactWriteItems","requirements":["one"]}]}
        rows=[call(1,"development_pattern",{"pattern_id":"transactional-event-outbox"}),call(2,"development_review",{"plan_json":json.dumps(plan)})]
        r=subprocess.run([sys.executable,"-B",str(ROOT/"scripts/ecosystem_mcp.py")],input="\n".join(map(json.dumps,rows))+"\n",capture_output=True,text=True,encoding="utf-8",timeout=20)
        self.assertEqual(r.returncode,0,r.stderr)
        a,b=[json.loads(x)["result"] for x in r.stdout.splitlines()]
        self.assertFalse(a["isError"]);self.assertFalse(b["isError"])
        review=json.loads(b["content"][0]["text"])
        self.assertEqual(review["requirements"][0]["testStatus"],"NOT_RUN")
        self.assertEqual(review["operationReview"][0]["additionalScopedEvidence"]["pattern"],"transactional-event-outbox")
        self.assertEqual({x["pattern"] for x in review["operationReview"][1]["relatedScopedEvidence"]},{"atomic-resource-allocation","transactional-event-outbox"})
if __name__=="__main__":unittest.main()
