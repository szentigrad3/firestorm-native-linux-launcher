#!/bin/sh
# Install the hybrid wrapper for the current user; never modify the Wine prefix.
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
python=$(command -v python3) || { echo "Python 3.10+ required" >&2; exit 1; }
"$python" -c 'import sys; assert sys.version_info >= (3, 10); import tkinter' || {
    echo "Install Python 3.10+ and Tkinter first." >&2; exit 1;
}
data="${XDG_DATA_HOME:-$HOME/.local/share}"
app="$data/firestorm-hybrid-app"
mkdir -p "$app"
tmp=$(mktemp "$app/.launcher.XXXXXX")
trap 'rm -f "$tmp"' EXIT HUP INT TERM
install -m 0755 "$here/launcher.py" "$tmp"
mv -f "$tmp" "$app/launcher.py"
"$python" "$app/launcher.py" shortcut
echo "Installed: $app/launcher.py"
echo "Open Firestorm Linux (Hybrid) from your application menu."
echo "To inspect dependencies: $python $app/launcher.py doctor"
