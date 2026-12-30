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
        self.docker_log = self.root / "docker.log"
        self.backup_marker = self.root / "backup.marker"
        self.redeploy_marker = self.root / "redeploy.marker"
        self.image_check_count = self.root / "image-check-count"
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
            "  *app.query*) printf '[{\"name\":\"adressen\",\"state\":\"%s\"}]' \"$FAKE_APP_STATE\"; exit \"${FAKE_QUERY_STATUS:-0}\" ;;\n"
            "  *app.redeploy*)\n"
            "    grep -q '^pull ghcr.io/pbdevos/adressen-app:latest$' \"$DOCKER_LOG\" || exit 91\n"
            "    touch \"$REDEPLOY_MARKER\"; exit \"${FAKE_REDEPLOY_STATUS:-0}\" ;;\n"
            "esac\n"
            "exit 2\n",
        )
        self.make_executable(
            "curl",
            "#!/bin/sh\n"
            "printf '%s\\n' \"$*\" >> \"$CURL_LOG\"\n"
            "case \"$*\" in\n"
            "  *ghcr.io/token*)\n"
            "    if [ \"${FAKE_REGISTRY_STATUS:-0}\" -ne 0 ]; then exit \"$FAKE_REGISTRY_STATUS\"; fi\n"
            "    printf '%s' '{\"token\":\"test-token\"}' ;;\n"
            "  *manifests/latest*) printf '%s' \"$FAKE_INDEX_JSON\" ;;\n"
            "  *manifests/sha256:manifest-amd64*) printf '{\"config\":{\"digest\":\"%s\"}}' \"$FAKE_REMOTE_IMAGE_ID\" ;;\n"
            "  *api/health*) exit \"${FAKE_CURL_STATUS:-0}\" ;;\n"
            "  *) exit 2 ;;\n"
            "esac\n"
            "exit 0\n",
        )
        self.make_executable(
            "docker",
            "#!/bin/sh\n"
            "printf '%s\\n' \"$*\" >> \"$DOCKER_LOG\"\n"
            "case \"$*\" in\n"
            "  \"pull ghcr.io/pbdevos/adressen-app:latest\") exit \"${FAKE_PULL_STATUS:-0}\" ;;\n"
            "  *\"ps --filter name=adressen\"*)\n"
            "    case \"${FAKE_CONTAINER_COUNT:-1}\" in\n"
            "      0) ;;\n"
            "      1) printf 'container1\\n' ;;\n"
            "      2) printf 'container1\\ncontainer2\\n' ;;\n"
            "    esac ;;\n"
            "  *\"inspect --format {{.Image}} container1\"*)\n"
            "    if [ -f \"$REDEPLOY_MARKER\" ] && [ \"${FAKE_IGNORE_REDEPLOY:-0}\" -eq 0 ]; then\n"
            "      count=0\n"
            "      if [ -f \"$IMAGE_CHECK_COUNT\" ]; then count=$(cat \"$IMAGE_CHECK_COUNT\"); fi\n"
            "      count=$((count + 1))\n"
            "      printf '%s' \"$count\" > \"$IMAGE_CHECK_COUNT\"\n"
            "      if [ \"$count\" -gt \"${FAKE_IMAGE_DELAY:-0}\" ]; then\n"
            "        printf '%s\\n' \"$FAKE_REMOTE_IMAGE_ID\"\n"
            "      else\n"
            "        printf '%s\\n' \"$FAKE_CONTAINER_IMAGE_ID\"\n"
            "      fi\n"
            "    else\n"
            "      printf '%s\\n' \"$FAKE_CONTAINER_IMAGE_ID\"\n"
            "    fi ;;\n"
            "  *) exit 2 ;;\n"
            "esac\n"
            "exit 0\n",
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
            "DOCKER_LOG": str(self.docker_log),
            "BACKUP_MARKER": str(self.backup_marker),
            "REDEPLOY_MARKER": str(self.redeploy_marker),
            "IMAGE_CHECK_COUNT": str(self.image_check_count),
            "FAKE_APP_STATE": "RUNNING",
            "FAKE_CONTAINER_IMAGE_ID": "sha256:same",
            "FAKE_REMOTE_IMAGE_ID": "sha256:same",
            "FAKE_INDEX_JSON": json.dumps({
                "manifests": [{
                    "digest": "sha256:manifest-amd64",
                    "platform": {"os": "linux", "architecture": "amd64"},
                }],
            }),
        })

    def tearDown(self):
        self.tempdir.cleanup()

    def make_executable(self, name, content):
        path = self.fakebin / name
        path.write_text(content, encoding="utf-8")
        path.chmod(0o755)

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

    def test_no_update_when_running_image_matches_remote(self):
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Geen update nodig", result.stdout)
        self.assertNotIn("app.redeploy", self.read_log(self.midclt_log))
        self.assertFalse(self.backup_marker.exists())
        self.assertIn("ghcr.io", self.read_log(self.curl_log))

    def test_update_backs_up_redeploys_and_verifies_new_image(self):
        result = self.run_script({
            "FAKE_CONTAINER_IMAGE_ID": "sha256:old",
            "FAKE_REMOTE_IMAGE_ID": "sha256:new",
        })
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(self.backup_marker.exists())
        self.assertTrue(self.redeploy_marker.exists())
        self.assertIn("call --job app.redeploy adressen", self.read_log(self.midclt_log))
        self.assertIn("pull ghcr.io/pbdevos/adressen-app:latest", self.read_log(self.docker_log))
        self.assertIn("api/health", self.read_log(self.curl_log))
        self.assertIn("Update succesvol afgerond", result.stdout)

    def test_pull_failure_blocks_redeploy(self):
        result = self.run_script({
            "FAKE_CONTAINER_IMAGE_ID": "sha256:old",
            "FAKE_REMOTE_IMAGE_ID": "sha256:new",
            "FAKE_PULL_STATUS": "1",
        })
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Image ophalen mislukt", result.stdout)
        self.assertTrue(self.backup_marker.exists())
        self.assertNotIn("app.redeploy", self.read_log(self.midclt_log))

    def test_waits_until_new_image_is_running(self):
        result = self.run_script({
            "FAKE_CONTAINER_IMAGE_ID": "sha256:old",
            "FAKE_REMOTE_IMAGE_ID": "sha256:new",
            "FAKE_IMAGE_DELAY": "2",
            "ADRESSEN_HEALTH_ATTEMPTS": "3",
        })
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.image_check_count.read_text(encoding="utf-8"), "3")
        self.assertIn("Wachten tot de nieuwe image draait", result.stdout)

    def test_backup_failure_blocks_redeploy(self):
        result = self.run_script({
            "FAKE_CONTAINER_IMAGE_ID": "sha256:old",
            "FAKE_REMOTE_IMAGE_ID": "sha256:new",
            "FAKE_BACKUP_STATUS": "1",
        })
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Back-up mislukt", result.stdout)
        self.assertNotIn("app.redeploy", self.read_log(self.midclt_log))

    def test_redeploy_failure_stops_before_health_check(self):
        result = self.run_script({
            "FAKE_CONTAINER_IMAGE_ID": "sha256:old",
            "FAKE_REMOTE_IMAGE_ID": "sha256:new",
            "FAKE_REDEPLOY_STATUS": "1",
        })
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Redeploy mislukt", result.stdout)
        self.assertNotIn("api/health", self.read_log(self.curl_log))

    def test_failed_health_check_reports_failure(self):
        result = self.run_script({
            "FAKE_CONTAINER_IMAGE_ID": "sha256:old",
            "FAKE_REMOTE_IMAGE_ID": "sha256:new",
            "FAKE_CURL_STATUS": "1",
        })
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Health check mislukt", result.stdout)

    def test_image_mismatch_after_redeploy_reports_failure(self):
        result = self.run_script({
            "FAKE_CONTAINER_IMAGE_ID": "sha256:old",
            "FAKE_REMOTE_IMAGE_ID": "sha256:new",
            "FAKE_IGNORE_REDEPLOY": "1",
        })
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("komt na de redeploy niet overeen", result.stdout)

    def test_registry_failure_blocks_update(self):
        result = self.run_script({"FAKE_REGISTRY_STATUS": "1"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("remote image-ID kon niet worden opgehaald", result.stdout)
        self.assertNotIn("app.redeploy", self.read_log(self.midclt_log))

    def test_stopped_app_is_not_started(self):
        result = self.run_script({"FAKE_APP_STATE": "STOPPED"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("update overgeslagen", result.stdout)
        self.assertEqual(self.read_log(self.curl_log), "")
        self.assertNotIn("app.redeploy", self.read_log(self.midclt_log))

    def test_multiple_running_containers_block_update(self):
        result = self.run_script({"FAKE_CONTAINER_COUNT": "2"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("precies één draaiende container", result.stdout + result.stderr)
        self.assertNotIn("app.redeploy", self.read_log(self.midclt_log))


if __name__ == "__main__":
    unittest.main()
