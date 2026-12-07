#!/usr/bin/env python3
"""Test the installed distribution through its real public setup and launch commands.

Run only in a disposable CI user environment and Xvfb display. No account credentials.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time

from runtime_probe import windows, launcher_window, capture_launcher

def stop(proc):
    if proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
    except ProcessLookupError:
        proc.wait()

def command(args, log, timeout):
    with log.open("wb") as handle:
        proc = subprocess.Popen(args, stdout=handle, stderr=subprocess.STDOUT,
                                start_new_session=True)
        try:
            return proc.wait(timeout=timeout)
        finally:
            stop(proc)

def launch_once(args, output, report):
    output.mkdir()
    before = set(windows())
    with (output / "launch.log").open("wb") as log:
        proc = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT,
                                start_new_session=True)
        try:
            deadline = time.monotonic() + 120
            while time.monotonic() < deadline:
                if launcher_window(set(windows()) - before):
                    report["visible_launcher_window"] = True
                    capture_launcher(output, report, before)
                    if not report.get("settled_launcher_window", False):
                        return False
                    # Observe only; do not submit credentials or interact with verification.
                    time.sleep(30)
                    report["later_window_titles"] = sorted(set(windows()) - before)
                    report["later_window_visible"] = launcher_window(report["later_window_titles"])
                    if shutil.which("import"):
                        capture = subprocess.run(["import", "-window", "root", str(output / "launcher-after-30s.png")],
                                                 timeout=15, check=False)
                        report["later_screenshot"] = capture.returncode == 0
                    return report["later_window_visible"]
                if proc.poll() is not None:
                    report["exit"] = proc.returncode
                    return False
                time.sleep(2)
            report["timeout"] = True
            return False
        finally:
            stop(proc)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--umu-source", choices=["managed", "system"], default="managed")
    args = parser.parse_args()
    if os.environ.get("GITHUB_ACTIONS") != "true" or not os.environ.get("DISPLAY") or not os.environ.get("XDG_DATA_HOME"):
        parser.error("Requires isolated GitHub Actions user, XDG_DATA_HOME and Xvfb display.")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    data = Path(os.environ["XDG_DATA_HOME"])
    app = data / "firestorm-hybrid-app"
    if not (app / "setup_runtime.py").is_file():
        parser.error("Install the packaged wrapper first.")
    bootstrap = [sys.executable, str(app / "setup_runtime.py")]
    report = {"stage": "bootstrap", "umu_source": args.umu_source, "umu_exit": None, "install_exit": None,
              "webview_versions": [], "launcher_detected": False, "launch": {},
              "authentication_tested": False, "self_update_tested": False,
              "game_tested": False}
    try:
        report["umu_exit"] = command(bootstrap + ["install-umu"], output / "umu.log", 120)
        if report["umu_exit"]:
            return 1
        report["stage"] = "host_diagnostics"
        command(bootstrap + ["doctor"], output / "doctor.log", 30)
        report["stage"] = "install"
        report["install_exit"] = command(bootstrap + ["start", "install"], output / "install.log", 1000)
        if report["install_exit"]:
            details = (output / "install.log").read_text(errors="replace")
            print(details[-4000:], flush=True)
            # The standalone fallback must respect the host's namespace policy.
            # This is an observed supported refusal, not a successful launch.
            if (args.umu_source == "managed"
                    and "Standalone UMU cannot use this host's restricted user namespaces." in details
                    and "No system security settings have been changed." in details):
                report["stage"] = "host_policy_blocked"
                report["runtime_tested"] = False
                report["host_policy_refusal_verified"] = True
                return 77
            return 1
        report["stage"] = "status"
        status = subprocess.run(bootstrap + ["start", "status"], capture_output=True,
                                text=True, timeout=30, check=True)
        info = json.loads(status.stdout)
        report["webview_versions"] = info["webview_versions"]
        report["launcher_detected"] = bool(info["launcher"])
        report["managed_proton"] = str(info["proton"]).startswith(str(data / "firestorm-hybrid/runners"))
        report["managed_umu"] = str(info["umu"]).startswith(str(data / "firestorm-hybrid/tools"))
        report["umu_path"] = info["umu"]
        expected_umu = report["managed_umu"] if args.umu_source == "managed" else bool(info["umu"]) and not report["managed_umu"]
        if not all((report["launcher_detected"], report["webview_versions"],
                    report["managed_proton"], expected_umu)):
            return 1
        report["stage"] = "launch"
        if not launch_once(bootstrap + ["start", "launch"], output / "launcher", report["launch"]):
            return 1
        report["stage"] = "settled_window"
        return 0
    except Exception as exc:
        report["error"] = type(exc).__name__ + ": " + str(exc)
        return 1
    finally:
        # Only credential-free CI logs, never files from a personal prefix.
        logs = data / "firestorm-hybrid/logs"
        if logs.is_dir():
            target = output / "managed-logs"
            target.mkdir(exist_ok=True)
            for log in logs.glob("*.log"):
                if log.is_file() and log.stat().st_size <= 16 * 1024**2:
                    shutil.copyfile(log, target / log.name)
        (output / "result.json").write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report, indent=2), flush=True)

if __name__ == "__main__":
    raise SystemExit(main())
