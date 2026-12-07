import tempfile
import io
import json
import tarfile
import unittest
from pathlib import Path
from unittest.mock import patch
from launcher import Manager, check_pe, gpu_inventory, distro_id, find_update, version_key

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
    def test_scan_game_and_skip_symlink(self):
        library = self.manager.root / "library"
        game = library / "Firestorm"
        game.mkdir(parents=True)
        fake_pe(game / "Wow.exe")
        (library / "alias").symlink_to(game)
        self.assertEqual(self.manager.discover_games([library]), [str(game)])
    def test_link_existing_game(self):
        game = self.manager.root / "existing"
        game.mkdir()
        fake_pe(game / "Wow.exe")
        (self.manager.prefix / "drive_c").mkdir(parents=True)
        dos = self.manager.prefix / "dosdevices"
        dos.mkdir()
        (dos / "f:").symlink_to(self.manager.root / "missing")
        self.assertEqual(self.manager.link_game(game), "G:\\")
        self.assertEqual(self.manager.link_game(game), "G:\\")
        self.assertEqual((dos / "g:").resolve(), game)
        self.assertTrue((game / "Wow.exe").exists())
    def test_link_requires_initialised_prefix(self):
        game = self.manager.root / "existing"
        game.mkdir()
        fake_pe(game / "Wow.exe")
        with self.assertRaises(RuntimeError):
            self.manager.link_game(game)
    def test_shortcut(self):
        with patch.dict("os.environ", {"XDG_DATA_HOME": str(self.manager.root)}):
            target = self.manager.create_shortcut()
        self.assertIn("[Desktop Entry]\n", target.read_text())
        self.assertIn("Exec=", target.read_text())
    def test_gamemode_command(self):
        path = self.manager.root / "installer.exe"
        fake_pe(path)
        self.manager.settings["gamemode"] = "on"
        with patch("shutil.which", side_effect=lambda name: "/usr/bin/" + name), patch("subprocess.run") as run:
            run.return_value.returncode = 0
            self.manager.run(path, lambda _: None)
            self.assertEqual(run.call_args.args[0], ["/usr/bin/gamemoderun", "/usr/bin/umu-run", str(path)])
    def test_gpu_inventory(self):
        root = self.manager.root / "drm"
        device = root / "card0/device"
        device.mkdir(parents=True)
        (device / "vendor").write_text("0x1002\n")
        (device / "device").write_text("0x744c\n")
        self.assertEqual(gpu_inventory(root)[0]["vendor"], "AMD")
    def test_performance_wrappers(self):
        path = self.manager.root / "launcher.exe"
        fake_pe(path)
        self.manager.settings.update(gamemode="on", mangohud="on", gamescope="on", resolution="3840x2160")
        with patch("shutil.which", side_effect=lambda n: "/usr/bin/" + n), patch("subprocess.run") as run:
            run.return_value.returncode = 0
            self.manager.run(path, lambda _: None)
            self.assertEqual(run.call_args.args[0], ["/usr/bin/gamescope", "-w", "3840", "-h", "2160", "--", "/usr/bin/mangohud", "/usr/bin/gamemoderun", "/usr/bin/umu-run", str(path)])
            self.manager.run(path, lambda _: None, performance=False)
            self.assertEqual(run.call_args.args[0], ["/usr/bin/umu-run", str(path)])
            self.assertNotIn("MANGOHUD", run.call_args.kwargs["env"])
    def test_invalid_resolution(self):
        for bad in ("bad", "0x0", "8000x6000"):
            self.manager.settings["resolution"] = bad
            with self.assertRaises(ValueError):
                self.manager.resolution()
    def test_distro_parser(self):
        path = self.manager.root / "os-release"
        path.write_text('NAME="CachyOS"\nID=cachyos\n')
        self.assertEqual(distro_id(path), "cachyos")
    def test_missing_optional_wrapper(self):
        path = self.manager.root / "launcher.exe"
        fake_pe(path)
        self.manager.settings["gamescope"] = "on"
        with patch("shutil.which", side_effect=lambda n: "/usr/bin/umu-run" if n == "umu-run" else None):
            with self.assertRaises(RuntimeError):
                self.manager.run(path, lambda _: None)
    def test_safe_launch_restores_preferences(self):
        path = self.manager.prefix / "drive_c" / "Launcher.exe"
        path.parent.mkdir(parents=True)
        fake_pe(path)
        self.manager.select_launcher(path)
        self.manager.settings.update(webview="debug", gamemode="on", gamescope="on")
        self.manager.save()
        before = self.manager.config.read_bytes()
        with patch.object(self.manager, "run", side_effect=RuntimeError("failed")) as run:
            with self.assertRaises(RuntimeError):
                self.manager.launch_safe()
            self.assertFalse(run.call_args.kwargs["performance"])
        self.assertEqual(self.manager.settings["webview"], "debug")
        self.assertEqual(self.manager.settings["gamemode"], "on")
        self.assertEqual(self.manager.config.read_bytes(), before)
    def test_export_diagnostics_omits_paths_and_raw_logs(self):
        self.manager.settings["proton"] = "/private/custom/Proton"
        (self.manager.logdir / "secret.log").write_text("private-token")
        report = self.manager.export_diagnostics()
        content = report.read_text()
        self.assertNotIn("private-token", content)
        self.assertNotIn("/private/custom/Proton", content)
        self.assertNotIn(str(self.manager.root), content)
        self.assertEqual(report.stat().st_mode & 0o777, 0o600)
    def test_version_ordering(self):
        self.assertLess(version_key("2.0.0-alpha.9"), version_key("2.0.0-alpha.10"))
        self.assertLess(version_key("2.0.0-rc.1"), version_key("v2.0.0"))
        self.assertIsNone(version_key("v2.0.0/invalid"))
    def test_update_filtering(self):
        def release(tag, preview=False, draft=False, package=True):
            name = "firestorm-hybrid-" + tag.removeprefix("v") + ".tar.gz"
            return {"tag_name": tag, "prerelease": preview, "draft": draft,
                    "assets": [{"name": name}, {"name": name + ".sha256"}] if package else []}
        releases = [release("v1.0.1"), release("v2.0.0-alpha.10", True),
                    release("v2.0.0", package=False), release("v3.0.0", draft=True)]
        self.assertIsNone(find_update(releases, "2.0.0-alpha.6"))
        self.assertEqual(find_update(releases, "2.0.0-alpha.6", preview=True)["version"], "v2.0.0-alpha.10")
        releases.append(release("v2.0.0"))
        self.assertEqual(find_update(releases, "2.0.0-alpha.6")["version"], "v2.0.0")
    def test_webview_inventory(self):
        root = self.manager.prefix / "drive_c/Program Files (x86)/Microsoft/EdgeWebView/Application"
        for version in ("158.0.1.2", "99.0.1.2", "not-version"):
            folder = root / version
            folder.mkdir(parents=True)
            fake_pe(folder / "msedgewebview2.exe")
        self.assertEqual(self.manager.webview_inventory(), ["99.0.1.2", "158.0.1.2"])
    def test_recommended_runner(self):
        with patch.object(self.manager, "installed_runners", return_value=["/tools/GE-Proton11-1", "/tools/GE-Proton11-17"]):
            self.assertEqual(self.manager.recommended_runner(), "/tools/GE-Proton11-17")
    def test_window_classifier(self):
        from runtime_probe import launcher_window
        self.assertFalse(launcher_window(["Firestorm Setup", "Firestorm Error"]))
        self.assertTrue(launcher_window(["Firestorm Launcher"]))
    def test_offline_webview_preparation(self):
        installer = self.manager.root / "MicrosoftEdgeWebView2RuntimeInstallerX64.exe"
        fake_pe(installer)
        with patch.object(self.manager, "runner", return_value="/usr/bin/umu-run"), \
             patch("platform.machine", return_value="x86_64"), \
             patch.object(self.manager, "webview_inventory", side_effect=[[], ["158.0.1.2"]]), \
             patch.object(self.manager, "download_exe", return_value=installer), \
             patch.object(self.manager, "run_command") as run:
            self.manager.prepare_webview(lambda _: None)
            self.assertEqual(run.call_args.args[0], [str(installer), "/silent", "/install"])
    def test_offline_webview_already_present(self):
        with patch.object(self.manager, "runner", return_value="/usr/bin/umu-run"), \
             patch.object(self.manager, "webview_inventory", return_value=["158.0.1.2"]), \
             patch.object(self.manager, "download_exe") as download:
            self.manager.prepare_webview(lambda _: None)
            download.assert_not_called()
    def test_reject_unapproved_installer_source(self):
        with self.assertRaises(ValueError):
            self.manager.download_exe("https://example.org/test.exe", "FirestormLauncherSetup.exe")
    def test_recommended_arch_suffix(self):
        with patch.object(self.manager, "installed_runners", return_value=["/tools/GE-Proton11-17-x86_64"]):
            self.assertEqual(self.manager.recommended_runner(), "/tools/GE-Proton11-17-x86_64")
    def test_tauri_per_user_discovery(self):
        path = self.manager.prefix / "drive_c/users/steamuser/AppData/Local/Firestorm Tauri/Firestorm Launcher.exe"
        path.parent.mkdir(parents=True)
        fake_pe(path)
        self.assertEqual(self.manager.launcher(), path)
    def test_passive_install(self):
        installer = self.manager.root / "setup.exe"
        fake_pe(installer)
        with patch.object(self.manager, "runner", return_value="/usr/bin/umu-run"), \
             patch.object(self.manager, "run_command") as run:
            with patch.object(self.manager, "launcher", return_value=installer):
                self.manager.install(installer, lambda _: None, passive=True, prepare=False)
            self.assertEqual(run.call_args.args[0], [str(installer), "/P"])
    def test_prepared_install_sequence(self):
        installer = self.manager.root / "setup.exe"
        fake_pe(installer)
        calls = []
        with patch.object(self.manager, "runner", return_value="/usr/bin/umu-run"), \
             patch.object(self.manager, "recommended_runner", return_value="/tools/GE-Proton11-17-x86_64"), \
             patch.object(self.manager, "_prepare_webview_locked", side_effect=lambda emit: calls.append("webview")), \
             patch.object(self.manager, "run_command", side_effect=lambda *a: calls.append(a[0])), \
             patch.object(self.manager, "launcher", return_value=installer):
            self.manager.install(installer, lambda _: None, silent=True)
        self.assertEqual(calls, ["webview", [str(installer), "/S"]])
        self.assertEqual(self.manager.settings["proton"], "/tools/GE-Proton11-17-x86_64")
    def test_install_stops_if_preparation_fails(self):
        with patch.object(self.manager, "runner", return_value="/usr/bin/umu-run"), \
             patch.object(self.manager, "recommended_runner", return_value=None), \
             patch.object(self.manager, "_prepare_webview_locked", side_effect=RuntimeError("failed")), \
             patch.object(self.manager, "download") as download:
            with self.assertRaises(RuntimeError):
                self.manager.install(emit=lambda _: None, acquire=False)
            download.assert_not_called()
    def test_extract_verified_runner_shape(self):
        from launcher import GE_ARCHIVE_ROOT, extract_proton
        archive = self.manager.root / "runner.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            entry = tarfile.TarInfo(GE_ARCHIVE_ROOT + "/proton")
            data = b"#!/bin/sh\n"
            entry.size = len(data)
            entry.mode = 0o755
            tar.addfile(entry, io.BytesIO(data))
        stage = self.manager.root / "stage"
        stage.mkdir()
        self.assertTrue((extract_proton(archive, stage) / "proton").is_file())
    def test_reject_archive_traversal(self):
        from launcher import GE_ARCHIVE_ROOT, extract_proton
        archive = self.manager.root / "runner.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            entry = tarfile.TarInfo(GE_ARCHIVE_ROOT + "/../../escape")
            tar.addfile(entry)
        stage = self.manager.root / "stage"
        stage.mkdir()
        with self.assertRaises(ValueError):
            extract_proton(archive, stage)
    def test_reject_archive_external_symlink(self):
        from launcher import GE_ARCHIVE_ROOT, extract_proton
        archive = self.manager.root / "runner.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            entry = tarfile.TarInfo(GE_ARCHIVE_ROOT + "/escape")
            entry.type = tarfile.SYMTYPE
            entry.linkname = "/etc/passwd"
            tar.addfile(entry)
        stage = self.manager.root / "stage"
        stage.mkdir()
        with self.assertRaises(tarfile.FilterError):
            extract_proton(archive, stage)
    def test_acquire_reuses_runner(self):
        with patch.object(self.manager, "recommended_runner", return_value="/tools/GE-Proton11-17"):
            self.assertEqual(self.manager.acquire_recommended(lambda _: None), "/tools/GE-Proton11-17")
        self.assertEqual(self.manager.settings["proton"], "/tools/GE-Proton11-17")
    def test_existing_launcher_install_is_idempotent(self):
        exe = self.manager.prefix / "drive_c/Program Files/Firestorm Launcher/FirestormLauncher.exe"
        exe.parent.mkdir(parents=True)
        fake_pe(exe)
        with patch.object(self.manager, "runner", return_value="/usr/bin/umu-run"), \
             patch.object(self.manager, "_prepare_webview_locked") as prepare, \
             patch.object(self.manager, "download") as download:
            self.manager.install(emit=lambda _: None)
            prepare.assert_called_once()
            download.assert_not_called()

    def test_invalid_known_launcher_is_not_accepted(self):
        exe = self.manager.prefix / "drive_c/Program Files/Firestorm Launcher/FirestormLauncher.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"broken")
        self.manager.settings["launcher"] = str(exe)
        self.assertIsNone(self.manager.launcher())

    def test_namespace_failure_reports_actionable_error(self):
        from subprocess import CompletedProcess
        def fail(command, **kwargs):
            kwargs["stdout"].write("pressure-vessel-wrap: bwrap: setting up uid map: Permission denied\n")
            return CompletedProcess(command, 1)
        with patch.object(self.manager, "runner", return_value="/usr/bin/umu-run"), \
             patch("launcher.subprocess.run", side_effect=fail):
            with self.assertRaisesRegex(RuntimeError, "Linux container namespace setup failed"):
                self.manager.run_command(["test.exe"], self.manager.root, lambda _: None)

    def test_fresh_software_profile_and_display_preservation(self):
        self.assertEqual(self.manager.settings["webview"], "software")
        with patch.dict("os.environ", {"DISPLAY": ":1", "WAYLAND_DISPLAY": "wayland-0", "PROTON_USE_WINED3D": "1"}):
            env = self.manager.environment()
            self.assertEqual(env["WAYLAND_DISPLAY"], "wayland-0")
            self.assertEqual(env["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"], "--disable-gpu")
            self.assertNotIn("PROTON_USE_WINED3D", env)

    def test_x11_and_opengl_recovery_isolation(self):
        with patch.dict("os.environ", {"DISPLAY": ":1", "WAYLAND_DISPLAY": "wayland-0", "PROTON_ENABLE_WAYLAND": "1"}):
            self.manager.settings["webview"] = "x11"
            env = self.manager.environment()
            self.assertNotIn("WAYLAND_DISPLAY", env)
            self.assertNotIn("PROTON_ENABLE_WAYLAND", env)
            self.assertEqual(env["DISPLAY"], ":1")
            self.assertEqual(env["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"], "--disable-gpu")
            self.manager.settings["webview"] = "opengl"
            self.assertEqual(self.manager.environment()["PROTON_USE_WINED3D"], "1")

    def test_open_official_uses_install_only_when_missing(self):
        with patch.object(self.manager, "launcher", return_value=None), \
             patch.object(self.manager, "install") as install, \
             patch.object(self.manager, "launch") as launch:
            self.manager.open_official()
            install.assert_called_once()
            self.assertTrue(install.call_args.kwargs["silent"])
            launch.assert_called_once()
        with patch.object(self.manager, "launcher", return_value=Path("/installed.exe")), \
             patch.object(self.manager, "install") as install, \
             patch.object(self.manager, "launch") as launch:
            self.manager.open_official()
            install.assert_not_called()
            launch.assert_called_once()

    def test_existing_profile_is_preserved(self):
        self.manager.settings.update(webview="software", proton="/custom/GE-Proton11-17")
        self.manager.save()
        loaded = Manager(self.manager.root)
        self.assertEqual(loaded.settings["webview"], "software")
        self.assertEqual(loaded.settings["proton"], "/custom/GE-Proton11-17")

    def test_stop_idle_session_is_noop(self):
        with patch("launcher.os.killpg") as kill:
            self.assertFalse(self.manager.request_session_stop())
            kill.assert_not_called()

    def test_owned_session_stop_real_child(self):
        import sys
        import threading
        import time
        import subprocess
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"],
                                 start_new_session=True)
        errors = []
        def run():
            try:
                with (self.manager.logdir / "session-test.log").open("w") as log:
                    self.manager._run_interactive(
                        [sys.executable, "-c", "import time; time.sleep(30)"],
                        self.manager.environment(), self.manager.root, log)
            except RuntimeError as exc:
                errors.append(str(exc))
        worker = threading.Thread(target=run)
        worker.start()
        try:
            deadline = time.monotonic() + 5
            while not self.manager.session_active() and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertTrue(self.manager.session_active())
            self.assertTrue(self.manager.request_session_stop())
            worker.join(timeout=15)
            self.assertFalse(worker.is_alive())
            self.assertFalse(self.manager.session_active())
            self.assertEqual(len(errors), 1)
            self.assertIn("Managed session stopped", errors[0])
            self.assertIsNone(other.poll())
        finally:
            self.manager.request_session_stop()
            worker.join(timeout=15)
            other.terminate()
            other.wait(timeout=5)

    def test_interactive_session_normal_exit(self):
        import sys
        with (self.manager.logdir / "normal-session.log").open("w") as log:
            result = self.manager._run_interactive(
                [sys.executable, "-c", "print('ok')"], self.manager.environment(),
                self.manager.root, log)
        self.assertEqual(result.returncode, 0)
        self.assertFalse(self.manager.session_active())
        self.assertIn("ok", (self.manager.logdir / "normal-session.log").read_text())

    def test_steam_native_entry_quotes_paths_and_preserves_library(self):
        import subprocess
        import sys
        app = self.manager.root / "app with 'quotes'"
        app.mkdir()
        bootstrap = app / "setup_runtime.py"
        bootstrap.write_text("import sys, json; print(json.dumps(sys.argv[1:]))\n")
        steam = self.manager.root / "Steam/userdata/1/config"
        steam.mkdir(parents=True)
        shortcuts = steam / "shortcuts.vdf"
        shortcuts.write_bytes(b"existing steam library")
        with patch.dict("os.environ", {"XDG_DATA_HOME": str(self.manager.root)}), \
             patch("launcher.__file__", str(app / "launcher.py")):
            entry = self.manager.steam_entry()
            self.assertEqual(entry, self.manager.root / "firestorm-hybrid-app/firestorm-play")
            self.assertTrue(entry.stat().st_mode & 0o111)
            result = subprocess.run([str(entry), "--help"], capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(result.stdout), ["start", "quick-launch", "--help"])
            self.assertEqual(self.manager.steam_entry(), entry)
        self.assertEqual(shortcuts.read_bytes(), b"existing steam library")
        self.assertFalse(self.manager.prefix.exists())

    def test_steam_entry_requires_installed_bootstrap(self):
        with patch("launcher.__file__", str(self.manager.root / "launcher.py")):
            with self.assertRaisesRegex(RuntimeError, "full Firestorm"):
                self.manager.steam_entry()

    def test_quick_launch_success_never_opens_settings(self):
        from launcher import quick_launch
        with patch.object(self.manager, "launcher", return_value=Path("/installed.exe")), \
             patch.object(self.manager, "launch") as launch, patch("launcher.gui") as ui:
            quick_launch(self.manager, settings_ui=ui)
            launch.assert_called_once()
            ui.assert_not_called()

    def test_quick_launch_first_run_is_explicit(self):
        from launcher import quick_launch
        with patch.object(self.manager, "launcher", return_value=None), \
             patch.object(self.manager, "launch") as launch, patch("launcher.gui") as ui:
            quick_launch(self.manager, settings_ui=ui)
            launch.assert_not_called()
            ui.assert_called_once_with(self.manager, first_run=True)

    def test_quick_launch_failure_opens_recovery(self):
        from launcher import quick_launch
        with patch.object(self.manager, "launcher", return_value=Path("/installed.exe")), \
             patch.object(self.manager, "launch", side_effect=RuntimeError("test failure")), \
             patch("launcher.gui") as ui:
            quick_launch(self.manager, emit=lambda _: None, settings_ui=ui)
            ui.assert_called_once_with(self.manager, initial_message="Launch failed: test failure")

if __name__ == "__main__":
    unittest.main()
