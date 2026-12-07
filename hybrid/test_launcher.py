import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from launcher import Manager, check_pe

def fake_pe(path):
    header = bytearray(128)
    header[:2] = b"MZ"
    header[60:64] = (64).to_bytes(4, "little")
    header[64:68] = b"PE\0\0"
    path.write_bytes(header)

class Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.manager = Manager(Path(self.temp.name))
    def test_reject_html(self):
        path = self.manager.root / "bad.exe"
        path.write_text("<html>")
        with self.assertRaises(ValueError):
            check_pe(path)
    def test_persistent_selection(self):
        path = self.manager.prefix / "drive_c" / "Launcher.exe"
        path.parent.mkdir(parents=True)
        fake_pe(path)
        self.manager.select_launcher(path)
        self.assertEqual(Manager(self.manager.root).launcher(), path)
    def test_outside_prefix(self):
        path = self.manager.root / "outside.exe"
        fake_pe(path)
        with self.assertRaises(ValueError):
            self.manager.select_launcher(path)
    def test_lock(self):
        with self.manager.locked():
            with self.assertRaises(RuntimeError):
                with self.manager.locked():
                    pass
    def test_environment(self):
        with patch.dict("os.environ", {"WINEPREFIX": "/wrong", "LD_PRELOAD": "wrong"}):
            env = self.manager.environment()
        self.assertEqual(env["WINEPREFIX"], str(self.manager.prefix))
        self.assertNotIn("LD_PRELOAD", env)
        self.assertEqual(env["GAMEID"], "umu-default")
    def test_missing_runner(self):
        with patch("shutil.which", return_value=None):
            with self.assertRaises(RuntimeError):
                self.manager.install()
    def test_run_arguments(self):
        path = self.manager.root / "installer with spaces.exe"
        fake_pe(path)
        with patch("shutil.which", return_value="/usr/bin/umu-run"), patch("subprocess.run") as run:
            run.return_value.returncode = 0
            self.manager.run(path, lambda _: None)
            self.assertEqual(run.call_args.args[0], ["/usr/bin/umu-run", str(path)])
            self.assertEqual(run.call_args.kwargs["env"]["WINEPREFIX"], str(self.manager.prefix))
if __name__ == "__main__":
    unittest.main()
