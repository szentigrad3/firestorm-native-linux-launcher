import json
from pathlib import Path
import tempfile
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

    def test_portal_domain_boundary(self):
        for value in ("firestorm-servers.com.evil.test", "evilfirestorm-servers.com", "192.0.2.1"):
            self.assertIn("redacted", portal_value(value))

if __name__ == "__main__":
    unittest.main()
