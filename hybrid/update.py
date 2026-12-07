#!/usr/bin/env python3
"""Explicit, verified updates of the Linux wrapper; no game or prefix changes."""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

from launcher import Manager, VERSION, HTTPSOnly, version_key

BASE = "https://github.com/szentigrad3/firestorm-native-linux-launcher/releases/download/"
MAX_PACKAGE = 16 * 1024 * 1024
FILES = {"launcher.py", "install.sh", "update.py", "setup_runtime.py", "README.md", "LICENSE"}

def fetch(url, limit):
    request = urllib.request.Request(url, headers={"User-Agent": "FirestormHybrid/" + VERSION})
    with urllib.request.build_opener(HTTPSOnly()).open(request, timeout=60) as response:
        result = response.read(limit + 1)
    if len(result) > limit:
        raise ValueError("Release asset exceeds download limit.")
    return result

def parse_checksum(data, name):
    match = re.fullmatch(r"([a-fA-F0-9]{64}) [ *]" + re.escape(name) + r"\s*", data.decode("ascii"))
    if not match:
        raise ValueError("Malformed or mismatched package checksum.")
    return match.group(1).lower()

def source_version(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "VERSION" for t in node.targets):
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                return node.value.value
    raise ValueError("No literal wrapper version found.")

def unpack(archive, target, version):
    root = "firestorm-hybrid-" + version
    seen = set()
    total = 0
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar:
            parts = member.name.split("/")
            if len(parts) != 2 or parts[0] != root or parts[1] not in FILES or not member.isfile():
                raise ValueError("Unexpected package member: " + member.name)
            name = parts[1]
            if name in seen or member.size > 4 * 1024 * 1024:
                raise ValueError("Duplicate or oversized package member.")
            total += member.size
            if total > MAX_PACKAGE:
                raise ValueError("Unpacked package exceeds limit.")
            seen.add(name)
            with tar.extractfile(member) as source, (target / name).open("xb") as dest:
                data = source.read(member.size + 1)
                if len(data) != member.size:
                    raise ValueError("Truncated package member.")
                dest.write(data)
    if seen != FILES:
        raise ValueError("Incomplete update package.")
    if source_version(target / "launcher.py") != version:
        raise ValueError("Release tag and wrapper version differ.")
    ast.parse((target / "update.py").read_text(encoding="utf-8"))
    ast.parse((target / "setup_runtime.py").read_text(encoding="utf-8"))

def apply_update(manager, release, emit=print):
    # Only an installed per-user copy can be updated; never a Git checkout.
    app = (Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "firestorm-hybrid-app").resolve()
    current = app / "launcher.py"
    if Path(__file__).resolve().parent != app or not current.is_file():
        raise RuntimeError("Install the wrapper first. Update only its installed copy.")
    tag = release["version"]
    version = tag.removeprefix("v")
    name = "firestorm-hybrid-" + version + ".tar.gz"
    if version_key(tag) is None or version_key(version) <= version_key(source_version(current)) or release["asset"] != name:
        raise ValueError("Invalid or non-newer update.")
    expected_current = hashlib.sha256(current.read_bytes()).hexdigest()
    url = BASE + tag + "/" + name
    expected = parse_checksum(fetch(url + ".sha256", 4096), name)
    emit("Downloading wrapper update " + version)
    data = fetch(url, MAX_PACKAGE)
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("Wrapper update checksum mismatch.")
    with tempfile.TemporaryDirectory(prefix="firestorm-update-", dir=manager.root) as temp:
        root = Path(temp)
        archive = root / "package.tar.gz"
        archive.write_bytes(data)
        stage = root / "payload"
        stage.mkdir(mode=0o700)
        unpack(archive, stage, version)
        # The installer rechecks the installed file under the install/session locks.
        subprocess.run(["sh", str(stage / "install.sh"), "--update", expected_current], check=True)
    emit("Update installed. Restart the Linux wrapper. Previous wrapper retained for rollback.")

