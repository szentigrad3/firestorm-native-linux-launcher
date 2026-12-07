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
    def test_discover_new_launcher_name(self):
        path = self.manager.prefix / "drive_c" / "Program Files" / "Firestorm" / "Firestorm Launcher.exe"
        path.parent.mkdir(parents=True)
        fake_pe(path)
        self.assertEqual(self.manager.launcher(), path)
    def test_ambiguous_discovery(self):
        for name in ("A", "B"):
            path = self.manager.prefix / "drive_c" / "Program Files" / name / "Firestorm Launcher.exe"
            path.parent.mkdir(parents=True)
            fake_pe(path)
        self.assertIsNone(self.manager.launcher())
    def test_discovery_ignores_symlink_outside_prefix(self):
        path = self.manager.root / "external.exe"
        fake_pe(path)
        link = self.manager.prefix / "drive_c" / "Program Files" / "Firestorm Launcher.exe"
        link.parent.mkdir(parents=True)
        link.symlink_to(path)
        self.assertIsNone(self.manager.launcher())
    def test_webview_profile(self):
        self.manager.settings["webview"] = "software"
        with patch.dict("os.environ", {"WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS": "--no-sandbox"}):
            self.assertEqual(self.manager.environment()["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"], "--disable-gpu")
        self.manager.settings["webview"] = "default"
        self.assertNotIn("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", self.manager.environment())
    def test_repair_uses_managed_runtime(self):
        with patch("shutil.which", return_value="/usr/bin/umu-run"), patch("subprocess.run") as run:
            run.return_value.returncode = 0
            self.manager.repair_component("webview2", lambda _: None)
            self.assertEqual(run.call_args.args[0], ["/usr/bin/umu-run", "winetricks", "webview2"])
            self.assertEqual(run.call_args.kwargs["env"]["WINEPREFIX"], str(self.manager.prefix))
    def test_reject_unknown_component(self):
        with self.assertRaises(ValueError):
            self.manager.repair_component("unknown")
if __name__ == "__main__":
    unittest.main()
