#!/usr/bin/env python3
"""Inspect a selected WoW installation without changing any files.

Only allowlisted settings and build metadata are printed; no account data,
full paths, logs, tokens, IP addresses or arbitrary config lines are exported.
No network requests are made.
"""
import argparse
import csv
import io
import json
from pathlib import Path
import re

MAX_BYTES = 1024 * 1024
EXE_NAMES = {"wow.exe", "wow-64.exe", "wowretail.exe", "wowclassic.exe", "wowclassic-64.exe"}
PORTAL = re.compile(r'^\s*SET\s+portal\s+"([^"]*)"\s*$', re.I)
REGION = re.compile(r"[A-Z]{2,4}", re.I)
HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)*firestorm-servers\.com", re.I)
VERSION = re.compile(r"[0-9]{1,5}(?:\.[0-9]{1,8}){2,4}")

def read_text(path):
    if not path.is_file():
        raise OSError("not a regular file")
    with path.open("rb") as handle:
        data = handle.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("file too large")
    return data.decode("utf-8-sig", errors="replace")

def portal_value(value):
    if REGION.fullmatch(value):
        return value.upper()
    if HOST.fullmatch(value):
        return value.lower()
    return "[non-Firestorm or unrecognised value redacted]"

def inspect_config(path):
    result = {"file": path.name.lower(), "portal_values": []}
    try:
        for line in read_text(path).splitlines():
            match = PORTAL.fullmatch(line)
            if match:
                value = portal_value(match.group(1))
                if value not in result["portal_values"]:
                    result["portal_values"].append(value)
    except (OSError, ValueError):
        result["read_error"] = True
    return result

def inspect_build(path):
    result = {"present": True}
    try:
        rows = csv.DictReader(io.StringIO(read_text(path)), delimiter="|")
        if not rows.fieldnames:
            return dict(result, parse_error=True)
        columns = {name.split("!", 1)[0].strip().casefold(): name for name in rows.fieldnames}
        if "active" not in columns:
            return dict(result, active_column_missing=True)
        active = [row for row in rows if (row.get(columns["active"]) or "").strip() == "1"]
        result["active_entries"] = len(active)
        version_col = columns.get("version")
        result["active_versions"] = sorted({v for row in active
            if version_col and VERSION.fullmatch(v := (row.get(version_col) or "").strip())})
    except (OSError, ValueError, csv.Error):
        result["read_error"] = True
    return result

def inspect_game(directory):
    root = Path(directory).expanduser()
    if not root.is_dir():
        raise ValueError("Select an existing game directory.")
    entries = list(root.iterdir())
    exes = sorted({p.name.lower() for p in entries if p.name.lower() in EXE_NAMES and p.is_file()})
    if not exes:
        raise ValueError("Select the directory containing the WoW executable, not its parent.")
    builds = [p for p in entries if p.name.lower() == ".build.info"]
    wtf = [p for p in entries if p.name.lower() == "wtf" and p.is_dir()]
    configs = []
    for folder in wtf:
        for path in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
            if path.is_file() and re.fullmatch(r"(?:config|firestorm|fs[0-9]{1,8})\.wtf", path.name, re.I):
                configs.append(inspect_config(path))
    return {"schema": 1, "executables": exes,
            "build_info": [inspect_build(p) for p in builds] or [{"present": False}],
            "configuration": configs,
            "note": "Read-only inspection; no server connectivity or authentication test performed."}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game_directory", help="Directory containing the game executable")
    args = parser.parse_args()
    try:
        print(json.dumps(inspect_game(args.game_directory), indent=2))
    except (OSError, ValueError):
        parser.exit(1, "Cannot inspect directory. Select the readable folder containing the WoW executable.\n")

if __name__ == "__main__":
    main()
