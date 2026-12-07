#!/usr/bin/env python3
"""Disposable, credential-free official launcher runtime probe under X11/Xvfb."""
import argparse
from contextlib import nullcontext
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import tempfile
import time
from launcher import Manager, WEBVIEW_INSTALLER_URL

def run_bounded(command, env, log, seconds, observe=None):
    with log.open("wb") as out:
        proc = subprocess.Popen(command, env=env, stdout=out, stderr=subprocess.STDOUT,
                                start_new_session=True)
        try:
            if observe is None:
                return proc.wait(timeout=seconds)
            deadline = time.monotonic() + seconds
            while proc.poll() is None and time.monotonic() < deadline:
                observe()
                time.sleep(1)
            if proc.poll() is not None:
                return proc.returncode
            raise subprocess.TimeoutExpired(command, seconds)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
            return 124

def windows():
    result = subprocess.run(["xdotool", "search", "--onlyvisible", "--name", ".*"],
                            capture_output=True, text=True, timeout=10)
    titles = []
    for wid in result.stdout.splitlines()[:100]:
        result = subprocess.run(["xdotool", "getwindowname", wid],
                                capture_output=True, text=True, timeout=5)
        title = result.stdout.strip()
        if title:
            titles.append(title[:200])
    return titles

def capture_installer(output, seen):
    for title in windows():
        if title in seen or not re.search(r"firestorm|webview|setup|install|error", title, re.I):
            continue
        seen.add(title)
        if len(seen) > 12:
            return
        if shutil.which("import"):
            try:
                subprocess.run(["import", "-window", "root", str(output / ("installer-%02d.png" % len(seen)))],
                               timeout=10, check=False)
            except (OSError, subprocess.TimeoutExpired):
                pass

def inspect_installer(installer, output):
    tool = shutil.which("7z") or shutil.which("7zz")
    if tool is None:
        return
    with (output / "installer-archive.txt").open("wb") as log:
        subprocess.run([tool, "l", "-slt", str(installer)], stdout=log,
                       stderr=subprocess.STDOUT, timeout=30, check=False)

def capture_launcher(output, report, before):
    # A title proves a visible window, not that its web content rendered.
    # Capture after settling so a human can inspect the unauthenticated UI.
    time.sleep(8)
    titles = sorted(set(windows()) - before)
    report["settled_window_titles"] = titles
    report["settled_launcher_window"] = launcher_window(titles)
    screenshot = output / "launcher-settled.png"
    if shutil.which("import"):
        try:
            result = subprocess.run(["import", "-window", "root", str(screenshot)],
                                    timeout=15, check=False)
            report["launcher_screenshot"] = result.returncode == 0 and screenshot.is_file()
        except (OSError, subprocess.TimeoutExpired):
            report["launcher_screenshot"] = False

