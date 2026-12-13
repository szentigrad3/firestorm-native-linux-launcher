import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from launcher import Manager, SessionBusy, quick_launch

class BackgroundRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.manager = Manager(self.temp.name)

    def test_idle_and_legacy_lock_never_stopped(self):
        self.assertEqual(self.manager.session_status()["state"], "idle")
        with self.manager.locked():
            self.assertEqual(self.manager.session_status()["state"], "active")
            self.assertFalse(self.manager.session_status()["recoverable"])
            self.assertFalse(self.manager.request_background_stop("0" * 32))
        self.assertEqual(self.manager.session_status()["state"], "idle")
        self.assertTrue((self.manager.root / "session.lock").exists())

    def test_duplicate_quick_launch_not_a_generic_failure(self):
        calls = []
        with patch.object(self.manager, "launcher", return_value=Path("/installed.exe")), self.manager.locked():
            quick_launch(self.manager, emit=lambda msg: None, settings_ui=lambda *a, **k: calls.append(k))
        self.assertEqual(len(calls), 1)
        self.assertIn("already running", calls[0]["initial_message"])
        self.assertNotIn("Launch failed", calls[0]["initial_message"])

    def test_real_cross_process_stop_only_owned_session(self):
        script = """
import sys
from pathlib import Path
from launcher import Manager, SessionStopped
manager = Manager(sys.argv[1])
try:
    with manager.locked(), manager.recoverable_launch(), (manager.logdir / 'recovery-test.log').open('w') as log:
        manager._run_interactive([sys.executable, '-c', 'import time; time.sleep(60)'], manager.environment(), manager.root, log)
except SessionStopped:
    sys.exit(0)
sys.exit(3)
"""
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parent))
        owner = subprocess.Popen([sys.executable, "-c", script, self.temp.name], env=env, start_new_session=True)
        unrelated = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True)
        try:
            deadline = time.monotonic() + 8
            while not self.manager.session_status()["recoverable"] and time.monotonic() < deadline:
                time.sleep(0.05)
            status = self.manager.session_status()
            self.assertTrue(status["recoverable"], status)
            self.assertEqual(status["owner_pid"], owner.pid)
            with self.assertRaises(SessionBusy):
                with self.manager.locked():
                    self.fail("second lock acquired")
            token = self.manager._active_session_record()["token"]
            self.assertFalse(self.manager.request_background_stop("0" * 32))
            self.assertIsNone(owner.poll())
            self.assertTrue(self.manager.request_background_stop(token))
            self.assertEqual(owner.wait(timeout=15), 0)
            self.assertIsNone(unrelated.poll())
            self.assertEqual(self.manager.session_status()["state"], "idle")
            self.assertFalse(self.manager.request_background_stop(token))
            self.assertFalse((self.manager.root / "active-session.json").exists())
            self.assertFalse((self.manager.root / "stop-request.json").exists())
        finally:
            record = self.manager._active_session_record()
            if record:
                self.manager.request_background_stop(record["token"])
            for proc in (owner, unrelated):
                if proc.poll() is None:
                    try:
                        proc.wait(timeout=3 if proc is owner else 0.1)
                    except subprocess.TimeoutExpired:
                        proc.terminate()
                        proc.wait(timeout=5)

    def test_stale_metadata_is_not_authority(self):
        self.manager._write_session_record("active-session.json", {"owner": os.getpid(), "token": "a"*32, "start_ticks": "impossible"})
        self.assertEqual(self.manager.session_status()["state"], "idle")
        self.assertFalse(self.manager.request_background_stop("a"*32))
        with self.manager.locked():
            self.assertFalse(self.manager.session_status()["recoverable"])

if __name__ == "__main__":
    unittest.main()