def gui(manager, smoke=False):
    import queue
    import threading
    import tkinter as tk
    from tkinter import ttk, messagebox
    root = tk.Tk()
    root.title("Firestorm Linux — Wrapper Updates")
    root.minsize(520, 260)
    panel = ttk.Frame(root, padding=20)
    panel.pack(fill="both", expand=True)
    ttk.Label(panel, text="Linux wrapper updates", font=("TkDefaultFont", 18, "bold")).pack(anchor="w")
    ttk.Label(panel, text="Installed version: " + VERSION).pack(anchor="w", pady=8)
    ttk.Label(panel, text="Firestorm's Windows launcher and game updates remain independent.", wraplength=470).pack(anchor="w")
    preview = tk.BooleanVar(value=False)
    ttk.Checkbutton(panel, text="Include preview releases", variable=preview).pack(anchor="w", pady=8)
    status = tk.StringVar(value="Check for a newer package.")
    ttk.Label(panel, textvariable=status, wraplength=470).pack(anchor="w", pady=8)
    buttons = ttk.Frame(panel)
    buttons.pack(fill="x", pady=8)
    events = queue.Queue()
    busy = False
    candidate = None

    def work(task):
        nonlocal busy
        busy = True
        check_button.configure(state="disabled")
        apply_button.configure(state="disabled")
        def run():
            try:
                events.put(("result", task()))
            except Exception as exc:
                events.put(("error", str(exc)))
        threading.Thread(target=run, daemon=True).start()

    def check():
        nonlocal candidate
        candidate = None
        include = preview.get()
        status.set("Checking releases…")
        work(lambda: ("check", manager.check_updates(include)))

    def apply():
        nonlocal candidate
        if not candidate or not messagebox.askyesno("Install wrapper update", "Install " + candidate["version"] + "? Close any running Firestorm launcher first. Game files will not be changed."):
            return
        selected = candidate
        status.set("Downloading and verifying package…")
        def task():
            apply_update(manager, selected, lambda msg: events.put(("message", msg)))
            return ("installed", None)
        work(task)

    def poll():
        nonlocal busy, candidate
        try:
            while True:
                kind, value = events.get_nowait()
                if kind == "message":
                    status.set(value)
                    continue
                busy = False
                check_button.configure(state="normal")
                if kind == "error":
                    status.set("Update failed: " + value)
                elif value[0] == "check":
                    candidate = value[1]
                    status.set("Available: " + candidate["version"] if candidate else "No newer compatible release found.")
                else:
                    candidate = None
                    status.set("Update installed. Close and reopen the Linux wrapper.")
                    check_button.configure(state="disabled")
                apply_button.configure(state="normal" if candidate else "disabled")
        except queue.Empty:
            pass
        root.after(100, poll)

    def close():
        if busy:
            messagebox.showinfo("Update in progress", "Allow the update operation to finish before closing.")
        else:
            root.destroy()

    check_button = ttk.Button(buttons, text="Check updates", command=check)
    check_button.pack(side="left")
    apply_button = ttk.Button(buttons, text="Install update", command=apply, state="disabled")
    apply_button.pack(side="left", padx=8)
    root.protocol("WM_DELETE_WINDOW", close)
    if smoke:
        root.update_idletasks()
        root.update()
        assert check_button.winfo_ismapped() and apply_button.winfo_ismapped()
        root.destroy()
        print("Graphical updater smoke test passed.")
        return
    poll()
    root.mainloop()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--gui", action="store_true")
    parser.add_argument("--gui-smoke", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--apply", action="store_true", help="Download and install the selected newer release.")
    args = parser.parse_args()
    try:
        manager = Manager()
        if args.gui or args.gui_smoke:
            gui(manager, smoke=args.gui_smoke)
            return 0
        release = manager.check_updates(args.preview)
        if release is None:
            print("No newer compatible published wrapper package found.")
        elif not args.apply:
            print(json.dumps(release, indent=2))
        else:
            apply_update(manager, release)
        return 0
    except Exception as exc:
        print("Update failed: " + str(exc), file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
