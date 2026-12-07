import hashlib
import io
import os
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from launcher import Manager
import setup_runtime as runtime

class RuntimeSetupTests(unittest.TestCase):
    def archive(self, symlink=False):
        app = io.BytesIO()
        with zipfile.ZipFile(app, "w") as z:
            z.writestr("__main__.py", "print('test')")
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w") as tar:
            entry = tarfile.TarInfo("umu/umu-run")
            if symlink:
                entry.type = tarfile.SYMTYPE
                entry.linkname = "/etc/passwd"
                tar.addfile(entry)
            else:
                entry.size = len(app.getvalue())
                tar.addfile(entry, io.BytesIO(app.getvalue()))
        return out.getvalue(), app.getvalue()

    def test_extract_only_pinned_payload(self):
        archive, expected = self.archive()
        with patch.object(runtime, "SIZE", len(archive)), patch.object(runtime, "SHA256", hashlib.sha256(archive).hexdigest()):
            self.assertEqual(runtime.read_zipapp(archive), expected)

    def test_reject_bad_hash(self):
        with self.assertRaises(ValueError):
            runtime.read_zipapp(b"wrong")

    def test_reject_nonregular_payload(self):
        archive, _ = self.archive(symlink=True)
        with patch.object(runtime, "SIZE", len(archive)), patch.object(runtime, "SHA256", hashlib.sha256(archive).hexdigest()):
            with self.assertRaises(ValueError):
                runtime.read_zipapp(archive)

    def test_system_path_preferred(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"PATH": "/usr/bin:/bin"}):
            manager = Manager(Path(tmp))
            self.assertEqual(runtime.runtime_env(manager)["PATH"].split(os.pathsep),
                             ["/usr/bin", "/bin", str(runtime.managed_bin(manager))])

    def test_namespace_failure_diagnostic(self):
        from subprocess import CompletedProcess
        with tempfile.TemporaryDirectory() as tmp:
            manager = Manager(Path(tmp))
            with patch.object(runtime.shutil, "which", return_value="/usr/bin/bwrap"), \
                 patch.object(runtime.subprocess, "run", return_value=CompletedProcess([], 1, "", "setting up uid map: Permission denied")) as run:
                report = runtime.sandbox_status(manager)
                self.assertEqual(report["namespace_probe"], "failed")
                self.assertIn("Permission denied", runtime.sandbox_guidance(report))
                self.assertIn("distribution's UMU package", runtime.sandbox_guidance(report))
                self.assertEqual(run.call_args.args[0], ["/usr/bin/bwrap", "--ro-bind", "/", "/", "--unshare-user", "/bin/true"])
    def test_namespace_success_diagnostic(self):
        from subprocess import CompletedProcess
        with tempfile.TemporaryDirectory() as tmp:
            manager = Manager(Path(tmp))
            with patch.object(runtime.shutil, "which", return_value="/usr/bin/bwrap"), \
                 patch.object(runtime.subprocess, "run", return_value=CompletedProcess([], 0, "", "")):
                self.assertEqual(runtime.sandbox_status(manager)["namespace_probe"], "passed")

    def test_restricted_host_requires_system_umu(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = Manager(Path(tmp))
            with patch.object(runtime.shutil, "which", return_value=None), \
                 patch.object(runtime, "sandbox_status", return_value={"apparmor_userns_restricted": True, "namespace_probe": "failed", "detail": "uid map: Permission denied"}):
                self.assertIn("distribution-supported UMU", runtime.managed_umu_blocker(manager))

    def test_system_umu_uses_distribution_policy(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = Manager(Path(tmp))
            with patch.object(runtime.shutil, "which", return_value="/usr/bin/umu-run"), \
                 patch.object(runtime, "sandbox_status") as probe:
                self.assertIsNone(runtime.managed_umu_blocker(manager))
                probe.assert_not_called()

    def test_unrestricted_host_allows_managed_umu(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = Manager(Path(tmp))
            with patch.object(runtime.shutil, "which", return_value=None), \
                 patch.object(runtime, "sandbox_status", return_value={"apparmor_userns_restricted": False, "namespace_probe": "passed"}):
                self.assertIsNone(runtime.managed_umu_blocker(manager))

    def test_runtime_command_global_options(self):
        self.assertEqual(runtime.runtime_command(["--proton", "/path with spaces", "--webview", "software", "install"]), "install")
        self.assertEqual(runtime.runtime_command(["--proton=/some/path", "open"]), "open")
        self.assertEqual(runtime.runtime_command(["--webview", "software", "status"]), "status")
        self.assertEqual(runtime.runtime_command([]), "gui")

if __name__ == "__main__":
    unittest.main()
