import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from launcher import Manager

class RunnerDiscoveryTests(unittest.TestCase):
    def test_steam_library_and_ge_proton(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            steam = home / ".local/share/Steam"
            library = Path(tmp) / "SD card"
            valve = library / "steamapps/common/Proton 11"
            ge = steam / "compatibilitytools.d/GE-Proton11-17"
            for runner in (valve, ge):
                runner.mkdir(parents=True)
                (runner / "proton").touch()
            (steam / "steamapps").mkdir()
            (steam / "steamapps/libraryfolders.vdf").write_text('"libraryfolders"\n{\n"1"\n{\n"path" "' + str(library) + '"\n}\n}\n')
            with patch("launcher.Path.home", return_value=home), patch.dict(os.environ, {"XDG_DATA_HOME": str(home / ".local/share")}):
                manager = Manager(Path(tmp) / "managed")
                runners = manager.installed_runners()
                self.assertIn(str(valve), runners)
                self.assertIn(str(ge), runners)
                manager.settings["proton"] = str(valve)
                self.assertEqual(manager.selected_runner_info(), {"selection": "Proton 11", "mode": "explicit_path", "resolved": True})
                manager.settings["proton"] = "GE-Proton"
                self.assertFalse(manager.selected_runner_info()["resolved"])

if __name__ == "__main__":
    unittest.main()
