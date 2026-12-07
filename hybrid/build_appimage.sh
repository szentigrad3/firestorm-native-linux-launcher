#!/bin/sh
# Build a thin Type 2 AppImage containing the verified single-file installer.
# The target still needs host Python, Tk, UMU and graphics prerequisites.
set -eu
[ "$#" -eq 3 ] || { echo "Usage: $0 APPIMAGETOOL RUNTIME OUTPUT_DIRECTORY" >&2; exit 2; }
tool=$(realpath "$1")
runtime=$(realpath "$2")
mkdir -p "$3"
output=$(realpath "$3")
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT HUP INT TERM
python3 "$here/build_portable.py" --output "$tmp/payload"
set -- "$tmp"/payload/*.pyz
[ "$#" -eq 1 ] && [ -f "$1" ]
bundle=$1
version=$(python3 "$bundle" --version)
app="$tmp/Firestorm.AppDir"
mkdir "$app"
install -m 0755 "$bundle" "$app/installer.pyz"
cat > "$app/AppRun" <<'EOF'
#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec python3 "$here/installer.pyz" "$@"
EOF
chmod 0755 "$app/AppRun"
cat > "$app/firestorm-linux.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Firestorm Linux Installer
Exec=AppRun
Icon=firestorm-linux
Terminal=false
Categories=Game;
EOF
# Generic wrapper icon, not the official Firestorm trademark artwork.
cat > "$app/firestorm-linux.svg" <<'EOF'
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
<rect x="8" y="8" width="112" height="112" rx="20" fill="#252c36"/>
<path d="M36 30h60v16H54v17h32v16H54v19H36z" fill="#f4a340"/>
</svg>
EOF
ln -s firestorm-linux.svg "$app/.DirIcon"
name="Firestorm-Linux-$version-x86_64.AppImage"
ARCH=x86_64 APPIMAGE_EXTRACT_AND_RUN=1 "$tool" --runtime-file "$runtime" "$app" "$output/$name"
chmod 0755 "$output/$name"
(cd "$output" && sha256sum "$name" > "$name.sha256")
echo "$output/$name"
