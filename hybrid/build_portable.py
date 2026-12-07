"""Build the deterministic single-file installer from the normal package."""
import argparse
import hashlib
from pathlib import Path
import zipfile
from build_package import build
from launcher import VERSION

def portable(output):
    output = Path(output)
    package = build(output)
    source = Path(__file__).resolve().parent
    path = output / ("firestorm-linux-" + VERSION + ".pyz")
    members = {"__main__.py": source / "portable.py",
               "launcher.py": source / "launcher.py",
               "update.py": source / "update.py",
               package.name: package,
               package.name + ".sha256": package.with_name(package.name + ".sha256")}
    with path.open("wb") as handle:
        handle.write(b"#!/usr/bin/env python3\n")
        with zipfile.ZipFile(handle, "w") as archive:
            for name, file in sorted(members.items()):
                entry = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
                entry.create_system = 3
                entry.external_attr = 0o644 << 16
                archive.writestr(entry, file.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    path.chmod(0o755)
    path.with_name(path.name + ".sha256").write_text(
        hashlib.sha256(path.read_bytes()).hexdigest() + "  " + path.name + "\n")
    return path

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="dist")
    print(portable(parser.parse_args().output))
