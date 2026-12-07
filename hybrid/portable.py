#!/usr/bin/env python3
"""Single-file Firestorm installer; the host must provide Python and Tk."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

from launcher import VERSION, version_key
from update import MAX_PACKAGE, parse_checksum, source_version, unpack

def install_bundle(bundle, emit=print):
    if os.getuid() == 0:
        raise RuntimeError("Install as your normal user, not root.")
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    app = data / "firestorm-hybrid-app"
    current = app / "launcher.py"
    mode = ["--fresh"]
    if current.is_file():
        installed = source_version(current)
        if version_key(installed) is None:
            raise ValueError("Cannot identify installed version; use the regular installer for recovery.")
        if version_key(installed) >= version_key(VERSION):
            emit("Installed wrapper is already this version or newer; leaving it unchanged.")
            return app
        mode = ["--update", hashlib.sha256(current.read_bytes()).hexdigest()]
    name = "firestorm-hybrid-" + VERSION + ".tar.gz"
    with zipfile.ZipFile(bundle) as archive:
        for filename, limit in ((name, MAX_PACKAGE), (name + ".sha256", 4096)):
            if archive.getinfo(filename).file_size > limit:
                raise ValueError("Embedded package exceeds size limit.")
        payload = archive.read(name)
        expected = parse_checksum(archive.read(name + ".sha256"), name)
    if hashlib.sha256(payload).hexdigest() != expected:
        raise ValueError("Embedded package checksum mismatch.")
    with tempfile.TemporaryDirectory(prefix="firestorm-single-file-") as tmp:
        root = Path(tmp)
        package = root / name
        package.write_bytes(payload)
        stage = root / "payload"
        stage.mkdir(mode=0o700)
        unpack(package, stage, VERSION)
        subprocess.run(["sh", str(stage / "install.sh"), *mode], check=True)
    emit("Installed Firestorm Linux " + VERSION)
    return app

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--install", action="store_true", help="Install or upgrade the wrapper without opening it.")
    actions.add_argument("--version", action="store_true")
    args = parser.parse_args()
    if args.version:
        print(VERSION)
        return 0
    try:
        if args.install:
            install_bundle(Path(sys.argv[0]).resolve())
            return 0
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        try:
            if not messagebox.askyesno("Firestorm Linux " + VERSION,
                "Install or update the Linux wrapper and open Firestorm? Existing game files and the Windows prefix are preserved.", parent=root):
                return 0
            try:
                app = install_bundle(Path(sys.argv[0]).resolve())
            except Exception as exc:
                messagebox.showerror("Installation failed", str(exc), parent=root)
                return 1
        finally:
            root.destroy()
        os.execv(sys.executable, [sys.executable, str(app / "setup_runtime.py"), "start", "quick-launch"])
    except Exception as exc:
        print("Firestorm installer: " + str(exc), file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
