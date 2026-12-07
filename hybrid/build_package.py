"""Build a reproducible, user-local Linux package; no third-party binaries."""
import argparse
import gzip
import hashlib
import io
from pathlib import Path
import tarfile
from launcher import VERSION

def build(output):
    source = Path(__file__).resolve().parent
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    name = "firestorm-hybrid-" + VERSION
    archive = output / (name + ".tar.gz")
    with archive.open("wb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.USTAR_FORMAT) as tar:
            for filename in ("launcher.py", "install.sh", "update.py", "setup_runtime.py", "README.md", "LICENSE"):
                path = source.parent / filename if filename == "LICENSE" else source / filename
                data = path.read_bytes()
                entry = tarfile.TarInfo(name + "/" + filename)
                entry.size = len(data)
                entry.mode = 0o755 if filename.endswith((".py", ".sh")) else 0o644
                entry.mtime = 0
                tar.addfile(entry, io.BytesIO(data))
    checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
    (output / (archive.name + ".sha256")).write_text(checksum + "  " + archive.name + "\n")
    return archive

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="dist")
    args = parser.parse_args()
    print(build(args.output))
