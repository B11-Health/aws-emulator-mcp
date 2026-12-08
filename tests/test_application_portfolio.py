"""Offline business portfolio tests; no emulator calls."""
import copy,sys,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import ecosystem_registry as registry
import application_portfolio as p

class PortfolioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reg=registry.build()
        cls.records=p.build(cls.reg)
    def assess(self,req,allow=True,target="local",app=None):
        return p.assess(self.records,req,allow,target,app)
    def test_five_real_profiles_and_distinct_evidence(self):
        self.assertEqual(set(self.records),set(p.PROFILES))
        self.assertEqual(len({r["run"] for r in self.records.values()}),5)
        self.assertEqual(sum(r["positiveAssertions"] for r in self.records.values()),71)
        self.assertEqual(sum(r["cleanupChecks"] for r in self.records.values()),22)
        self.assertEqual(sum(r["detectedDefectViolations"] or 0 for r in self.records.values()),10)
        self.assertIsNone(self.records["order-intake"]["detectedDefectViolations"])
        for r in self.records.values():
            self.assertEqual(r["historicalConsistency"],"PASS")
            self.assertEqual(r["executionAuthority"],"NONE")
            self.assertEqual(set(r["claimEvidence"]),set(r["claims"]))
            for claim,keys in r["claims"].items():
                self.assertEqual(set(r["claimEvidence"][claim]),set(keys))
    def test_all_full_profiles_require_host_permission(self):
        for app,row in self.records.items():
            req=",".join(row["claims"])
            self.assertEqual(self.assess(req,False)["verdict"],"REQUIRES_HOST_APPROVAL")
            self.assertIsNone(self.assess(req,False)["selectedApplication"])
            self.assertEqual(self.assess(req)["selectedApplication"],app)
            self.assertIsNone(self.assess(req,True,"production")["selectedApplication"])
            self.assertEqual(self.assess(req,True,"production")["verdict"],"PRODUCTION_PARITY_UNVERIFIED")
    def test_no_composition_and_no_false_inference(self):
        for req in ("tenant_scoped_index,iam_authorization","forced_retry_idempotency,natural_redelivery",
                    "order_input_validation,deployed_http_route","local_sql_rollback,native_relational_transaction",
                    "shipment_state_progression,conditional_order_persistence","stream_sales_aggregation,native_athena_query",
                    "automatic_repair","distributed_atomicity"):
            self.assertEqual(self.assess(req)["verdict"],"NO_SINGLE_APPLICATION")
            self.assertIsNone(self.assess(req)["selectedApplication"])
    def test_all_single_and_pair_requirements(self):
        import itertools
        wanted=list(p.REQUIREMENTS)
        count=0
        for length in (1,2):
            for reqs in itertools.combinations(wanted,length):
                match=[app for app,row in self.records.items() if set(reqs)<=set(row["claims"])]
                self.assertLessEqual(len(match),1)
                for allow in (False,True):
                    for target in ("local","production"):
                        result=self.assess(",".join(reqs),allow,target)
                        self.assertEqual(result["selectedApplication"],match[0] if match and allow and target=="local" else None)
                        self.assertEqual(result["executionAuthority"],"NONE")
                        count+=1
        self.assertEqual(count,1200)
    def test_explicit_application_filter(self):
        self.assertEqual(self.assess("tenant_scoped_index",app="tenant-documents")["selectedApplication"],"tenant-documents")
        self.assertEqual(self.assess("tenant_scoped_index",app="order-intake")["verdict"],"NO_SINGLE_APPLICATION")
    def test_invalid_requests(self):
        for req in ("","unknown","tenant_scoped_index,tenant_scoped_index","x"*513,None,True):
            with self.assertRaises(ValueError):self.assess(req)
        for args in ({"allow":"true"},{"target":"staging"},{"app":"../../private.pem"}):
            with self.assertRaises(ValueError):self.assess("tenant_scoped_index",**args)
    def test_tampered_full_workload_binding(self):
        reg=copy.deepcopy(self.reg)
        w=next(x for x in reg["workloads"] if x["id"]=="host_order_adapter")
        w["limits"]="fabricated"
        with self.assertRaisesRegex(ValueError,"workload binding"):p.build(reg)
    def test_pinned_report_bytes_required(self):
        original=p.safe.read_regular
        path=p.CROSS["order-intake"][1]
        def read(root,name,*args,**kw):
            raw=original(root,name,*args,**kw)
            return raw+b" " if name==path else raw
        with patch.object(p.safe,"read_regular",side_effect=read):
            with self.assertRaisesRegex(ValueError,"report digest"):p.build(self.reg)
    def test_result_copies(self):
        row=p.evidence(self.records,"worker-recovery")
        row["claims"].clear();row["claimEvidence"].clear()
        self.assertTrue(self.records["worker-recovery"]["claims"])
        self.assertTrue(self.records["worker-recovery"]["claimEvidence"])
        with self.assertRaises(ValueError):p.evidence(self.records,"../private.pem")
if __name__=="__main__":unittest.main()
