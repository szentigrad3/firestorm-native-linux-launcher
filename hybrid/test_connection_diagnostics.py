import json
from pathlib import Path
import tempfile
import subprocess
import sys
import os
import unittest

from connection_diagnostics import inspect_game, portal_value

class ConnectionDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "Wow.exe").touch()
        (self.root / "WTF").mkdir()

    def test_only_allowlisted_values_exported(self):
        (self.root / "WTF/Config.wtf").write_text(
            'SET Portal "legion.logon.firestorm-servers.com"\n'
            'SET accountName "secret@example.test"\n'
            'SET portal "private.example.test"\n')
        (self.root / "WTF/Firestorm.wtf").write_text('SET portal "RU"\n')
        (self.root / "WTF/Account.wtf").write_text('SET portal "XX"\n')
        (self.root / ".build.info").write_text(
            'Active!DEC:1|Version!STRING:0|Other!STRING:0\n'
            '1|10.2.7.12345|secret-token\n0|9.0.0|secret-token\n')
        data = inspect_game(self.root)
        self.assertEqual(data["build_info"][0]["active_entries"], 1)
        self.assertEqual(data["build_info"][0]["active_versions"], ["10.2.7.12345"])
        self.assertEqual(data["configuration"][0]["portal_values"],
            ["legion.logon.firestorm-servers.com", "[non-Firestorm or unrecognised value redacted]"])
        self.assertEqual(data["configuration"][1]["portal_values"], ["RU"])
        report = json.dumps(data)
        for secret in ("secret", "private.example.test", str(self.root), '"XX"'):
            self.assertNotIn(secret, report)

    def test_missing_build_and_config(self):
        report = inspect_game(self.root)
        self.assertEqual(report["build_info"], [{"present": False}])
        self.assertEqual(report["configuration"], [])

    def test_no_active_build(self):
        (self.root / ".build.info").write_text("Active!DEC:1|Version!STRING:0\n0|1.2.3\n")
        self.assertEqual(inspect_game(self.root)["build_info"][0]["active_entries"], 0)

    def test_invalid_game_folder(self):
        (self.root / "Wow.exe").unlink()
        with self.assertRaises(ValueError):
            inspect_game(self.root)

    def test_installed_cli_does_not_create_prefix_or_settings(self):
        launcher = Path(__file__).with_name("launcher.py")
        data = self.root / "fresh-xdg"
        result = subprocess.run([sys.executable, str(launcher), "connection-report", str(self.root)],
                                env=dict(os.environ, XDG_DATA_HOME=str(data)), capture_output=True,
                                text=True, check=True, timeout=10)
        self.assertEqual(json.loads(result.stdout)["executables"], ["wow.exe"])
        self.assertFalse(data.exists())

    def test_symlinked_configuration_is_not_read(self):
        secret = self.root / "private.txt"
        secret.write_text('SET portal "EU"\n')
        (self.root / "WTF/Config.wtf").symlink_to(secret)
        config = inspect_game(self.root)["configuration"][0]
        self.assertTrue(config["read_error"])
        self.assertEqual(config["portal_values"], [])

    def test_nested_custom_install_and_exact_executable(self):
        (self.root / "Wow.exe").unlink()
        game = self.root / "SD card" / "Midnight" / "_retail_"
        game.mkdir(parents=True)
        exe = game / "Wow.EXE"
        exe.touch()
        (game / "WTF").mkdir()
        (game / "WTF/Config.wtf").write_text('SET portal="EU"\n')
        (game.parent / ".build.info").write_text("Active!DEC:1|Version!STRING:0\n1|12.0.7.12345\n")
        for selection in (self.root, exe, game):
            report = inspect_game(selection)
            self.assertEqual(report["configuration"][0]["portal_values"], ["EU"])
            self.assertEqual(report["build_info"][0]["active_entries"], 1)
            self.assertEqual(report["build_info_location"], "parent_directory")
            self.assertNotIn(str(self.root), json.dumps(report))

    def test_ambiguous_parent_requires_exact_selection(self):
        (self.root / "Wow.exe").unlink()
        for name in ("first", "second"):
            game = self.root / name
            game.mkdir()
            (game / "Wow.exe").touch()
        with self.assertRaisesRegex(ValueError, "Multiple games"):
            inspect_game(self.root)
        self.assertEqual(inspect_game(self.root / "first/Wow.exe")["executables"], ["wow.exe"])

    def test_portal_domain_boundary(self):
        for value in ("firestorm-servers.com.evil.test", "evilfirestorm-servers.com", "192.0.2.1"):
            self.assertIn("redacted", portal_value(value))

if __name__ == "__main__":
    unittest.main()
