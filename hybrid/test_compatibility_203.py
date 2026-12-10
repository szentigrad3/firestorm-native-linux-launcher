import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from launcher import Manager, inspect_game, gaming_environment_report, game_folder

def fake_pe(path):
    header = bytearray(128)
    header[:2] = b"MZ"
    header[60:64] = (64).to_bytes(4, "little")
    header[64:68] = b"PE\0\0"
    path.write_bytes(header)

class CompatibilityTests(unittest.TestCase):
    def test_renamed_client(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            game = root / "Midnight"
            game.mkdir()
            exe = game / "World of Warcraft 12.0.7.exe"
            fake_pe(exe)
            self.assertTrue(game_folder(game))
            self.assertEqual(inspect_game(root)["executables"], ["world of warcraft 12.0.7.exe"])
            self.assertEqual(inspect_game(exe)["executables"], ["world of warcraft 12.0.7.exe"])

    def test_arbitrary_selected_pe_is_redacted_not_auto_discovered(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root / "private-custom-name.exe"
            fake_pe(exe)
            self.assertFalse(game_folder(root))
            self.assertEqual(inspect_game(exe)["executables"], ["custom-executable.exe"])
            self.assertNotIn("private-custom-name", json.dumps(inspect_game(exe)))
            with self.assertRaises(ValueError):
                inspect_game(root)
            exe.write_bytes(b"not PE")
            with self.assertRaises(ValueError):
                inspect_game(exe)

    def test_gaming_report_never_exports_values(self):
        report = gaming_environment_report({"SteamAppId": "private-id", "DXVK_STATE_CACHE_PATH": "/private/path",
                                            "XDG_CURRENT_DESKTOP": "gamescope"})
        self.assertTrue(report["any_shader_cache_variable"])
        self.assertTrue(report["gamescope_desktop"])
        self.assertNotIn("private", json.dumps(report))

    def test_direct_comparison_separates_prefix_and_preserves_preferences(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manager = Manager(root / "managed")
            manager.save()
            original = manager.config.read_bytes()
            game = root / "SD card"
            game.mkdir()
            exe = game / "World of Warcraft 12.0.7.exe"
            fake_pe(exe)
            runner = root / "Proton 11"
            runner.mkdir()
            (runner / "proton").touch()
            calls = []
            def record(child, args, cwd, emit, **kwargs):
                calls.append((child.prefix, child.environment(False), args, cwd, kwargs))
            with patch.object(Manager, "run_command", autospec=True, side_effect=record):
                manager.direct_game_comparison(exe, runner, lambda _: None)
                with manager.locked(), self.assertRaises(RuntimeError):
                    manager.direct_game_comparison(exe, runner, lambda _: None)
            self.assertEqual(len(calls), 1)
            prefix, env, args, cwd, options = calls[0]
            self.assertNotEqual(prefix, manager.prefix)
            self.assertTrue(prefix.is_relative_to(manager.root / "game-comparison"))
            self.assertEqual(env["PROTONPATH"], str(runner))
            self.assertNotIn("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", env)
            self.assertEqual(args, [str(exe)])
            self.assertEqual(cwd, game)
            self.assertEqual(options["extra_library"], game)
            self.assertIs(options["session_owner"], manager)
            self.assertEqual(manager.config.read_bytes(), original)
            self.assertFalse(manager.prefix.exists())

if __name__ == "__main__":
    unittest.main()