def launcher_window(titles):
    return any(re.search(r"firestorm", title, re.I) and
               not re.search(r"setup|install|error|update", title, re.I)
               for title in titles)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", choices=["wine", "umu"], default="umu")
    parser.add_argument("--proton", default="GE-Proton")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--prepare-webview", action="store_true", help="Install Microsoft offline x64 runtime before Firestorm.")
    parser.add_argument("--install-mode", choices=["silent", "passive"], default="silent")
    args = parser.parse_args()
    if not os.environ.get("DISPLAY") or not shutil.which("xdotool"):
        parser.error("Run under a dedicated Xvfb display with xdotool installed.")
    runner = shutil.which("wine" if args.runtime == "wine" else "umu-run")
    if not runner:
        parser.error("Requested compatibility runner is unavailable.")
    args.output.mkdir(parents=True, exist_ok=True)
    report = {"runtime": args.runtime, "proton": args.proton if args.runtime == "umu" else None,
              "installer_exit": None, "launcher_detected": False,
              "visible_launcher_window": False, "authentication_tested": False,
              "self_update_tested": False, "game_tested": False,
              "stage": "initialization", "webview_versions": [], "launch_exit": None,
              "offline_webview_requested": args.prepare_webview, "offline_webview_exit": None,
              "install_mode": args.install_mode, "installer_windows": []}
    # UMU/Wine descendants can outlive their launcher process group and still
    # write registry/cache files. Never recursively delete a live probe prefix.
    # Disposable CI runners reclaim this isolated directory at VM teardown.
    # Local probe users can remove the printed directory after the session ends.
    workspace = (nullcontext(tempfile.mkdtemp(prefix="firestorm-probe-",
                                             dir=os.environ.get("RUNNER_TEMP") or None))
                 if args.runtime == "umu" else tempfile.TemporaryDirectory(prefix="firestorm-probe-"))
    with workspace as temp:
        if args.runtime == "umu":
            report["prefix_cleanup"] = "deferred_until_runner_teardown" if os.environ.get("GITHUB_ACTIONS") == "true" else "manual_after_session_exit"
            print("Isolated probe workspace retained: " + temp, flush=True)
        manager = Manager(Path(temp))
        manager.settings["proton"] = args.proton
        env = manager.environment(performance=False)
        if args.runtime == "wine":
            for key in ("GAMEID", "PROTONPATH", "PROTON_VERB"):
                env.pop(key, None)
            env["WINEDEBUG"] = "fixme-all"
        try:
            report["stage"] = "download"
            installer = manager.download(lambda msg: print(msg, flush=True))
            inspect_installer(installer, args.output)
            if args.prepare_webview:
                report["stage"] = "webview_download"
                offline = manager.download_exe(WEBVIEW_INSTALLER_URL,
                    "MicrosoftEdgeWebView2RuntimeInstallerX64.exe", lambda msg: print(msg, flush=True))
                report["stage"] = "webview_install"
                report["offline_webview_exit"] = run_bounded(
                    [runner, str(offline), "/silent", "/install"], env,
                    args.output / "webview-install.log", 420)
                report["webview_versions"] = manager.webview_inventory()
                if not report["webview_versions"]:
                    report["stage"] = "webview_not_detected"
                    return 1
            report["stage"] = "install"
            before = set(windows())
            observed = set(before)
            flag = "/P" if args.install_mode == "passive" else "/S"
            report["installer_exit"] = run_bounded(
                [runner, str(installer), flag], env, args.output / "install.log", 240,
                observe=lambda: capture_installer(args.output, observed))
            report["installer_windows"] = sorted(observed - before)
            report["stage"] = "discovery"
            report["webview_versions"] = manager.webview_inventory()
            exe = manager.launcher()
            report["launcher_detected"] = exe is not None
            if exe is None:
                report["stage"] = "installer_failed" if report["installer_exit"] else "launcher_not_detected"
                report["remaining_windows"] = windows()
                return 1
            if launcher_window(set(windows()) - before):
                report["visible_launcher_window"] = True
                report["stage"] = "installer_auto_launch"
                capture_launcher(args.output, report, before)
                return 0 if report["settled_launcher_window"] else 1
            report["stage"] = "launch"
            before = set(windows())
            with (args.output / "launch.log").open("wb") as log:
                proc = subprocess.Popen([runner, str(exe)], env=env, cwd=exe.parent,
                                        stdout=log, stderr=subprocess.STDOUT,
                                        start_new_session=True)
                try:
                    deadline = time.monotonic() + 90
                    while time.monotonic() < deadline:
                        titles = set(windows()) - before
                        if launcher_window(titles):
                            report["visible_launcher_window"] = True
                            capture_launcher(args.output, report, before)
                            break
                        if proc.poll() is not None and proc.returncode != 0:
                            break
                        time.sleep(2)
                    report["launch_exit"] = proc.poll()
                finally:
                    if proc.poll() is None:
                        os.killpg(proc.pid, signal.SIGTERM)
                        try:
                            proc.wait(timeout=10)
                        except subprocess.TimeoutExpired:
                            os.killpg(proc.pid, signal.SIGKILL)
                            proc.wait()
            report["stage"] = "window_detected" if report["visible_launcher_window"] else "window_not_detected"
            return 0 if report["visible_launcher_window"] and report.get("settled_launcher_window") else 1
        except Exception as exc:
            report["error"] = type(exc).__name__ + ": " + str(exc)
            return 1
        finally:
            if args.runtime == "wine" and shutil.which("wineserver"):
                try:
                    subprocess.run(["wineserver", "-k"], env=env, timeout=15, check=False)
                except (OSError, subprocess.TimeoutExpired) as exc:
                    report["cleanup_error"] = type(exc).__name__
            (args.output / "result.json").write_text(json.dumps(report, indent=2) + "\n")
            print(json.dumps(report, indent=2), flush=True)

if __name__ == "__main__":
    raise SystemExit(main())
