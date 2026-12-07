#!/bin/sh
# Install or roll back only the hybrid wrapper for the current user.
set -eu
[ "$(id -u)" -ne 0 ] || { echo "Do not run as root." >&2; exit 1; }
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
python=$(command -v python3) || { echo "Python 3.10+ required" >&2; exit 1; }
"$python" -c 'import sys; assert sys.version_info >= (3, 10); import tkinter' || {
    echo "Install Python 3.10+ and Tkinter first." >&2; exit 1;
}
data="${XDG_DATA_HOME:-$HOME/.local/share}"
app="$data/firestorm-hybrid-app"
mkdir -p "$app"
case "${1:-}" in
    ""|--fresh|--update) source="$here/launcher.py" ;;
    --rollback) source="$app/launcher.previous.py"
        [ -f "$source" ] || { echo "No previous wrapper available." >&2; exit 1; } ;;
    *) echo "Usage: sh install.sh [--rollback]" >&2; exit 2 ;;
esac
# Serialize installers, and refuse replacement while a managed session is active.
exec 8>"$app/install.lock"
flock -n 8 || { echo "Another installation is active." >&2; exit 1; }
mkdir -p "$data/firestorm-hybrid"
exec 9>"$data/firestorm-hybrid/session.lock"
flock -n 9 || { echo "Close the official launcher first." >&2; exit 1; }
if [ "${1:-}" = "--fresh" ]; then
    [ "$#" -eq 1 ] && [ ! -e "$app/launcher.py" ] || {
        echo "Another wrapper installation exists; retry with the current version." >&2; exit 1;
    }
fi
if [ "$#" -gt 0 ] && [ "$1" = "--update" ]; then
    [ "$#" -eq 2 ] && [ -f "$app/launcher.py" ] || exit 2
    "$python" -c 'import hashlib,sys; sys.exit(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest()!=sys.argv[2])' "$app/launcher.py" "$2" || {
        echo "Installed wrapper changed during download; retry update." >&2; exit 1;
    }
fi
tmp=$(mktemp "$app/.launcher.XXXXXX")
backup=$(mktemp "$app/.previous.XXXXXX")
updater=$(mktemp "$app/.updater.XXXXXX")
bootstrap=$(mktemp "$app/.bootstrap.XXXXXX")
trap 'rm -f "$tmp" "$backup" "$updater" "$bootstrap"' EXIT HUP INT TERM
install -m 0755 "$source" "$tmp"
"$python" -c 'import ast,sys; ast.parse(open(sys.argv[1], encoding="utf-8").read())' "$tmp"
if [ "${1:-}" = "--rollback" ]; then
    : # Keep the installed updater while rolling back only the wrapper.
elif [ -f "$here/update.py" ]; then
    install -m 0755 "$here/update.py" "$updater"
    "$python" -c 'import ast,sys; ast.parse(open(sys.argv[1], encoding="utf-8").read())' "$updater"
fi
if [ "${1:-}" != "--rollback" ] && [ -f "$here/setup_runtime.py" ]; then
    install -m 0755 "$here/setup_runtime.py" "$bootstrap"
    "$python" -c 'import ast,sys; ast.parse(open(sys.argv[1], encoding="utf-8").read())' "$bootstrap"
fi
if [ -f "$app/launcher.py" ]; then
    install -m 0755 "$app/launcher.py" "$backup"
    mv -f "$backup" "$app/launcher.previous.py"
fi
mv -f "$tmp" "$app/launcher.py"
if [ -s "$updater" ]; then
    mv -f "$updater" "$app/update.py"
fi
if [ -s "$bootstrap" ]; then
    mv -f "$bootstrap" "$app/setup_runtime.py"
fi
"$python" "$app/launcher.py" shortcut
if [ -f "$app/setup_runtime.py" ]; then
    "$python" - "$app" "$data" <<'PY'
import sys
from pathlib import Path
app, data = map(Path, sys.argv[1:])
sys.path.insert(0, str(app))
from launcher import desktop_arg
target = data / "applications/firestorm-hybrid.desktop"
lines = target.read_text().splitlines()
command = " ".join(desktop_arg(x) for x in (sys.executable, str(app / "setup_runtime.py"), "start"))
target.write_text("\n".join("Exec=" + command if line.startswith("Exec=") else line for line in lines) + "\n")
PY
fi
if [ -f "$app/update.py" ]; then
    "$python" - "$app" "$data" <<'PY'
import sys
from pathlib import Path
app, data = map(Path, sys.argv[1:])
sys.path.insert(0, str(app))
from launcher import desktop_arg
target = data / "applications/firestorm-hybrid-updates.desktop"
target.write_text("[Desktop Entry]\nType=Application\nName=Firestorm Linux Updates\n"
                  "Exec=" + desktop_arg(sys.executable) + " " + desktop_arg(str(app / "update.py")) +
                  " --gui\nIcon=system-software-update\nTerminal=false\nCategories=Game;Utility;\n", encoding="utf-8")
PY
fi
echo "Installed: $app/launcher.py"
echo "Open Firestorm (Play) from your application menu. Use Firestorm Linux Settings for maintenance."
echo "Rollback: run this installer with --rollback."
