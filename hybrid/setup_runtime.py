#!/usr/bin/env python3
"""User-local UMU bootstrap for the Firestorm wrapper."""
import argparse
import hashlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile

from launcher import Manager, HTTPSOnly, VERSION, dependency_guidance, distro_id

UMU_VERSION = "1.4.4"
URL = "https://github.com/Open-Wine-Components/umu-launcher/releases/download/1.4.4/umu-launcher-1.4.4-zipapp.tar"
SHA256 = "eb590691841f7fad3fc3ad8fd5db4ccb87849fe7948e62b28ece7a4ee48cc851"
SIZE = 430080

def read_zipapp(data):
    if len(data) != SIZE or hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("UMU archive size or SHA-256 mismatch.")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as tar:
        members = [m for m in tar if Path(m.name).name == "umu-run"]
        if len(members) != 1 or not members[0].isfile() or members[0].size > SIZE:
            raise ValueError("Expected one regular UMU zipapp.")
        with tar.extractfile(members[0]) as handle:
            binary = handle.read()
    # Only copy the expected payload, never extract any archive paths.
    with zipfile.ZipFile(io.BytesIO(binary)) as app:
        if "__main__.py" not in app.namelist():
            raise ValueError("UMU payload is not an executable Python zipapp.")
    return binary

def managed_bin(manager):
    return manager.root / "tools" / ("umu-" + UMU_VERSION) / "bin"

def runtime_env(manager):
    env = dict(os.environ)
    path = str(managed_bin(manager))
    # Prefer distribution-provided UMU. Only add the isolated fallback.
    env["PATH"] = env.get("PATH", os.defpath) + os.pathsep + path
    return env

def sandbox_status(manager):
    """Read-only host diagnostic: never change sysctl, AppArmor or privileges."""
    result = {"bubblewrap": shutil.which("bwrap", path=runtime_env(manager)["PATH"]),
              "apparmor_userns_restricted": None, "namespace_probe": "unavailable"}
    try:
        result["apparmor_userns_restricted"] = Path(
            "/proc/sys/kernel/apparmor_restrict_unprivileged_userns").read_text().strip() == "1"
    except OSError:
        pass
    if result["bubblewrap"]:
        try:
            probe = subprocess.run([result["bubblewrap"], "--ro-bind", "/", "/",
                                    "--unshare-user", "/bin/true"],
                                   env=runtime_env(manager), capture_output=True,
                                   text=True, timeout=10)
            result["namespace_probe"] = "passed" if probe.returncode == 0 else "failed"
            if probe.returncode:
                result["detail"] = probe.stderr.strip()[-1000:]
        except (OSError, subprocess.TimeoutExpired) as exc:
            result["namespace_probe"] = "failed"
            result["detail"] = str(exc)
    return result

def sandbox_guidance(info):
    if info["namespace_probe"] == "failed":
        return ("Linux user namespace probe failed. Prefer the distribution's UMU package "
                "and its supported Bubblewrap/AppArmor policy. Ask your system administrator "
                "to verify the distribution profile if required. Firestorm never disables "
                "AppArmor or container security. " + info.get("detail", ""))
    if info["namespace_probe"] == "unavailable":
        return "Host bubblewrap not detected; the compatibility runtime may require additional distro prerequisites."
    return "Host Bubblewrap namespace probe passed."

def managed_umu_blocker(manager):
    """A restricted host can run distro UMU through its supplied policy.
    Only block the standalone fallback when the read-only probe confirms
    the specific restriction, rather than treating every diagnostic as fatal.
    """
    path = shutil.which("umu-run", path=runtime_env(manager)["PATH"])
    if path and not Path(path).resolve().is_relative_to(managed_bin(manager).resolve()):
        return None
    info = sandbox_status(manager)
    if info["apparmor_userns_restricted"] and info["namespace_probe"] == "failed":
        return ("Standalone UMU cannot use this host's restricted user namespaces. "
                "Install the distribution-supported UMU package with its supplied "
                "Bubblewrap/AppArmor profile, then reopen Firestorm Linux. "
                "No system security settings have been changed. "
                + info.get("detail", ""))
    return None

