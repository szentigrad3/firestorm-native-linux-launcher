#!/usr/bin/env python3
"""Integration check for actual installed wrapper update, without publishing releases."""
import hashlib
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
from unittest.mock import patch

from launcher import Manager, VERSION
from build_package import build

def main():
    with tempfile.TemporaryDirectory(prefix="firestorm-update-ci-") as tmp:
        root = Path(tmp)
        with patch.dict(os.environ, {"XDG_DATA_HOME": str(root / "data")}):
            source = Path(__file__).resolve().parent
            previous = os.environ.get("FIRESTORM_PREVIOUS_SOURCE")
            installer_source = Path(previous).resolve() if previous else source
            subprocess.run(["sh", str(installer_source / "install.sh")], check=True)
            app = root / "data/firestorm-hybrid-app"
            manager = Manager()
            current = app / "launcher.py"
            original = (source / "launcher.py").read_bytes()
            if previous:
                old = current.read_bytes()
                expected_previous = os.environ["FIRESTORM_PREVIOUS_VERSION"]
                assert ('VERSION = "' + expected_previous + '"').encode() in old
                assert old == (installer_source / "launcher.py").read_bytes()
            else:
                old = original.replace(('VERSION = "' + VERSION + '"').encode(),
                                       b'VERSION = "2.0.0-alpha.1"', 1)
                current.write_bytes(old)
            assert old != original
            manager.prefix.mkdir()
            sentinel = manager.prefix / "preserve-me.txt"
            sentinel.write_text("existing prefix")
            manager.settings["gamemode"] = "on"
            manager.save()
            settings_before = manager.config.read_bytes()
            archive = build(root / "dist")
            payload = archive.read_bytes()
            expected = hashlib.sha256(payload).hexdigest()
            checksum = (expected + "  " + archive.name + "\n").encode()
            spec = importlib.util.spec_from_file_location("installed_update", app / "update.py")
            updater = importlib.util.module_from_spec(spec)
            # Import the installed previous launcher as well as its updater.
            # Otherwise Python would reuse the candidate launcher from sys.modules.
            old_spec = importlib.util.spec_from_file_location("launcher", current)
            old_launcher = importlib.util.module_from_spec(old_spec)
            with patch.dict(sys.modules, {"launcher": old_launcher}):
                old_spec.loader.exec_module(old_launcher)
                spec.loader.exec_module(updater)
            if previous:
                assert old_launcher.VERSION == expected_previous
                assert updater.VERSION == expected_previous
            manager = old_launcher.Manager()
            release = {"version": "v" + VERSION, "asset": archive.name}
            def fetch_valid(url, limit):
                return checksum if url.endswith(".sha256") else payload
            # A corrupt package must never reach the installer.
            with patch.object(updater, "fetch", side_effect=lambda url, limit: checksum if url.endswith(".sha256") else b"corrupt"):
                try:
                    updater.apply_update(manager, release)
                except ValueError as exc:
                    assert "checksum mismatch" in str(exc)
                else:
                    raise AssertionError("Corrupted package accepted")
            assert current.read_bytes() == old
            # A live managed session must prevent even a verified update.
            with manager.locked(), patch.object(updater, "fetch", side_effect=fetch_valid):
                try:
                    updater.apply_update(manager, release)
                except subprocess.CalledProcessError:
                    pass
                else:
                    raise AssertionError("Update replaced a running session")
            assert current.read_bytes() == old
            # Real download/installation pipeline with fixture bytes at the network boundary.
            with patch.object(updater, "fetch", side_effect=fetch_valid):
                updater.apply_update(manager, release)
            assert current.read_bytes() == original
            assert (app / "launcher.previous.py").read_bytes() == old
            assert sentinel.read_text() == "existing prefix"
            assert manager.config.read_bytes() == settings_before
            subprocess.run(["sh", str(source / "install.sh"), "--rollback"], check=True)
            assert current.read_bytes() == old
            assert sentinel.read_text() == "existing prefix"
            assert manager.config.read_bytes() == settings_before
            print("Installed update, corruption rejection, active-session protection and rollback passed.")

if __name__ == "__main__":
    main()
