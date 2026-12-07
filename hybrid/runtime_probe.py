#!/usr/bin/env python3
"""Disposable, credential-free official launcher runtime probe under X11/Xvfb."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import tempfile
import time
from launcher import Manager

def run_bounded(command, env, log, seconds):
    with log.open("wb") as out:
        proc = subprocess.Popen(command, env=env, stdout=out, stderr=subprocess.STDOUT,
                                start_new_session=True)
        try:
            return proc.wait(timeout=seconds)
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

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", choices=["wine", "umu"], default="umu")
    parser.add_argument("--proton", default="GE-Proton")
    parser.add_argument("--output", type=Path, required=True)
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
              "self_update_tested": False, "game_tested": False}
    with tempfile.TemporaryDirectory(prefix="firestorm-probe-") as temp:
        manager = Manager(Path(temp))
        manager.settings["proton"] = args.proton
        env = manager.environment(performance=False)
        if args.runtime == "wine":
            for key in ("GAMEID", "PROTONPATH", "PROTON_VERB"):
                env.pop(key, None)
            env["WINEDEBUG"] = "-all"
        try:
            installer = manager.download(lambda msg: print(msg, flush=True))
            report["installer_exit"] = run_bounded([runner, str(installer), "/S"],
                                                  env, args.output / "install.log", 240)
            exe = manager.launcher()
            report["launcher_detected"] = exe is not None
            if exe is None:
                return 1
            before = set(windows())
            with (args.output / "launch.log").open("wb") as log:
                proc = subprocess.Popen([runner, str(exe)], env=env, cwd=exe.parent,
                                        stdout=log, stderr=subprocess.STDOUT,
                                        start_new_session=True)
                try:
                    deadline = time.monotonic() + 90
                    while time.monotonic() < deadline:
                        titles = set(windows()) - before
                        if any(re.search(r"firestorm", title, re.I) and
                               not re.search(r"setup|install|error|update", title, re.I)
                               for title in titles):
                            report["visible_launcher_window"] = True
                            break
                        if proc.poll() is not None and proc.returncode != 0:
                            break
                        time.sleep(2)
                finally:
                    if proc.poll() is None:
                        os.killpg(proc.pid, signal.SIGTERM)
                        try:
                            proc.wait(timeout=10)
                        except subprocess.TimeoutExpired:
                            os.killpg(proc.pid, signal.SIGKILL)
                            proc.wait()
            return 0 if report["visible_launcher_window"] else 1
        except Exception as exc:
            report["error"] = type(exc).__name__ + ": " + str(exc)
            return 1
        finally:
            if args.runtime == "wine" and shutil.which("wineserver"):
                subprocess.run(["wineserver", "-k"], env=env, timeout=15, check=False)
            (args.output / "result.json").write_text(json.dumps(report, indent=2) + "\n")
            print(json.dumps(report, indent=2), flush=True)

if __name__ == "__main__":
    raise SystemExit(main())
