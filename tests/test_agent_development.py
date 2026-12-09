"""Agent workflow plan review and portable ride code tests (no cloud)."""
import json,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
sys.path.insert(0,str(ROOT/"examples/ride-dispatch"))
import agent_development as dev
import ecosystem_registry as registry
from rides import RideStore
from unittest.mock import Mock

class WorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.reg=registry.build()
    def plan(self):return json.loads((ROOT/"examples/ride-dispatch/plan.json").read_bytes())
    def test_guide(self):
        self.assertEqual(len(dev.guide()["phases"]),7)
        self.assertEqual(dev.guide()["deployment"],"HOLD")
    def test_requirements_never_inferred_pass(self):
        r=dev.check_plan(self.reg,self.plan())
        self.assertEqual({x["testStatus"] for x in r["requirements"]},{"NOT_RUN"})
        self.assertEqual(r["requirementsWithoutOperationBinding"],["authorization"])
        self.assertEqual(r["executionAuthority"],"NONE")
        self.assertEqual(r["deployment"],"HOLD")
    def test_unknown_operation(self):
        d=self.plan();d["operations"][0]["operation"]="MadeUpOperation"
        self.assertEqual(dev.check_plan(self.reg,d)["operationReview"][0]["historicalStatus"],"NOT_IN_REVIEWED_MODEL")
    def test_reject_injected_claims_and_invalid_binding(self):
        for kind in ("status","duplicate","unknown","extra"):
            d=self.plan()
            if kind=="status":d["requirements"][0]["testStatus"]="PASS"
            elif kind=="duplicate":d["requirements"].append(d["requirements"][0])
            elif kind=="unknown":d["operations"][0]["requirements"]=["invented"]
            else:d["command"]="not accepted"
            with self.assertRaises(ValueError):dev.check_plan(self.reg,d)
class RideTests(unittest.TestCase):
    def test_invalid_inputs_no_calls(self):
        c=Mock();s=RideStore(c,"example-table")
        for args in (("r","a","A","A"),("", "a","A","B")):
            with self.assertRaises(ValueError):s.create(*args)
        for args in (("r","START","a",True,"c"),("r","ACCEPT","UNASSIGNED",0,"c"),("r","no","a",0,"c")):
            with self.assertRaises(ValueError):s.transition(*args)
        self.assertEqual(c.mock_calls,[])
    def test_transition_uses_conditional_update(self):
        c=Mock();s=RideStore(c,"example-table")
        self.assertEqual(s.transition("r","START","driver",1,"start"),{"status":"APPLIED","version":2})
        kw=c.update_item.call_args.kwargs
        self.assertEqual(kw["ConditionExpression"],"#s = :before AND #v = :v AND #d = :actor")
        self.assertEqual(kw["ExpressionAttributeValues"][":actor"],{"S":"driver"})
        self.assertEqual(kw["ExpressionAttributeValues"][":before"],{"S":"ACCEPTED"})
    def test_transport_failure_not_converted_to_conflict(self):
        c=Mock();c.update_item.side_effect=TimeoutError("unknown commit")
        with self.assertRaises(TimeoutError):RideStore(c,"example-table").transition("r","START","d",1,"c")
        c.get_item.assert_not_called()