def install_umu(manager, emit=print):
    with manager.locked():
        if shutil.which("umu-run", path=runtime_env(manager)["PATH"]):
            emit("UMU is already available.")
            return
        req = urllib.request.Request(URL, headers={"User-Agent": "FirestormHybrid/" + VERSION})
        with urllib.request.build_opener(HTTPSOnly()).open(req, timeout=60) as response:
            payload = response.read(SIZE + 1)
        binary = read_zipapp(payload)
        directory = managed_bin(manager)
        directory.mkdir(parents=True, mode=0o700, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".umu-", dir=directory) as temp:
            stage = Path(temp) / "umu-run"
            # Rebuild ZIP offsets for the new interpreter header. Copying the
            # compressed bytes after changing the header can break zipimport.
            interpreter = os.fsencode(sys.executable)
            if b"\n" in interpreter or b" " in interpreter:
                raise RuntimeError("Python interpreter path cannot be used in a shebang.")
            with stage.open("wb") as dest:
                dest.write(b"#!" + interpreter + b"\n")
                with zipfile.ZipFile(io.BytesIO(binary)) as original, zipfile.ZipFile(dest, "w") as rebuilt:
                    for entry in original.infolist():
                        rebuilt.writestr(entry, original.read(entry))
            stage.chmod(0o755)
            result = subprocess.run([str(stage), "--version"], env=runtime_env(manager),
                                    capture_output=True, text=True, timeout=30)
            if result.returncode != 0:
                raise RuntimeError("UMU version check failed: " + result.stderr[-1000:])
            os.replace(stage, directory / "umu-run")
        emit("Verified user-local UMU " + UMU_VERSION + " installed.")

def runtime_command(arguments):
    # Global launcher options may precede the subcommand.
    value_options = {"--proton", "--webview", "--gamemode", "--mangohud", "--gamescope", "--resolution"}
    it = iter(arguments)
    for arg in it:
        if arg in value_options:
            next(it, None)
        elif arg.split("=", 1)[0] in value_options and "=" in arg:
            continue
        elif not arg.startswith("-"):
            return arg
    return "gui"

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["install-umu", "doctor", "start"])
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    try:
        manager = Manager()
        if args.command == "install-umu":
            install_umu(manager)
        elif args.command == "doctor":
            print("UMU:", shutil.which("umu-run", path=runtime_env(manager)["PATH"]) or "not found")
            print(dependency_guidance(distro_id()))
            print(sandbox_guidance(sandbox_status(manager)))
        else:
            # Normal desktop launch checks the selected fallback before offering
            # downloads, including when an old managed copy is already present.
            if runtime_command(args.arguments) in ("gui", "quick-launch", "controlled-launch") and not any(a in ("-h", "--help") for a in args.arguments):
                blocker = managed_umu_blocker(manager)
                missing = not shutil.which("umu-run", path=runtime_env(manager)["PATH"])
                if blocker or missing:
                    import tkinter as tk
                    from tkinter import messagebox
                    root = tk.Tk()
                    root.withdraw()
                    try:
                        if blocker:
                            messagebox.showwarning("System UMU required", blocker, parent=root)
                            return 1
                        if messagebox.askyesno("Firestorm runtime setup", "UMU is missing. Download the pinned official UMU 1.4.4 standalone launcher into Firestorm's user-local data directory? No administrator access is required.", parent=root):
                            try:
                                install_umu(manager)
                            except Exception as exc:
                                messagebox.showerror("UMU setup failed", str(exc), parent=root)
                    finally:
                        root.destroy()
            if runtime_command(args.arguments) in ("install", "open", "launch", "safe-launch", "prepare-webview", "repair", "direct-game-comparison") and not any(a in ("-h", "--help") for a in args.arguments):
                blocker = managed_umu_blocker(manager)
                if blocker:
                    raise RuntimeError(blocker)
                info = sandbox_status(manager)
                if info["namespace_probe"] != "passed":
                    print(sandbox_guidance(info), file=sys.stderr)
            launcher = Path(__file__).resolve().with_name("launcher.py")
            os.execve(sys.executable, [sys.executable, str(launcher), *(args.arguments or ["gui"])],
                      runtime_env(manager))
        return 0
    except Exception as exc:
        print("Runtime setup failed: " + str(exc), file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
