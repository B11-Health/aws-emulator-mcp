import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
DRIVER = ROOT / "scripts" / "app_replay.py"


@unittest.skipUnless(os.name == "posix", "POSIX subprocess groups")
class ReplayTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cwd = Path(directory.name)
        self.worker = self.command("p=Path(os.environ['MCP_REPLAY_ID']); p.touch()")
        self.verify = self.command("sys.exit(0 if Path(os.environ['MCP_REPLAY_ID']).exists() else 3)")

    def command(self, code):
        return [sys.executable, "-c", "import os,sys,time; from pathlib import Path; " + code]

    def run_case(self, **options):
        path = self.cwd / "case.json"
        path.write_text(json.dumps({"version": 1, "worker": self.worker, "verify": self.verify, **options}))
        run = subprocess.run([sys.executable, str(DRIVER), str(path)], capture_output=True, text=True, timeout=12)
        report = json.loads(run.stdout)
        self.assertEqual(run.returncode, 0 if report["passed"] else 1)
        return report

    def test_workers_can_overlap_and_the_late_retry_sees_the_same_key(self):
        script = self.cwd / "worker.py"
        script.write_text(
            "import os, time\nfrom pathlib import Path\n"
            "p = Path(os.environ['MCP_REPLAY_ID'])\np.mkdir(exist_ok=True)\n"
            "(p / str(os.getpid())).touch()\n"
            "while len(list(p.iterdir())) < 2: time.sleep(.01)\n")
        report = self.run_case(worker=[sys.executable, str(script)], timeoutSeconds=5)
        self.assertTrue(report["passed"])
        self.assertEqual(len(list((self.cwd / report["runId"]).iterdir())), 3)

    def test_stale_pass_and_verifier_crash_are_rejected_before_worker(self):
        for code in [0, 1]:
            with self.subTest(code=code):
                result = self.run_case(verify=self.command(f"sys.exit({code})"))
                self.assertFalse(result["passed"])
                self.assertEqual([s["step"] for s in result["steps"]], ["beforeWorkers"])

    def test_timeout_runs_cleanup(self):
        result = self.run_case(prepare=self.command("pass"), worker=self.command("time.sleep(5)"),
                               cleanup=self.command("Path('cleaned').touch()"), timeoutSeconds=1)
        self.assertFalse(result["passed"])
        self.assertEqual(result["steps"][-2]["error"], "timeout")
        self.assertTrue((self.cwd / "cleaned").exists())

    def test_cleanup_failure_invalidates_passing_run(self):
        result = self.run_case(prepare=self.command("pass"), cleanup=self.command("sys.exit(7)"))
        self.assertFalse(result["passed"])
        self.assertEqual(result["steps"][-1]["exitCodes"], [7])
        self.assertTrue(result["steps"][-2]["passed"])
