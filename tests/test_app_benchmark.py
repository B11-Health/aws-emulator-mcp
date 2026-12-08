"""Offline tests of benchmark verdict and cleanup guard."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

path=Path(__file__).resolve().parents[1]/"scripts"/"app_benchmark.py"
spec=importlib.util.spec_from_file_location("app_benchmark",path)
bench=importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)

class BenchmarkTests(unittest.TestCase):
    def rows(self,case,mutation=False):
        return [dict(id=k,expected=1,observed=2 if mutation and k in v["negative"] else 1)
                for v in [bench.REGISTRY[case]] for k in v["assertions"]]
    def test_all_cases_both_controls(self):
        for case in bench.REGISTRY:
            for bad in (False,True):
                with self.subTest(case=case,bad=bad):
                    self.assertTrue(bench.evaluate(case,self.rows(case,bad),bad)[0])
    def test_missing_or_duplicate_assertion_fails(self):
        for case in bench.REGISTRY:
            for bad in (False,True):
                rows=self.rows(case,bad)
                self.assertFalse(bench.evaluate(case,rows[:-1],bad)[0])
                self.assertFalse(bench.evaluate(case,rows+[rows[-1]],bad)[0])
    def test_mutation_not_detected_fails(self):
        for case in bench.REGISTRY:
            self.assertFalse(bench.evaluate(case,self.rows(case),True)[0])
    def test_worker_pass_flag_cannot_override_values(self):
        rows=self.rows("logistics",True)
        for row in rows:row["passed"]=True
        self.assertFalse(bench.evaluate("logistics",rows,False)[0])
    def test_absence_is_fail_closed(self):
        with patch.object(bench.aws,"dynamodb_describe_table",side_effect=bench.aws.LocalError("Emulator HTTP 500")):
            with self.assertRaises(bench.aws.LocalError):bench.absent("mcp-bench-test","table")
        with patch.object(bench.aws,"dynamodb_describe_table",side_effect=bench.aws.LocalError("ResourceNotFoundException")):
            self.assertTrue(bench.absent("mcp-bench-test","table"))
        with patch.object(bench.aws,"dynamodb_describe_table",return_value={}):
            self.assertFalse(bench.absent("mcp-bench-test","table"))
    def test_namespace_collision_never_runs_or_cleans(self):
        with patch.object(bench,"absent",return_value=False),patch.object(bench,"cleanup") as clean:
            result=bench.control(None,"logistics","test",False)
            self.assertEqual(result["status"],"FAIL")
            clean.assert_not_called()
    def test_cleanup_failure_invalidates_pass(self):
        def driver(sdk,name,bad,rows):rows.extend(self.rows("logistics",bad))
        with patch.object(bench,"absent",return_value=True),patch.dict(bench.DRIVERS,{"logistics":driver}),patch.object(bench,"cleanup",return_value={"tableAbsent":False}):
            self.assertEqual(bench.control(None,"logistics","test",False)["status"],"FAIL")

if __name__=="__main__":unittest.main()
