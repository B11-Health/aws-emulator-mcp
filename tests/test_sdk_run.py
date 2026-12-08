import os
import subprocess
import uuid
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from aws_emulator_mcp import cli, sdk_run, server


class SdkRunTests(unittest.TestCase):
    def test_child_gets_local_settings_without_changing_parents_environment(self):
        original = {
            "AWS_PROFILE": "production", "AWS_ENDPOINT_URL_STS": "https://unused.invalid",
            "AWS_SESSION_TOKEN": "old", "AWS_IGNORE_CONFIGURED_ENDPOINT_URLS": "true",
            "AWS_SHARED_CREDENTIALS_FILE": "/unused", "no_proxy": "app.local", "TABLE_NAME": "qa",
        }
        with patch.dict(os.environ, original, clear=True), \
                patch.object(server, "identity", return_value={"Account": "000000000000"}), \
                patch.object(server, "emulator_keys", return_value=("EMULATORtest", "sample", "")):
            # Windows normalizes environment variable names on insertion.
            parent_before = dict(os.environ)
            env = sdk_run.child_environment()
            self.assertEqual(dict(os.environ), parent_before)
        self.assertTrue(set(original).difference({"no_proxy", "TABLE_NAME", "AWS_SHARED_CREDENTIALS_FILE"}).isdisjoint(env))
        self.assertEqual(env["AWS_ENDPOINT_URL"], server.ENDPOINT)
        self.assertEqual(env["AWS_ACCESS_KEY_ID"], "EMULATORtest")
        self.assertEqual(env["AWS_SHARED_CREDENTIALS_FILE"], os.devnull)
        self.assertEqual(env["AWS_CONFIG_FILE"], os.devnull)
        self.assertEqual(env["TABLE_NAME"], "qa")
        self.assertEqual(env["NODE_EXTRA_CA_CERTS"], env["AWS_CA_BUNDLE"])
        self.assertIn("127.0.0.1", env["NO_PROXY"])
        self.assertIn("app.local", env["no_proxy"])

    def test_wrong_or_unreachable_account_does_not_launch(self):
        for outcome in ({"Account": "111111111111"}, server.LocalError("unavailable")):
            with self.subTest(outcome=outcome), patch.object(sys, "platform", "linux"), \
                    patch.dict(os.environ, {"AWS_EMULATOR_MCP_ISOLATED_LAB": "0"}), \
                    patch.object(server, "identity", side_effect=[outcome]), \
                    patch.object(os, "execvpe") as launch:
                self.assertEqual(cli.main(["sdk-run", "--", "my-test"]), 1)
                launch.assert_not_called()

    def test_program_arguments_are_forwarded_literally(self):
        with patch.object(sdk_run, "run", return_value=23) as run:
            self.assertEqual(cli.main(["sdk-run", "--", "my-app", "--json", "a b", "*.py"]), 23)
        run.assert_called_once_with(["my-app", "--json", "a b", "*.py"])

    def test_missing_program_has_standard_exit_code(self):
        with patch.object(sys, "platform", "linux"), patch.dict(os.environ, {"AWS_EMULATOR_MCP_ISOLATED_LAB": "0"}), \
                patch.object(sdk_run, "child_environment", return_value={}), \
                patch.object(os, "execvpe", side_effect=FileNotFoundError()):
            self.assertEqual(cli.main(["sdk-run", "--", "missing-program"]), 127)


@unittest.skipUnless(os.environ.get("RUN_NATIVE_SDK_ROUNDTRIP") == "1", "requires the native emulator and boto3")
class NativeRoundTripTests(unittest.TestCase):
    def test_mcp_reads_object_written_by_application_sdk(self):
        bucket = "sdk-run-test-" + uuid.uuid4().hex
        server.s3_create_bucket(bucket)
        self.addCleanup(server.s3_delete_bucket, bucket)
        self.addCleanup(server.s3_delete_object, bucket, "receipt")
        # This application uses the SDK's default environment resolution.
        app = ("import boto3, sys; boto3.client('s3').put_object("
               "Bucket=sys.argv[1], Key='receipt', Body=b'processed')")
        cli_path = Path(__file__).resolve().parents[1] / "src/aws_emulator_mcp/cli.py"
        subprocess.run([sys.executable, str(cli_path), "sdk-run", "--", sys.executable, "-c", app, bucket],
                       check=True, timeout=30)
        self.assertEqual(server.s3_get_object(bucket, "receipt")["text"], "processed")
