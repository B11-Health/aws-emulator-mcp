"""Offline regression checks for the crash recovery gate."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

path=Path(__file__).resolve().parents[1]/"scripts/app_recovery.py"
spec=importlib.util.spec_from_file_location("app_recovery",path)
recovery=importlib.util.module_from_spec(spec)
spec.loader.exec_module(recovery)

class RecoveryTests(unittest.TestCase):
    def test_expected_and_mutated_effects(self):
        good=dict(recovery.EXPECTED)
        bad=dict(good, **{"effect-after-retry":2})
        self.assertEqual(recovery.evaluate(good,False),(True,[]))
        self.assertEqual(recovery.evaluate(bad,True),(True,["effect-after-retry"]))
        self.assertFalse(recovery.evaluate(bad,False)[0])
        self.assertFalse(recovery.evaluate(good,True)[0])
    def test_missing_null_observation_cannot_pass(self):
        rows=dict(recovery.EXPECTED)
        rows.pop("initial-effect")
        self.assertFalse(recovery.evaluate(rows,False)[0])
    def test_unexpected_observation_cannot_pass(self):
        rows=dict(recovery.EXPECTED, extra=True)
        self.assertFalse(recovery.evaluate(rows,False)[0])
    def test_unexpected_failure_is_not_a_valid_negative_control(self):
        rows=dict(recovery.EXPECTED, **{"effect-after-retry":2,"same-message":False})
        self.assertFalse(recovery.evaluate(rows,True)[0])
    def test_boolean_does_not_satisfy_integer_contract(self):
        rows=dict(recovery.EXPECTED, **{"effect-after-retry":True})
        self.assertFalse(recovery.evaluate(rows,False)[0])
    def test_existing_namespace_is_not_touched(self):
        with patch.object(recovery,"absent",return_value=False), patch.object(recovery,"cleanup") as clean:
            self.assertEqual(recovery.run_control("test",False)["status"],"FAIL")
            clean.assert_not_called()
    def test_failure_after_create_still_checks_cleanup(self):
        with patch.object(recovery,"absent",return_value=True), patch.object(recovery.aws,"dynamodb_create_table",side_effect=RuntimeError("create uncertain")), patch.object(recovery,"cleanup",return_value={"tableAbsent":True,"queueAbsent":True}) as clean:
            result=recovery.run_control("test",False)
            self.assertEqual(result["status"],"FAIL")
            self.assertTrue(result["cleanup"]["tableAbsent"])
            clean.assert_called_once()

if __name__=="__main__":
    unittest.main()
