import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from subprocess import CompletedProcess, TimeoutExpired

from launcher import Manager, quick_launch

class PlayProfileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.manager = Manager(self.temp.name)
        self.exe = Path(self.temp.name) / "launcher.exe"
        self.manager.launcher = lambda: self.exe

    def test_existing_config_defaults_to_normal(self):
        self.manager.config.write_text(json.dumps({"proton": "/opt/Proton Experimental", "webview": "software"}))
        loaded = Manager(self.temp.name)
        self.assertEqual(loaded.settings["play_profile"], "normal")
        self.assertEqual(loaded.settings["proton"], "/opt/Proton Experimental")
        with patch.object(self.manager, "run") as run:
            self.manager.launch()
            run.assert_called_once()
            self.assertNotIn("performance", run.call_args.kwargs)

    def test_saved_safe_profile_uses_same_runner_and_prefix(self):
        self.manager.settings.update(play_profile="safe", proton="/opt/Proton Experimental",
                                     webview="opengl", gamemode="on", gamescope="on", mangohud="on")
        self.manager.save()
        before = self.manager.config.read_bytes()
        observed = []
        def run(exe, emit, performance=True):
            observed.append((self.manager.environment(performance), performance))
        with patch.object(self.manager, "run", side_effect=run), patch.dict("os.environ", {"MANGOHUD": "1", "PROTON_USE_WINED3D": "1"}):
            quick_launch(self.manager, settings_ui=lambda *a, **k: self.fail("unexpected UI"))
        env, performance = observed[0]
        self.assertFalse(performance)
        self.assertEqual(env["WINEPREFIX"], str(self.manager.prefix))
        self.assertEqual(env["PROTONPATH"], "/opt/Proton Experimental")
        self.assertEqual(env["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"], "--disable-gpu")
        self.assertNotIn("PROTON_USE_WINED3D", env)
        self.assertNotIn("MANGOHUD", env)
        self.assertEqual(self.manager.config.read_bytes(), before)
        self.assertEqual(self.manager.settings["webview"], "opengl")

    def test_safe_failure_and_lock(self):
        self.manager.settings["play_profile"] = "safe"
        self.manager.save()
        before = self.manager.config.read_bytes()
        with patch.object(self.manager, "run", side_effect=RuntimeError("test failure")):
            with self.assertRaisesRegex(RuntimeError, "test failure"):
                self.manager.launch()
        with self.manager.locked(), self.assertRaisesRegex(RuntimeError, "Another managed"):
            self.manager.launch()
        self.assertEqual(self.manager.config.read_bytes(), before)
        self.assertEqual(self.manager.settings["play_profile"], "safe")

    def test_x11_needs_display_and_invalid_profile_rejected(self):
        self.manager.settings["play_profile"] = "x11"
        with patch.dict("os.environ", {}, clear=True), self.assertRaisesRegex(RuntimeError, "X display"):
            self.manager.launch()
        self.manager.settings["play_profile"] = "invalid"
        with self.assertRaisesRegex(ValueError, "Unknown saved"):
            self.manager.launch()

    def test_report_is_private_and_nonmutating(self):
        self.manager.settings.update(proton="/private/runner", webview="opengl", gamemode="on")
        before = self.manager.settings.copy()
        report = self.manager.play_profile_report()
        self.assertTrue(report["profiles"]["normal"]["forced_wined3d"])
        self.assertFalse(report["profiles"]["safe"]["forced_wined3d"])
        self.assertFalse(report["profiles"]["safe"]["game_mode_wrapper"])
        self.assertNotIn("/private", json.dumps(report))
        self.assertEqual(before, self.manager.settings)
        self.assertFalse(self.manager.config.exists())

    def test_graphics_probe_bounded_and_no_raw_output(self):
        with patch("launcher.shutil.which", return_value="/usr/bin/vulkaninfo"), patch("launcher.subprocess.run") as run:
            run.return_value = CompletedProcess([], 0)
            self.assertEqual(self.manager.graphics_report()["vulkan_probe"], "passed")
            self.assertEqual(run.call_args.kwargs["timeout"], 8)
            run.side_effect = TimeoutExpired([], 8)
            self.assertEqual(self.manager.graphics_report()["vulkan_probe"], "timeout")
        with patch("launcher.shutil.which", return_value=None):
            self.assertEqual(self.manager.graphics_report()["vulkan_probe"], "not_installed")

if __name__ == "__main__":
    unittest.main()
