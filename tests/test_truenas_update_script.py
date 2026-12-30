import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "update-truenas-app.sh"


class TrueNASUpdateScriptTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.fakebin = self.root / "bin"
        self.fakebin.mkdir()
        self.midclt_log = self.root / "midclt.log"
        self.curl_log = self.root / "curl.log"
        self.backup_marker = self.root / "backup.marker"
        self.backup_script = self.root / "daily-backup.py"
        self.backup_script.write_text(
            "import os\n"
            "from pathlib import Path\n"
            "status = int(os.environ.get('FAKE_BACKUP_STATUS', '0'))\n"
            "if status == 0:\n"
            "    Path(os.environ['BACKUP_MARKER']).write_text('back-up', encoding='utf-8')\n"
            "raise SystemExit(status)\n",
            encoding="utf-8",
        )
        self.make_executable(
            "midclt",
            "#!/bin/sh\n"
            "printf '%s\\n' \"$*\" >> \"$MIDCLT_LOG\"\n"
            "case \"$*\" in\n"
            "  *app.outdated_docker_images*) exit \"${FAKE_OUTDATED_STATUS:-0}\" ;;\n"
            "  *app.query*) printf '%s\\n' \"$FAKE_APP_QUERY\"; exit \"${FAKE_QUERY_STATUS:-0}\" ;;\n"
            "  *app.redeploy*) exit \"${FAKE_REDEPLOY_STATUS:-0}\" ;;\n"
            "esac\n"
            "exit 2\n",
        )
        self.make_executable(
            "curl",
            "#!/bin/sh\n"
            "printf '%s\\n' \"$*\" >> \"$CURL_LOG\"\n"
            "exit \"${FAKE_CURL_STATUS:-0}\"\n",
        )
        self.base_env = os.environ.copy()
        self.base_env.update({
            "PATH": f"{self.fakebin}:{self.base_env['PATH']}",
            "ADRESSEN_BACKUP_SCRIPT": str(self.backup_script),
            "ADRESSEN_HEALTH_ATTEMPTS": "1",
            "ADRESSEN_HEALTH_SLEEP": "0",
            "ADRESSEN_LOCK_FILE": str(self.root / "update.lock"),
            "MIDCLT_LOG": str(self.midclt_log),
            "CURL_LOG": str(self.curl_log),
            "BACKUP_MARKER": str(self.backup_marker),
            "FAKE_APP_QUERY": self.query(False),
        })

    def tearDown(self):
        self.tempdir.cleanup()

    def make_executable(self, name, content):
        path = self.fakebin / name
        path.write_text(content, encoding="utf-8")
        path.chmod(0o755)

    def query(self, available):
        return json.dumps([{"name": "adressen", "image_updates_available": available}])

    def run_script(self, overrides=None):
        env = self.base_env.copy()
        env.update(overrides or {})
        return subprocess.run(
            ["bash", str(SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )

    def read_log(self, path):
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def test_no_update_does_not_back_up_or_redeploy(self):
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Geen update nodig", result.stdout)
        self.assertIn("app.outdated_docker_images adressen", self.read_log(self.midclt_log))
        self.assertNotIn("app.redeploy", self.read_log(self.midclt_log))
        self.assertFalse(self.backup_marker.exists())

    def test_update_backs_up_redeploys_and_checks_health(self):
        result = self.run_script({"FAKE_APP_QUERY": self.query(True)})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(self.backup_marker.exists())
        self.assertIn("call -job app.redeploy adressen", self.read_log(self.midclt_log))
        self.assertIn("api/health", self.read_log(self.curl_log))
        self.assertIn("Update succesvol afgerond", result.stdout)

    def test_backup_failure_blocks_redeploy(self):
        result = self.run_script({
            "FAKE_APP_QUERY": self.query(True),
            "FAKE_BACKUP_STATUS": "1",
        })
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Back-up mislukt", result.stdout)
        self.assertNotIn("app.redeploy", self.read_log(self.midclt_log))

    def test_redeploy_failure_stops_before_health_check(self):
        result = self.run_script({
            "FAKE_APP_QUERY": self.query(True),
            "FAKE_REDEPLOY_STATUS": "1",
        })
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Redeploy mislukt", result.stdout)
        self.assertEqual(self.read_log(self.curl_log), "")

    def test_failed_health_check_reports_failure(self):
        result = self.run_script({
            "FAKE_APP_QUERY": self.query(True),
            "FAKE_CURL_STATUS": "1",
        })
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Health check mislukt", result.stdout)
        self.assertIn("app.redeploy", self.read_log(self.midclt_log))

    def test_invalid_update_status_blocks_redeploy(self):
        result = self.run_script({
            "FAKE_APP_QUERY": json.dumps([{"name": "adressen"}]),
        })
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("update-status kon niet worden gelezen", result.stdout)
        self.assertNotIn("app.redeploy", self.read_log(self.midclt_log))


if __name__ == "__main__":
    unittest.main()
