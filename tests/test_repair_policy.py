"""Offline diagnostic policy tests; archived live reports and synthetic mutations."""
import copy,importlib.util,json,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
LAB=ROOT/"examples/healing-lab"
spec=importlib.util.spec_from_file_location("repair_policy",LAB/"repair_policy.py")
p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p)
REPORTS=ROOT/"examples/observation-lab/evidence"
def recalc(ob):
    for row in ob["checks"]:row["pass"]=p.same(row["observed"],row["expected"])
    ob["failedChecks"]=[x["name"] for x in ob["checks"] if not x["pass"]]
    ob["result"]="mismatch" if ob["failedChecks"] else "pass"
    return ob
def check(ob,name):return next(x for x in ob["checks"] if x["name"]==name)
class DiagnosticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docs=[json.loads(x.read_bytes()) for x in sorted(REPORTS.glob("*.json"))]
        assert len(cls.docs)==2
        cls.d=cls.docs[0]
        cls.base=cls.d["observations"][0]["observation"]
        cls.seq=cls.base["sequenceReceipts"]
    def classify(self,ob,d=None):
        d=d or self.d
        return p.classify(ob,d["run"],d["challenge"],d["observerSha256"],d["isolation"]["details"],d["observations"][0]["observation"]["sequenceReceipts"])
    def verdict(self,ob,expected):
        a=self.classify(ob)
        self.assertEqual(a["decision"],expected)
        self.assertEqual(a["action"],"REBUILD_SUMMARY" if expected=="REPAIR" else None)
    def test_archived_actual_states(self):
        for d in self.docs:
            for i,want in enumerate(("HEALTHY","REPAIR","HEALTHY")):
                self.assertEqual(self.classify(d["observations"][i]["observation"],d)["decision"],want)
    def test_missing_summary_hypothesis(self):
        d=copy.deepcopy(self.base)
        check(d,"complete object inventory")["observed"]=[["input/sales.csv"],False,False]
        check(d,"exact published result")["observed"]="MISSING"
        d["calls"][-3].update(http=404,code="NoSuchKey")
        self.verdict(recalc(d),"REPAIR")
    def test_extra_object_never_repair(self):
        d=copy.deepcopy(self.base)
        check(d,"complete object inventory")["observed"]=[["input/sales.csv","results/summary.json","unknown"],False,False]
        self.verdict(recalc(d),"HOLD")
        check(d,"exact published result")["observed"]="0"*64
        self.verdict(recalc(d),"HOLD")
    def test_missing_summary_wrong_error(self):
        d=copy.deepcopy(self.base)
        check(d,"complete object inventory")["observed"]=[["input/sales.csv"],False,False]
        check(d,"exact published result")["observed"]="MISSING"
        for code,http in (("AccessDenied",403),("NoSuchBucket",404),("NoSuchKey",400)):
            d["calls"][-3].update(http=http,code=code)
            self.verdict(recalc(d),"HOLD")
    def test_incomplete_inventory(self):
        for val in ([["input/sales.csv"],True,False],[["input/sales.csv"],False,True]):
            d=copy.deepcopy(self.base)
            check(d,"complete object inventory")["observed"]=val
            check(d,"exact published result")["observed"]="MISSING"
            d["calls"][-3].update(http=404,code="NoSuchKey")
            self.verdict(recalc(d),"HOLD")
    def test_malformed_and_wrong_identity(self):
        for val in (None,[],42,{},{"result":"pass"}):self.verdict(val,"HOLD")
        for k,value in (("pid",True),("challenge","0"*32),("sourceSha256","0"*64),("netNamespace","net:[0]"),("scope","untrusted"),("sequenceReceipts",[]),("result","pass"),("schemaVersion",True)):
            d=copy.deepcopy(self.d["observations"][1]["observation"]);d[k]=value
            self.verdict(d,"HOLD")
    def test_evidence_tampering(self):
        for mode in ("drop","extra","wrong_expected","wrong_pass","write_trace","short_trace","extra_field"):
            d=copy.deepcopy(self.base)
            if mode=="drop":d["checks"].pop()
            elif mode=="extra":d["checks"].append(d["checks"][0])
            elif mode=="wrong_expected":d["checks"][0]["expected"]="1"
            elif mode=="wrong_pass":d["checks"][0]["pass"]=False
            elif mode=="write_trace":d["calls"][-1]["operation"]="PutObject"
            elif mode=="short_trace":d["calls"].pop()
            else:d["action"]="arbitrary"
            self.verdict(d,"HOLD")
    def test_each_other_invariant_blocks_summary_repair(self):
        for row in self.base["checks"]:
            if row["name"]=="exact published result":continue
            d=copy.deepcopy(self.d["observations"][1]["observation"])
            check(d,row["name"])["observed"]=None
            self.verdict(recalc(d),"HOLD")
    def test_all_observation_failure_combinations(self):
        # Exhaustive over 15 binary check perturbations, not arbitrary faults.
        from collections import Counter
        base=self.base
        original=base["checks"]
        variants=[]
        for row in original:
            bad=dict(row)
            if row["name"]=="exact published result":bad["observed"]="0"*64
            elif row["name"]=="complete object inventory":
                bad["observed"]=[["input/sales.csv","results/summary.json","unexpected"],False,False]
            else:bad["observed"]=None
            bad["pass"]=False
            variants.append(bad)
        summary=next(i for i,row in enumerate(original) if row["name"]=="exact published result")
        counts=Counter()
        for mask in range(1<<len(original)):
            rows=[variants[i] if mask&(1<<i) else row for i,row in enumerate(original)]
            failed=[row["name"] for row in rows if not row["pass"]]
            ob=dict(base,checks=rows,failedChecks=failed,result="mismatch" if failed else "pass")
            expected="HEALTHY" if mask==0 else "REPAIR" if mask==(1<<summary) else "HOLD"
            actual=self.classify(ob)
            self.assertEqual(actual["decision"],expected,mask)
            self.assertEqual(actual["action"],"REBUILD_SUMMARY" if expected=="REPAIR" else None,mask)
            counts[actual["decision"]]+=1
        self.assertEqual(counts,{"HEALTHY":1,"REPAIR":1,"HOLD":32766})
        print("binary fault matrix:",dict(counts))
    def test_missing_summary_failure_combinations(self):
        from collections import Counter
        missing=copy.deepcopy(self.base)
        check(missing,"complete object inventory")["observed"]=[["input/sales.csv"],False,False]
        check(missing,"exact published result")["observed"]="MISSING"
        missing["calls"][-3].update(http=404,code="NoSuchKey")
        recalc(missing)
        other=[i for i,r in enumerate(missing["checks"]) if r["pass"]]
        self.assertEqual(len(other),13)
        counts=Counter()
        for mask in range(1<<len(other)):
            rows=list(missing["checks"])
            for j,i in enumerate(other):
                if mask&(1<<j):rows[i]=dict(rows[i],observed=None,**{"pass":False})
            ob=dict(missing,checks=rows,failedChecks=[x["name"] for x in rows if not x["pass"]])
            actual=self.classify(ob)
            self.assertEqual(actual["decision"],"REPAIR" if not mask else "HOLD",mask)
            counts[actual["decision"]]+=1
        self.assertEqual(counts,{"REPAIR":1,"HOLD":8191})
        print("missing-summary fault matrix:",dict(counts))

if __name__=="__main__":unittest.main()
