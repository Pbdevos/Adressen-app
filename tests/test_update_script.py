import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "update-adressen.sh"


class UpdateScriptTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.src = self.root / "src"
        self.config = self.root / "config"
        self.data = self.root / "data"
        self.remote = self.root / "remote.git"
        self.fakebin = self.root / "bin"
        self.config.mkdir()
        self.data.mkdir()
        self.fakebin.mkdir()
        self.docker_log = self.root / "docker.log"
        self.curl_log = self.root / "curl.log"
        self.python_log = self.root / "python.log"
        (self.config / "adressen.env").write_text("", encoding="utf-8")
        (self.config / "daily-backup.py").write_text("", encoding="utf-8")
        self.make_executable(
            "docker",
            "#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$DOCKER_LOG\"\nexit \"${FAKE_DOCKER_STATUS:-0}\"\n",
        )
        self.make_executable(
            "curl",
            "#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$CURL_LOG\"\nexit \"${FAKE_CURL_STATUS:-0}\"\n",
        )
        self.make_executable(
            "python3",
            "#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$PYTHON_LOG\"\nexit \"${FAKE_PYTHON_STATUS:-0}\"\n",
        )
        self.git(["init", "--bare", str(self.remote)])
        self.git(["init", "-b", "main", str(self.src)])
        self.git(["-C", str(self.src), "config", "user.name", "Update Tests"])
        self.git(["-C", str(self.src), "config", "user.email", "tests@example.invalid"])
        (self.src / "compose.yaml").write_text("services: {}\n", encoding="utf-8")
        (self.src / "scripts").mkdir()
        shutil.copy2(SCRIPT, self.src / "scripts" / "update-adressen.sh")
        self.git(["-C", str(self.src), "add", "--", "compose.yaml", "scripts/update-adressen.sh"])
        self.git(["-C", str(self.src), "commit", "-m", "Initial test version"])
        self.git(["-C", str(self.src), "remote", "add", "origin", str(self.remote)])
        self.git(["-C", str(self.src), "push", "-u", "origin", "main"])
        self.git(["--git-dir", str(self.remote), "symbolic-ref", "HEAD", "refs/heads/main"])
        self.base_env = os.environ.copy()
        self.base_env.update({
            "PATH": f"{self.fakebin}:{self.base_env['PATH']}",
            "ADRESSEN_APP_ROOT": str(self.root),
            "ADRESSEN_HEALTH_ATTEMPTS": "1",
            "ADRESSEN_HEALTH_SLEEP": "0",
            "ADRESSEN_LOCK_FILE": str(self.root / "update.lock"),
            "DOCKER_LOG": str(self.docker_log),
            "CURL_LOG": str(self.curl_log),
            "PYTHON_LOG": str(self.python_log),
        })
        self.publish_count = 0

    def tearDown(self):
        self.tempdir.cleanup()

    def make_executable(self, name, content):
        path = self.fakebin / name
        path.write_text(content, encoding="utf-8")
        path.chmod(0o755)

    def git(self, args):
        return subprocess.run(
            ["git", *args],
            check=True,
            capture_output=True,
            text=True,
            timeout=20,
        )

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

    def publish_change(self):
        self.publish_count += 1
        publisher = self.root / f"publisher-{self.publish_count}"
        self.git(["clone", "--branch", "main", str(self.remote), str(publisher)])
        self.git(["-C", str(publisher), "config", "user.name", "Publisher"])
        self.git(["-C", str(publisher), "config", "user.email", "publisher@example.invalid"])
        (publisher / "change.txt").write_text(f"change {self.publish_count}\n", encoding="utf-8")
        self.git(["-C", str(publisher), "add", "--", "change.txt"])
        self.git(["-C", str(publisher), "commit", "-m", f"Change {self.publish_count}"])
        self.git(["-C", str(publisher), "push", "origin", "main"])
        return self.git(["-C", str(publisher), "rev-parse", "HEAD"]).stdout.strip()

    def head(self):
        return self.git(["-C", str(self.src), "rev-parse", "HEAD"]).stdout.strip()

    def read_log(self, path):
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def assert_success(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_no_update_does_not_back_up_or_build(self):
        result = self.run_script()
        self.assert_success(result)
        self.assertIn("Geen update nodig", result.stdout)
        self.assertEqual(self.read_log(self.docker_log), "")
        self.assertEqual(self.read_log(self.python_log), "")

    def test_update_backs_up_builds_checks_health_and_refreshes_script(self):
        remote_head = self.publish_change()
        result = self.run_script()
        self.assert_success(result)
        self.assertEqual(self.head(), remote_head)
        self.assertIn("daily-backup.py", self.read_log(self.python_log))
        self.assertIn("up -d --build", self.read_log(self.docker_log))
        self.assertIn("api/health", self.read_log(self.curl_log))
        self.assertTrue((self.config / "update-adressen.sh").is_file())
        first_docker_log = self.read_log(self.docker_log)
        second_result = self.run_script()
        self.assert_success(second_result)
        self.assertIn("Geen update nodig", second_result.stdout)
        self.assertEqual(self.read_log(self.docker_log), first_docker_log)

    def test_dirty_source_tree_blocks_update(self):
        previous_head = self.head()
        self.publish_change()
        (self.src / "local-change.txt").write_text("local\n", encoding="utf-8")
        result = self.run_script()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("lokale wijzigingen", result.stdout)
        self.assertEqual(self.head(), previous_head)
        self.assertEqual(self.read_log(self.docker_log), "")
        self.assertEqual(self.read_log(self.python_log), "")

    def test_backup_failure_blocks_update(self):
        previous_head = self.head()
        self.publish_change()
        result = self.run_script({"FAKE_PYTHON_STATUS": "1"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Back-up mislukt", result.stdout)
        self.assertEqual(self.head(), previous_head)
        self.assertEqual(self.read_log(self.docker_log), "")

    def test_failed_health_check_rolls_back(self):
        previous_head = self.head()
        self.publish_change()
        result = self.run_script({"FAKE_CURL_STATUS": "1"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Health check mislukt", result.stdout)
        self.assertIn("Rollback", result.stdout)
        self.assertEqual(self.head(), previous_head)
        self.assertEqual(self.read_log(self.docker_log).count("up -d --build"), 2)
        self.assertFalse((self.config / "update-adressen.sh").exists())


if __name__ == "__main__":
    unittest.main()
