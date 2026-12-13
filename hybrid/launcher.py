#!/usr/bin/env python3
"""Firestorm Linux hybrid launcher - experimental compatibility frontend."""
import argparse
import contextlib
import csv
import io
import datetime
import platform
import fcntl
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import shutil
import shlex
import signal
import secrets
import subprocess
import sys
import tempfile
import tarfile
import threading
import urllib.parse
import urllib.request
import webbrowser

VERSION = "2.0.4"
RECOMMENDED_GE = "GE-Proton11-17"
GE_ARCHIVE_ROOT = RECOMMENDED_GE + "-x86_64"
GE_ARCHIVE_URL = "https://github.com/GloriousEggroll/proton-ge-custom/releases/download/GE-Proton11-17/GE-Proton11-17-x86_64.tar.gz"
GE_ARCHIVE_SHA256 = "2ea856b78585da26858095001c2f41daae4b418c024d26aa752e7b260fe94c78"
GE_ARCHIVE_BYTES = 598770705
DOWNLOAD_PAGE = "https://firestorm-servers.com/en/welcome/play"
INSTALLER_URL = "https://app-cdn.firestorm-servers.com/launcher-tauri/Firestorm%20Launcher%20Setup.exe"
WEBVIEW_INSTALLER_URL = "https://go.microsoft.com/fwlink/?linkid=2124701"
LAUNCHER_NAMES = {"firestormlauncher.exe", "firestorm launcher.exe", "firestorm-launcher.exe"}
PLAY_PROFILES = ("normal", "safe", "x11")
COMPONENTS = {"webview2", "vcrun2022", "corefonts", "d3dcompiler_47"}
RELEASE_API = "https://api.github.com/repos/szentigrad3/firestorm-native-linux-launcher/releases?per_page=50"
RELEASE_PAGE = "https://github.com/szentigrad3/firestorm-native-linux-launcher/releases"
MAX_INSTALLER = 512 * 1024 * 1024

class SessionBusy(RuntimeError):
    pass

class SessionStopped(RuntimeError):
    pass

def process_start_ticks(pid):
    try:
        # /proc stat field 22; comm may contain spaces or parentheses.
        return Path("/proc").joinpath(str(pid), "stat").read_text().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None

def data_root():
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "firestorm-hybrid"

def check_pe(path):
    with path.open("rb") as handle:
        header = handle.read(64)
        if len(header) != 64 or header[:2] != b"MZ":
            raise ValueError("Not a Windows executable; download the installer from Firestorm.")
        offset = int.from_bytes(header[60:64], "little")
        if offset < 64 or offset > 16 * 1024 * 1024:
            raise ValueError("Invalid executable header.")
        handle.seek(offset)
        if handle.read(4) != b"PE\0\0":
            raise ValueError("Invalid Windows PE signature.")

GAME_EXES = {"wow.exe", "wow-64.exe", "wowretail.exe", "wowclassic.exe", "wowclassic-64.exe"}

# Renamed clients are candidates, not proof of authenticity. Never automatically
# execute a file on the basis of its name.
RENAMED_GAME_EXE = re.compile(r"(?:world[ _.-]*of[ _.-]*warcraft|wow)(?:[ _.-]*(?:midnight|retail|classic|firestorm|64|x64|\d+(?:[._-]\d+)*))*\.exe", re.I)

def recognized_game_exe(path):
    if not path.is_file():
        return False
    if path.name.casefold() in GAME_EXES:
        return True
    if not RENAMED_GAME_EXE.fullmatch(path.name):
        return False
    try:
        check_pe(path)
        return True
    except (OSError, ValueError):
        return False

def explicit_game_exe(path):
    path = Path(path).expanduser()
    if path.suffix.casefold() != ".exe" or not path.is_file():
        raise ValueError("Choose the actual Windows game executable (.exe).")
    check_pe(path)
    return path.resolve()

STEAM_CACHE_KEYS = ("STEAM_COMPAT_TRANSCODED_MEDIA_PATH", "STEAM_COMPAT_MEDIA_PATH",
                    "STEAM_FOSSILIZE_DUMP_PATH", "DXVK_STATE_CACHE_PATH")

def gaming_environment_report(env=None):
    env = os.environ if env is None else env
    cache = {key: bool(env.get(key)) for key in STEAM_CACHE_KEYS}
    return {"steam_session_indicators": {key: bool(env.get(key)) for key in
                ("SteamAppId", "SteamGameId", "STEAM_GAME_DISPLAY_0", "GAMESCOPE_WAYLAND_DISPLAY")},
            "gamescope_desktop": "gamescope" in env.get("XDG_CURRENT_DESKTOP", "").casefold(),
            "x11_available": bool(env.get("DISPLAY")),
            "wayland_available": bool(env.get("WAYLAND_DISPLAY")),
            "shader_cache_variables_present": cache,
            "any_shader_cache_variable": any(cache.values()),
            "note": "Presence only, not proof of Gaming Mode or window visibility. UMU documents shader pre-caching as a Steam-mode window-management requirement."}

DIAGNOSTIC_MAX_BYTES = 1024 * 1024
DIAGNOSTIC_PORTAL = re.compile(r'^\s*SET\s+portal(?:\s*=\s*|\s+)"([^"]*)"\s*$', re.I)
DIAGNOSTIC_REGION = re.compile(r"US|EU|KR|TW|CN|RU|SEA|PTR", re.I)
DIAGNOSTIC_HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)*firestorm-servers\.com", re.I)
DIAGNOSTIC_VERSION = re.compile(r"[0-9]{1,5}(?:\.[0-9]{1,8}){2,4}")

def read_diagnostic_text(path):
    if path.is_symlink() or not path.is_file():
        raise OSError("not a regular file")
    with path.open("rb") as handle:
        data = handle.read(DIAGNOSTIC_MAX_BYTES + 1)
    if len(data) > DIAGNOSTIC_MAX_BYTES:
        raise ValueError("file too large")
    return data.decode("utf-8-sig", errors="replace")

def portal_value(value):
    if DIAGNOSTIC_REGION.fullmatch(value):
        return value.upper()
    if DIAGNOSTIC_HOST.fullmatch(value):
        return value.lower()
    return "[non-Firestorm or unrecognised value redacted]"

def inspect_config(path):
    result = {"file": path.name.lower(), "portal_values": []}
    try:
        for line in read_diagnostic_text(path).splitlines():
            match = DIAGNOSTIC_PORTAL.fullmatch(line)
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
        rows = csv.DictReader(io.StringIO(read_diagnostic_text(path)), delimiter="|")
        if not rows.fieldnames:
            return dict(result, parse_error=True)
        columns = {name.split("!", 1)[0].strip().casefold(): name for name in rows.fieldnames}
        if "active" not in columns:
            return dict(result, active_column_missing=True)
        active = [row for row in rows if (row.get(columns["active"]) or "").strip() == "1"]
        result["active_entries"] = len(active)
        version_col = columns.get("version")
        result["active_versions"] = sorted({v for row in active
            if version_col and DIAGNOSTIC_VERSION.fullmatch(v := (row.get(version_col) or "").strip())})
    except (OSError, ValueError, csv.Error):
        result["read_error"] = True
    return result

def resolve_game_selection(selection):
    """Resolve only the user-selected directory (bounded) or exact executable."""
    root = Path(selection).expanduser()
    if root.is_file():
        if root.name.casefold() not in GAME_EXES:
            explicit_game_exe(root)
        return root.parent, root.parent
    if not root.is_dir():
        raise ValueError("Select a readable Linux game folder or WoW executable; Windows drive letters are not Linux paths.")
    if game_folder(root):
        return root, root
    found = []
    visited = 0
    truncated = False
    pending = [(root, 0)]
    skip = {"data", "cache", "interface", "wtf", "logs", "screenshots", ".git", "compatdata", "shadercache"}
    while pending:
        directory, depth = pending.pop(0)
        visited += 1
        if visited > 500:
            truncated = True
            break
        try:
            if game_folder(directory):
                found.append(directory)
                if len(found) > 1:
                    raise ValueError("Multiple games found. Select the exact expansion folder or WoW executable.")
                continue
            if depth >= 4:
                continue
            with os.scandir(directory) as entries:
                for n, entry in enumerate(entries):
                    if n >= 2000:
                        truncated = True
                        break
                    if entry.name.casefold() not in skip and not entry.name.startswith(".") and entry.is_dir(follow_symlinks=False):
                        if len(pending) >= 500:
                            truncated = True
                            break
                        pending.append((Path(entry.path), depth + 1))
        except OSError:
            continue
    if truncated:
        raise ValueError("Search limit reached. Select a closer game folder or the exact WoW executable.")
    if not found:
        raise ValueError("No WoW executable found within four folder levels. Select Wow.exe directly; custom and removable storage paths are supported.")
    return found[0], root

def inspect_game(directory):
    root, selected = resolve_game_selection(directory)
    entries = list(root.iterdir())
    exes = sorted({p.name.lower() for p in entries if recognized_game_exe(p)})
    selected_file = Path(directory).expanduser()
    explicitly_selected = selected_file.is_file()
    if explicitly_selected and selected_file.name.casefold() not in exes:
        # An explicitly selected valid PE may be a renamed client. Its arbitrary
        # filename is not exported, and we do not assert that it is WoW.
        exes.append("custom-executable.exe")
    if not exes:
        raise ValueError("No recognized WoW executable found. Select the actual .exe directly, even if renamed.")
    builds = [p for p in entries if p.name.lower() == ".build.info"]
    build_location = "game_directory"
    # Retail-style layouts often place .build.info one level above the executable.
    # Only inspect a parent explicitly selected by the user or a known product folder.
    if not builds and (root.parent == selected or root.name.casefold() in {"_retail_", "_classic_", "_classic_era_", "_ptr_", "_beta_"}):
        try:
            builds = [p for p in root.parent.iterdir() if p.name.lower() == ".build.info"]
            if builds:
                build_location = "parent_directory"
        except OSError:
            pass
    wtf = [p for p in entries if p.name.lower() == "wtf" and p.is_dir() and not p.is_symlink()]
    configs = []
    for folder in sorted(wtf, key=lambda p: p.name):
        for path in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
            if path.is_file() and re.fullmatch(r"(?:config|firestorm|fs[0-9]{1,8})\.wtf", path.name, re.I):
                configs.append(inspect_config(path))
    return {"schema": 3, "executables": exes,
            "build_info": [inspect_build(p) for p in sorted(builds, key=lambda p: p.name)] or [{"present": False}],
            "build_info_location": build_location if builds else "not_found",
            "configuration": configs,
            "note": "Read-only inspection; no server connectivity or authentication test performed."}

def game_folder(path):
    path = Path(path).expanduser().resolve()
    if not path.is_dir():
        return False
    try:
        return any(recognized_game_exe(p) for p in path.iterdir())
    except OSError:
        return False

def desktop_arg(value):
    # Desktop Entry Exec quoting is not shell quoting.
    if any(c in value for c in "\n\r\x00"):
        raise ValueError("Invalid desktop shortcut path.")
    value = value.replace("%", "%%")
    special = {chr(92), chr(34), chr(36), chr(96)}
    value = "".join((chr(92) + c) if c in special else c for c in value)
    return ('"' + value + '"').replace("\\", "\\\\")


def gpu_inventory(root=Path("/sys/class/drm")):
    vendors = {"0x1002": "AMD", "0x10de": "NVIDIA", "0x8086": "Intel"}
    results = []
    for card in sorted(root.glob("card*")):
        if not card.name[4:].isdigit():
            continue
        try:
            vendor = (card / "device/vendor").read_text().strip().lower()
            device = (card / "device/device").read_text().strip()
            driver = card / "device/driver"
            results.append({"card": card.name, "vendor": vendors.get(vendor, vendor),
                            "device": device, "driver": driver.resolve().name if driver.exists() else ""})
        except OSError:
            continue
    return results

def distro_id(path=Path("/etc/os-release")):
    try:
        for line in path.read_text().splitlines():
            if line.startswith("ID="):
                return line[3:].strip().strip('"').lower()
    except OSError:
        pass
    return "unknown"

def dependency_guidance(distro):
    if distro in {"arch", "cachyos", "endeavouros", "manjaro"}:
        return "Arch family: check python, tk, umu-launcher, gamemode, mangohud, gamescope and vulkan-tools in your package manager. Avoid partial upgrades."
    if distro in {"fedora", "nobara", "bazzite"}:
        return "Fedora family: check python3, python3-tkinter, umu-launcher, gamemode and vulkan-tools. Immutable systems may need a different installation method."
    if distro in {"ubuntu", "debian", "linuxmint", "pop"}:
        return "Debian family: check python3, python3-tk, gamemode and vulkan-tools. Install UMU using its upstream distribution instructions if unavailable."
    return "Install Python 3.10+, Tkinter and umu-run using your distribution or upstream instructions."

def version_key(value):
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)(?:-(alpha|beta|rc)\.(\d+))?", value)
    if not match:
        return None
    major, minor, patch, stage, number = match.groups()
    return (int(major), int(minor), int(patch), {"alpha": 0, "beta": 1, "rc": 2, None: 3}[stage], int(number or 0))

def find_update(releases, current=VERSION, preview=False):
    current_key = version_key(current)
    if current_key is None or not isinstance(releases, list):
        raise ValueError("Invalid version or release list.")
    candidates = []
    for release in releases:
        if not isinstance(release, dict) or release.get("draft"):
            continue
        tag = release.get("tag_name")
        key = version_key(tag) if isinstance(tag, str) else None
        if key is None or key <= current_key or (not preview and (release.get("prerelease") or key[3] < 3)):
            continue
        expected = "firestorm-hybrid-" + tag.removeprefix("v") + ".tar.gz"
        assets = {a.get("name") for a in release.get("assets", []) if isinstance(a, dict)}
        if expected not in assets or expected + ".sha256" not in assets:
            continue
        candidates.append((key, tag, expected))
    if not candidates:
        return None
    _, tag, asset = max(candidates)
    return {"version": tag, "asset": asset, "page": RELEASE_PAGE + "/tag/" + tag}

def extract_proton(archive, destination):
    # Python's backported data filter rejects escaping links, special devices,
    # absolute paths and dangerous permission bits. Never fall back to extractall.
    if not hasattr(tarfile, "data_filter"):
        raise RuntimeError("Update Python to a security-patched version with tarfile.data_filter.")
    with tarfile.open(archive, "r:gz") as tar:
        count = size = 0
        for entry in tar:
            count += 1
            size += entry.size
            parts = Path(entry.name).parts
            if count > 250000 or size > 8 * 1024**3:
                raise ValueError("Proton archive exceeds extraction limits.")
            if not parts or parts[0] != GE_ARCHIVE_ROOT or ".." in parts:
                raise ValueError("Unexpected Proton archive path.")
        tar.extractall(destination, filter="data")
    runner = destination / GE_ARCHIVE_ROOT
    proton = runner / "proton"
    if not proton.is_file() or not os.access(proton, os.X_OK) or not proton.resolve().is_relative_to(runner.resolve()):
        raise ValueError("Extracted archive has no usable Proton entry point.")
    return runner

class HTTPSOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme.lower() != "https":
            raise ValueError("Refusing non-HTTPS installer redirect.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)

class Manager:
    def __init__(self, root=None):
        self.root = Path(root or data_root()).expanduser().resolve()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._session_guard = threading.Lock()
        self._session_process = None
        self._stop_requested = threading.Event()
        self.interactive_sessions = False
        self._recoverable_launch = False
        self.prefix = self.root / "prefix"
        self.config = self.root / "settings.json"
        self.logdir = self.root / "logs"
        self.logdir.mkdir(mode=0o700, exist_ok=True)
        self.settings = {"proton": "GE-Proton", "launcher": "", "webview": "software", "gamemode": "off", "mangohud": "off", "gamescope": "off", "resolution": "1920x1080", "play_profile": "normal"}
        if self.config.exists():
            loaded = json.loads(self.config.read_text())
            if not isinstance(loaded, dict):
                raise ValueError("Invalid settings file.")
            for key in self.settings:
                if key in loaded:
                    if not isinstance(loaded[key], str):
                        raise ValueError("Invalid settings value: " + key)
                    self.settings[key] = loaded[key]

    @contextlib.contextmanager
    def locked(self):
        with (self.root / "session.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise SessionBusy("Another managed Firestorm session is running. Firestorm is already running or performing setup; close it normally or open Recovery.") from exc
            # Only the lock owner may discard obsolete session records.
            for name in ("active-session.json", "stop-request.json"):
                try:
                    (self.root / name).unlink(missing_ok=True)
                except OSError:
                    pass
            yield

    def _write_session_record(self, name, data):
        fd, tmp = tempfile.mkstemp(dir=self.root)
        try:
            with os.fdopen(fd, "w") as handle:
                json.dump(data, handle)
            os.replace(tmp, self.root / name)
        finally:
            Path(tmp).unlink(missing_ok=True)

    def _read_session_record(self, name):
        try:
            with (self.root / name).open() as handle:
                data = json.loads(handle.read(4097))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError, UnicodeError):
            return {}

    def _active_session_record(self):
        record = self._read_session_record("active-session.json")
        pid = record.get("owner")
        token = record.get("token")
        ticks = record.get("start_ticks")
        if (type(pid) is int and pid > 1 and isinstance(token, str)
                and re.fullmatch(r"[0-9a-f]{32}", token)
                and isinstance(ticks, str) and process_start_ticks(pid) == ticks):
            return record
        return {}

    def session_status(self):
        # Never remove or replace the lock inode. The lock is authoritative;
        # a missing/invalid record only means remote recovery is unavailable.
        try:
            with (self.root / "session.lock").open("a") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    record = self._active_session_record()
                    return {"state": "active", "recoverable": bool(record),
                            "owner_pid": record.get("owner"),
                            "stop_pending": bool(record) and self._read_session_record("stop-request.json").get("token") == record["token"]}
                return {"state": "idle", "recoverable": False, "owner_pid": None, "stop_pending": False}
        except OSError:
            return {"state": "unknown", "recoverable": False, "owner_pid": None, "stop_pending": False}

    def request_background_stop(self, token):
        # A caller must use the exact session token observed BEFORE confirmation.
        # This is a cooperative request; the caller never signals any PID.
        status = self.session_status()
        record = self._active_session_record()
        if status["state"] != "active" or not record or record["token"] != token:
            return False
        self._write_session_record("stop-request.json", {"token": token})
        return True

    @contextlib.contextmanager
    def recoverable_launch(self):
        previous = self._recoverable_launch
        self._recoverable_launch = True
        try:
            yield
        finally:
            self._recoverable_launch = previous

    def save(self):
        fd, tmp = tempfile.mkstemp(dir=self.root)
        try:
            with os.fdopen(fd, "w") as handle:
                json.dump(self.settings, handle, indent=2)
            os.replace(tmp, self.config)
        finally:
            Path(tmp).unlink(missing_ok=True)

    def runner(self):
        path = shutil.which("umu-run")
        if not path:
            raise RuntimeError("umu-run is missing. Install umu-launcher using your distribution package manager.")
        return path

    def environment(self, performance=True):
        env = dict(os.environ)
        for key in ("WINEPREFIX", "WINEARCH", "WINEDLLOVERRIDES", "WINELOADER",
                    "WINESERVER", "STEAM_COMPAT_DATA_PATH", "STEAM_COMPAT_CLIENT_INSTALL_PATH",
                    "PROTONPATH", "PROTON_VERB", "GAMEID", "STORE", "UMU_NO_PROTON",
                    "LD_PRELOAD", "LD_LIBRARY_PATH"):
            env.pop(key, None)
        env.update(WINEPREFIX=str(self.prefix), GAMEID="umu-default",
                   PROTON_VERB="waitforexitandrun")
        if self.settings["proton"].strip():
            env["PROTONPATH"] = os.path.expanduser(self.settings["proton"].strip())
        # Never disable browser sandboxing or certificate verification.
        env.pop("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", None)
        env.pop("WEBVIEW2_BROWSER_EXECUTABLE_FOLDER", None)
        # Preserve the user-confirmed software profile and display environment.
        # Explicit X11 recovery is available when an XWayland display exists.
        env.pop("PROTON_USE_WINED3D", None)
        if self.settings["webview"] == "x11" and env.get("DISPLAY"):
            for key in ("PROTON_ENABLE_WAYLAND", "PROTON_USE_WAYLAND"):
                env.pop(key, None)
            env.pop("WAYLAND_DISPLAY", None)
        if self.settings["webview"] in ("software", "opengl", "x11"):
            env["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = "--disable-gpu"
        if self.settings["webview"] == "opengl":
            env["PROTON_USE_WINED3D"] = "1"
        if self.settings["webview"] == "debug":
            env["UMU_LOG"] = "debug"
            env["PROTON_LOG"] = "1"
            env["PROTON_LOG_DIR"] = str(self.logdir)
        if performance and self.settings["mangohud"] == "on":
            env["MANGOHUD"] = "1"
        else:
            env.pop("MANGOHUD", None)
        return env

    def discover_games(self, roots=None):
        if roots is None:
            roots = [Path.home() / "Games", Path.home() / "games",
                     self.prefix / "drive_c/Games",
                     Path.home() / "Games/firestorm-native-prefix/drive_c/Games"]
        found = set()
        for root in roots:
            root = Path(root).expanduser().resolve()
            if not root.is_dir():
                continue
            count = 0
            for directory, dirs, files in os.walk(root, followlinks=False):
                count += 1
                if count > 3000:
                    break
                dirs[:] = sorted(d for d in dirs if d.casefold() not in
                    {"data", "cache", "interface", "wtf", "logs", ".git", "screenshots"}
                    and not (Path(directory) / d).is_symlink())
                if len(Path(directory).relative_to(root).parts) >= 3:
                    dirs[:] = []
                if any(name.casefold() in GAME_EXES or RENAMED_GAME_EXE.fullmatch(name) for name in files) and game_folder(directory):
                    found.add(str(Path(directory).resolve()))
                    dirs[:] = []
        return sorted(found)

    def link_game(self, path):
        target = Path(path).expanduser().resolve()
        if not game_folder(target):
            raise ValueError("Choose an existing WoW folder containing a recognised game executable.")
        with self.locked():
            dos = self.prefix / "dosdevices"
            if not (self.prefix / "drive_c").is_dir() or not dos.is_dir():
                raise RuntimeError("Install or initialise the official launcher first.")
            for letter in "fghijklmnopqrstuvwxy":
                drive = dos / (letter + ":")
                if drive.is_symlink() and drive.resolve() == target:
                    return letter.upper() + ":\\"
            for letter in "fghijklmnopqrstuvwxy":
                drive = dos / (letter + ":")
                if os.path.lexists(drive) or os.path.lexists(dos / (letter + "::")):
                    continue
                try:
                    drive.symlink_to(target, target_is_directory=True)
                except FileExistsError:
                    continue
                return letter.upper() + ":\\"
            raise RuntimeError("No unused drive letters available.")

    def steam_entry(self):
        """Stable native executable for Steam's Add a Non-Steam Game dialog.
        Never write Steam's shortcuts.vdf or use a second Proton wrapper.
        """
        bootstrap = Path(__file__).resolve().with_name("setup_runtime.py")
        if not bootstrap.is_file():
            raise RuntimeError("Install the full Firestorm Linux wrapper first.")
        data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
        directory = data / "firestorm-hybrid-app"
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        target = directory / "firestorm-play"
        command = " ".join(shlex.quote(p) for p in
                           (sys.executable, str(bootstrap), "start", "quick-launch"))
        script = "#!/bin/sh\nexec " + command + ' "$@"\n'
        fd, tmp = tempfile.mkstemp(prefix=".steam-entry-", dir=directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(script)
            os.chmod(tmp, 0o755)
            os.replace(tmp, target)
        finally:
            Path(tmp).unlink(missing_ok=True)
        return target

    def create_shortcut(self):
        applications = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "applications"
        applications.mkdir(parents=True, exist_ok=True)
        target = applications / "firestorm-hybrid.desktop"
        launcher = Path(__file__).resolve()
        bootstrap = launcher.with_name("setup_runtime.py")
        args = (sys.executable, str(bootstrap), "start", "gui") if bootstrap.is_file() else (sys.executable, str(launcher), "gui")
        command = " ".join(desktop_arg(p) for p in args)
        contents = "[Desktop Entry]\nType=Application\nName=Firestorm Linux Settings\nExec=" + command + "\nIcon=applications-games\nTerminal=false\nCategories=Game;\n"
        # Write only this application's own shortcut, without touching Steam or other launchers.
        fd, tmp = tempfile.mkstemp(dir=applications)
        try:
            with os.fdopen(fd, "w") as handle:
                handle.write(contents)
            os.chmod(tmp, 0o644)
            os.replace(tmp, target)
        finally:
            Path(tmp).unlink(missing_ok=True)
        if bootstrap.is_file():
            self.steam_entry()
            direct = applications / "firestorm-hybrid-play.desktop"
            command = " ".join(desktop_arg(p) for p in (sys.executable, str(bootstrap), "start", "quick-launch"))
            contents = "[Desktop Entry]\nType=Application\nName=Firestorm (Play)\nExec=" + command + "\nIcon=applications-games\nTerminal=false\nCategories=Game;\n"
            fd, tmp = tempfile.mkstemp(dir=applications)
            try:
                with os.fdopen(fd, "w") as handle:
                    handle.write(contents)
                os.chmod(tmp, 0o644)
                os.replace(tmp, direct)
            finally:
                Path(tmp).unlink(missing_ok=True)
        return target

    def installed_runners(self):
        home = Path.home()
        xdg = Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share")
        steam = [xdg / "Steam", home / ".local/share/Steam", home / ".steam/root",
                 home / ".steam/steam", home / ".var/app/com.valvesoftware.Steam/.local/share/Steam"]
        roots = [self.root / "runners", xdg / "umu/compatibilitytools",
                 home / ".local/share/umu/compatibilitytools",
                 xdg / "lutris/runners/proton", home / ".local/share/lutris/runners/proton",
                 Path("/usr/share/steam/compatibilitytools.d")]
        libraries = set(steam)
        for base in steam:
            roots.append(base / "compatibilitytools.d")
            try:
                # Read only the Steam library path records; never inspect account data.
                with (base / "steamapps/libraryfolders.vdf").open("rb") as handle:
                    raw = handle.read(1024 * 1024 + 1)
                if len(raw) > 1024 * 1024:
                    continue
                for match in re.finditer(r'(?im)^\s*"path"\s+"([^"\r\n]+)"\s*$', raw.decode("utf-8", errors="replace")):
                    path = Path(match.group(1).replace("\\\\", "\\"))
                    if path.is_absolute():
                        libraries.add(path)
                    if len(libraries) >= 128:
                        break
            except OSError:
                pass
        roots.extend(base / "steamapps/common" for base in libraries)
        found = set()
        for root in roots:
            try:
                with os.scandir(root) as entries:
                    for n, candidate in enumerate(entries):
                        if n >= 2000:
                            break
                        path = Path(candidate.path)
                        if (path / "proton").is_file():
                            found.add(str(path.resolve()))
            except OSError:
                continue
        return sorted(found, key=lambda path: (Path(path).name.casefold(), path))

    def selected_runner_info(self):
        choice = self.settings["proton"].strip()
        if not choice or choice == "GE-Proton":
            return {"selection": choice or "UMU default", "mode": "automatic", "resolved": False}
        path = Path(choice).expanduser()
        if path.is_absolute():
            return {"selection": path.name, "mode": "explicit_path",
                    "resolved": (path / "proton").is_file()}
        return {"selection": choice, "mode": "named_umu_runner", "resolved": False}

    def webview_inventory(self):
        drive = self.prefix / "drive_c"
        roots = [drive / "Program Files (x86)/Microsoft/EdgeWebView/Application",
                 drive / "Program Files/Microsoft/EdgeWebView/Application"]
        users = drive / "users"
        if users.is_dir():
            roots.extend(user / "AppData/Local/Microsoft/EdgeWebView/Application" for user in users.iterdir())
        versions = set()
        for root in roots:
            if not root.is_dir() or not root.resolve().is_relative_to(drive.resolve()):
                continue
            for folder in root.iterdir():
                if not re.fullmatch(r"\d+(?:\.\d+){3}", folder.name):
                    continue
                exe = folder / "msedgewebview2.exe"
                if exe.resolve().is_relative_to(drive.resolve()):
                    try:
                        check_pe(exe)
                        versions.add(folder.name)
                    except (OSError, ValueError):
                        pass
        return sorted(versions, key=lambda v: tuple(map(int, v.split("."))))

    def recommended_runner(self):
        for path in self.installed_runners():
            if Path(path).name in {RECOMMENDED_GE, RECOMMENDED_GE + "-x86_64"}:
                return path
        return None

    def acquire_recommended(self, emit=print):
        with self.locked():
            path = self._acquire_recommended_locked(emit)
            self.settings["proton"] = path
            self.save()
            return path

    def _acquire_recommended_locked(self, emit=print):
        existing = self.recommended_runner()
        if existing:
            return existing
        if platform.machine() not in ("x86_64", "AMD64"):
            raise RuntimeError("Automatic pinned Proton acquisition supports x86-64 only.")
        runners = self.root / "runners"
        runners.mkdir(mode=0o700, exist_ok=True)
        target = runners / GE_ARCHIVE_ROOT
        if target.exists() or target.is_symlink():
            raise RuntimeError("Incomplete managed Proton directory exists; inspect it before retrying.")
        if shutil.disk_usage(runners).free < 8 * 1024**3:
            raise RuntimeError("At least 8 GiB free is required to prepare the compatibility runtime.")
        emit("Downloading pinned " + RECOMMENDED_GE + " (~600 MB) from upstream...")
        with tempfile.TemporaryDirectory(prefix=".proton-", dir=runners) as tmp:
            stage = Path(tmp)
            archive = stage / "runner.tar.gz"
            req = urllib.request.Request(GE_ARCHIVE_URL, headers={"User-Agent": "FirestormHybrid/" + VERSION})
            digest = hashlib.sha256()
            total = 0
            checkpoint = 0
            with urllib.request.build_opener(HTTPSOnly()).open(req, timeout=60) as response, archive.open("xb") as out:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > GE_ARCHIVE_BYTES:
                        raise ValueError("Unexpected Proton archive length.")
                    digest.update(chunk)
                    out.write(chunk)
                    if total - checkpoint >= 64 * 1024**2:
                        emit(f"Proton download: {total // 1024**2} / {GE_ARCHIVE_BYTES // 1024**2} MiB")
                        checkpoint = total
            if total != GE_ARCHIVE_BYTES or digest.hexdigest() != GE_ARCHIVE_SHA256:
                raise ValueError("Proton archive failed pinned size/SHA-256 verification.")
            emit("Checksum verified; extracting Proton...")
            extracted = extract_proton(archive, stage)
            extracted.rename(target)
        emit("Pinned Proton installed.")
        return str(target)

    def launcher(self):
        drive = self.prefix / "drive_c"
        if self.settings["launcher"]:
            candidate = Path(self.settings["launcher"]).expanduser().resolve()
            if candidate.is_relative_to(drive.resolve()) and candidate.is_file():
                try:
                    check_pe(candidate)
                    return candidate
                except (OSError, ValueError):
                    pass
        for folder in ("Program Files (x86)", "Program Files"):
            candidate = drive / folder / "Firestorm Launcher" / "FirestormLauncher.exe"
            if candidate.is_file() and candidate.resolve().is_relative_to(drive.resolve()):
                try:
                    check_pe(candidate)
                    return candidate
                except (OSError, ValueError):
                    pass
        # Search only application locations, never the game library or mapped host drives.
        roots = [drive / "Program Files", drive / "Program Files (x86)"]
        users = drive / "users"
        if users.is_dir():
            for user in users.iterdir():
                roots.append(user / "AppData/Local/Programs")
                roots.append(user / "AppData/Local/Firestorm Launcher")
                local = user / "AppData/Local"
                if local.is_dir() and local.resolve().is_relative_to(drive.resolve()):
                    roots.extend(folder for folder in local.iterdir()
                                 if folder.is_dir() and "firestorm" in folder.name.casefold())
        found = set()
        for root in roots:
            if not root.is_dir() or not root.resolve().is_relative_to(drive.resolve()):
                continue
            for directory, dirs, files in os.walk(root, followlinks=False):
                relative = Path(directory).relative_to(root)
                if len(relative.parts) >= 5:
                    dirs[:] = []
                for name in files:
                    if name.casefold() in LAUNCHER_NAMES:
                        candidate = (Path(directory) / name).resolve()
                        if candidate.is_relative_to(drive.resolve()):
                            try:
                                check_pe(candidate)
                                found.add(candidate)
                            except (OSError, ValueError):
                                pass
        # Ambiguous installs need an explicit selection; do not guess.
        return next(iter(found)) if len(found) == 1 else None

    def select_launcher(self, path):
        candidate = Path(path).expanduser().resolve()
        if not candidate.is_relative_to((self.prefix / "drive_c").resolve()):
            raise ValueError("Select the installed launcher inside the managed prefix.")
        check_pe(candidate)
        self.settings["launcher"] = str(candidate)
        self.save()

    def download(self, emit=print):
        return self.download_exe(INSTALLER_URL, "FirestormLauncherSetup.exe", emit)

    def download_exe(self, url, filename, emit=print):
        if filename not in {"FirestormLauncherSetup.exe", "MicrosoftEdgeWebView2RuntimeInstallerX64.exe"} or url not in {INSTALLER_URL, WEBVIEW_INSTALLER_URL}:
            raise ValueError("Unsupported official installer source.")
        target = self.root / filename
        opener = urllib.request.build_opener(HTTPSOnly())
        req = urllib.request.Request(url, headers={"User-Agent": "FirestormHybrid/" + VERSION})
        fd, name = tempfile.mkstemp(prefix="installer-", suffix=".part", dir=self.root)
        partial = Path(name)
        digest = hashlib.sha256()
        try:
            with os.fdopen(fd, "wb") as out, opener.open(req, timeout=60) as response:
                if urllib.parse.urlsplit(response.geturl()).scheme.lower() != "https":
                    raise ValueError("Insecure installer URL.")
                total = 0
                emit("Downloading official installer...")
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_INSTALLER:
                        raise ValueError("Installer exceeded size limit.")
                    out.write(chunk)
                    digest.update(chunk)
                length = response.headers.get("Content-Length")
                if length is not None and total != int(length):
                    raise ValueError("Incomplete installer download.")
            check_pe(partial)
            os.replace(partial, target)
            emit("Installer SHA-256 (record only, not publisher verification): " + digest.hexdigest())
            return target
        finally:
            partial.unlink(missing_ok=True)

    def prepare_webview(self, emit=print):
        with self.locked():
            self._prepare_webview_locked(emit)

    def _prepare_webview_locked(self, emit=print):
        self.runner()
        if self.webview_inventory():
            emit("WebView2 executable already detected; installation skipped.")
            return
        if platform.machine() not in ("x86_64", "AMD64"):
            raise RuntimeError("Offline WebView2 preparation currently supports x86-64 only.")
        installer = self.download_exe(WEBVIEW_INSTALLER_URL,
                                      "MicrosoftEdgeWebView2RuntimeInstallerX64.exe", emit)
        self.prefix.mkdir(mode=0o700, exist_ok=True)
        self.run_command([str(installer), "/silent", "/install"], installer.parent, emit)
        versions = self.webview_inventory()
        if not versions:
            raise RuntimeError("Microsoft installer exited but WebView2 was not detected.")
        emit("Detected WebView2: " + ", ".join(versions))

    def repair_component(self, component, emit=print):
        if component not in COMPONENTS:
            raise ValueError("Unsupported compatibility component.")
        with self.locked():
            self.prefix.mkdir(mode=0o700, exist_ok=True)
            self.run_command(["winetricks", component], self.root, emit)

    def run(self, executable, emit=print, performance=True):
        executable = Path(executable).expanduser().resolve()
        check_pe(executable)
        self.prefix.mkdir(mode=0o700, exist_ok=True)
        self.run_command([str(executable)], executable.parent, emit, performance=performance)

    def session_active(self):
        with self._session_guard:
            return self._session_process is not None and self._session_process.poll() is None

    def request_session_stop(self):
        """Signal only the live child group created by this Manager instance."""
        with self._session_guard:
            proc = self._session_process
            if proc is None or proc.poll() is not None:
                return False
            self._stop_requested.set()
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            return True

    def _run_interactive(self, command, env, cwd, handle):
        # A dedicated process group never includes the desktop or other games.
        # Keep the session lock held until the owned UMU process has exited.
        with self._session_guard:
            self._stop_requested.clear()
            proc = subprocess.Popen(command, env=env, cwd=cwd, stdout=handle,
                                    stderr=subprocess.STDOUT, start_new_session=True)
            self._session_process = proc
        token = None
        if self._recoverable_launch:
            try:
                candidate = secrets.token_hex(16)
                ticks = process_start_ticks(os.getpid())
                if ticks is not None:
                    self._write_session_record("active-session.json", {"token": candidate, "owner": os.getpid(), "start_ticks": ticks})
                    token = candidate
            except OSError:
                # Failure to publish recovery information must not break Play.
                pass
        try:
            while True:
                try:
                    code = proc.wait(timeout=0.5)
                    break
                except subprocess.TimeoutExpired:
                    if token and self._read_session_record("stop-request.json").get("token") == token:
                        self.request_session_stop()
                    if self._stop_requested.is_set():
                        try:
                            code = proc.wait(timeout=10)
                        except subprocess.TimeoutExpired:
                            with self._session_guard:
                                if proc.poll() is None:
                                    try:
                                        os.killpg(proc.pid, signal.SIGKILL)
                                    except ProcessLookupError:
                                        pass
                            code = proc.wait()
                        break
            if self._stop_requested.is_set():
                raise SessionStopped("Managed session stopped. Check the official launcher before resuming interrupted updates.")
            return subprocess.CompletedProcess(command, code)
        finally:
            if token:
                for name in ("active-session.json", "stop-request.json"):
                    try:
                        (self.root / name).unlink(missing_ok=True)
                    except OSError:
                        pass
            with self._session_guard:
                self._session_process = None

    def run_command(self, arguments, cwd, emit=print, performance=False, extra_library=None, session_owner=None):
        runner = self.runner()
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        log = self.logdir / (stamp + ".log")
        emit("Starting " + Path(arguments[0]).name + "; log: " + str(log))
        with log.open("x", encoding="utf-8") as handle:
            os.chmod(log, 0o600)
            env = self.environment(performance)
            if extra_library is not None:
                path = str(Path(extra_library).resolve())
                if ":" in path:
                    raise ValueError("Game directory contains a colon; cannot expose it safely to the container.")
                existing = env.get("STEAM_COMPAT_LIBRARY_PATHS", "").split(":")
                env["STEAM_COMPAT_LIBRARY_PATHS"] = ":".join(dict.fromkeys([p for p in existing if p] + [path]))
            command = [runner, *arguments]
            if performance:
                for setting, executable in (("gamemode", "gamemoderun"), ("mangohud", "mangohud")):
                    if self.settings[setting] == "on":
                        tool = shutil.which(executable)
                        if not tool:
                            raise RuntimeError(executable + " selected but not installed.")
                        command.insert(0, tool)
                if self.settings["gamescope"] == "on":
                    tool = shutil.which("gamescope")
                    if not tool:
                        raise RuntimeError("Gamescope selected but not installed.")
                    width, height = self.resolution()
                    command = [tool, "-w", str(width), "-h", str(height), "--", *command]
            owner = session_owner if session_owner is not None else self
            if owner.interactive_sessions or owner._recoverable_launch:
                result = owner._run_interactive(command, env, cwd, handle)
            else:
                result = subprocess.run(command, env=env,
                                        cwd=cwd, stdout=handle,
                                        stderr=subprocess.STDOUT, check=False)
        if result.returncode:
            with log.open("rb") as handle:
                handle.seek(max(0, log.stat().st_size - 65536))
                tail = handle.read().decode("utf-8", errors="replace").casefold()
            detail = ""
            if "bwrap:" in tail and ("permission denied" in tail or "operation not permitted" in tail):
                detail = " Linux container namespace setup failed. Prefer your distribution UMU package and supported sandbox policy; do not disable security globally."
            raise RuntimeError(f"UMU exited with {result.returncode}.{detail} Review {log}")
        emit("UMU session finished. Log: " + str(log))

    def install(self, local=None, emit=print, passive=False, prepare=True, silent=False, acquire=True, reinstall=False):
        with self.locked():
            self.runner()
            if passive and silent:
                raise ValueError("Choose only one installer mode.")
            if not reinstall and local is None and self.launcher():
                if prepare:
                    self._prepare_webview_locked(emit)
                emit("Official launcher already installed. Use Open official launcher for its built-in updates, or explicit reinstall for recovery.")
                return
            if prepare:
                if self.settings["proton"] == "GE-Proton":
                    candidate = self.recommended_runner()
                    if not candidate and acquire:
                        candidate = self._acquire_recommended_locked(emit)
                    if candidate:
                        self.settings["proton"] = candidate
                        self.save()
                        emit("Selected tested Proton candidate: " + RECOMMENDED_GE)
                    else:
                        emit("Tested Proton version not installed locally; using selected UMU runner.")
                emit("Preparing WebView2 before Firestorm installation...")
                self._prepare_webview_locked(emit)
            installer = Path(local) if local else self.download(emit)
            if passive or silent:
                installer = Path(installer).expanduser().resolve()
                check_pe(installer)
                self.prefix.mkdir(mode=0o700, exist_ok=True)
                self.run_command([str(installer), "/S" if silent else "/P"], installer.parent, emit)
            else:
                self.run(installer, emit, performance=False)
            if self.launcher():
                emit("Official launcher detected.")
            else:
                raise RuntimeError("Installer finished, but no unambiguous launcher was detected. Select the installed EXE manually.")

    def open_official(self, emit=print):
        # Use the same production installer and preserve any existing installation.
        if not self.launcher():
            self.install(emit=emit, silent=True)
        self.launch(emit)

    def launch(self, emit=print):
        profile = self.settings["play_profile"]
        if profile not in PLAY_PROFILES:
            raise ValueError("Unknown saved Play profile. Choose Normal or Safe in Compatibility.")
        if profile != "normal":
            return self.launch_safe(emit, profile="software" if profile == "safe" else "x11")
        with self.locked():
            exe = self.launcher()
            if exe is None:
                raise RuntimeError("Install or select the official launcher first.")
            with self.recoverable_launch():
                self.run(exe, emit)

    def check_updates(self, preview=False):
        req = urllib.request.Request(RELEASE_API, headers={"User-Agent": "FirestormHybrid/" + VERSION,
                                    "Accept": "application/vnd.github+json"})
        with urllib.request.build_opener(HTTPSOnly()).open(req, timeout=20) as response:
            data = response.read(2 * 1024 * 1024 + 1)
        if len(data) > 2 * 1024 * 1024:
            raise ValueError("Release metadata exceeded size limit.")
        return find_update(json.loads(data), preview=preview)

    def direct_game_comparison(self, executable, proton, emit=print):
        # Explicit diagnostic route only. Never change or migrate the official prefix.
        executable = explicit_game_exe(executable)
        runner = Path(proton).expanduser()
        if not runner.is_absolute() or not (runner / "proton").is_file():
            raise ValueError("Select an absolute directory containing a local Proton executable.")
        runner = runner.resolve()
        # Keep different runner paths in different test prefixes.
        key = hashlib.sha256(os.fsencode(runner)).hexdigest()[:20]
        with self.locked():
            comparison = Manager(self.root / "game-comparison" / key)
            comparison.settings.update(proton=str(runner), webview="default", gamemode="off",
                                       mangohud="off", gamescope="off")
            emit("Direct UMU comparison: separate prefix; official launcher settings unchanged.")
            emit("The game itself may write to its own folder. Use Steam direct launch as a separate comparison.")
            with comparison.locked():
                comparison.prefix.mkdir(mode=0o700, exist_ok=True)
                comparison.run_command([str(executable)], executable.parent, emit,
                                       performance=False, extra_library=executable.parent, session_owner=self)

    def launch_safe(self, emit=print, profile="software"):
        # Temporary recovery mode; never change persisted preferences.
        if profile not in ("software", "opengl", "x11"):
            raise ValueError("Unsupported recovery profile.")
        emit("Recovery profile: " + profile + ". Close the launcher before changing modes.")
        if profile == "x11" and not os.environ.get("DISPLAY"):
            raise RuntimeError("X11 recovery requires an available X display.")
        if profile == "opengl":
            emit("OpenGL fallback affects the entire session; use normal launch for gameplay.")
        with self.locked():
            exe = self.launcher()
            if exe is None:
                raise RuntimeError("Install or select the official launcher first.")
            previous = self.settings.copy()
            try:
                self.settings.update(webview=profile, gamemode="off",
                                     mangohud="off", gamescope="off")
                with self.recoverable_launch():
                    self.run(exe, emit, performance=False)
            finally:
                self.settings = previous

    def play_profile_report(self):
        # Report the effective choices, not the entire environment or raw logs.
        # No runtime launch, prefix mutation or network access.
        def describe(settings, performance):
            webview = settings["webview"]
            return {"webview": webview,
                    "software_webview": webview in ("software", "opengl", "x11"),
                    "forced_wined3d": webview == "opengl",
                    "x11_recovery": webview == "x11",
                    "game_mode_wrapper": performance and settings["gamemode"] == "on",
                    "mangohud_wrapper": performance and settings["mangohud"] == "on",
                    "nested_gamescope": performance and settings["gamescope"] == "on",
                    "inherited_mangohud_removed": not (performance and settings["mangohud"] == "on")}
        baseline = self.settings.copy()
        safe = dict(baseline, webview="software", gamemode="off", mangohud="off", gamescope="off")
        x11 = dict(safe, webview="x11")
        profiles = {"normal": describe(baseline, True), "safe": describe(safe, False),
                    "x11": describe(x11, False)}
        runner = self.selected_runner_info()
        return {"saved_play_profile": baseline["play_profile"],
                "profiles": profiles, "runner_mode": runner["mode"],
                "local_runner_found": runner["resolved"],
                "same_runner_and_prefix": True, "x11_available": bool(os.environ.get("DISPLAY")),
                "note": "Configuration comparison only; effective Proton/game behavior is not measured. OpenGL recovery is excluded from saved Play profiles."}

    def graphics_report(self):
        # Optional bounded local probe. Export only a return status, never raw
        # vulkaninfo stdout (which can contain host-specific information).
        executable = shutil.which("vulkaninfo")
        report = {"gpus": gpu_inventory(), "vulkan_probe": "not_installed",
                  "render_node_available": False}
        try:
            report["render_node_available"] = any(os.access(p, os.R_OK | os.W_OK)
                for p in Path("/dev/dri").glob("renderD*"))
        except OSError:
            pass
        if executable:
            try:
                result = subprocess.run([executable, "--summary"], stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, timeout=8, check=False)
                report["vulkan_probe"] = "passed" if result.returncode == 0 else "failed"
            except subprocess.TimeoutExpired:
                report["vulkan_probe"] = "timeout"
            except OSError:
                report["vulkan_probe"] = "unavailable"
        report["note"] = "Host Vulkan summary probe only; not proof of Vulkan inside Proton or game rendering."
        return report

    def export_diagnostics(self):
        # Deliberately exclude logs, account data, environment, paths, and game names.
        info = self.doctor()
        system = info["system"]
        report = {"version": VERSION, "distro": system["distro"],
                  "architecture": system["architecture"], "kernel": system["kernel"],
                  "session": system["session"], "gpus": system["gpus"],
                  "checks": info["checks"], "launcher_detected": bool(system["launcher"]),
                  "webview": system["webview"], "free_gib": system["free_gib"],
                  "webview_versions": system["webview_versions"], "recommended_proton": RECOMMENDED_GE,
                  "recommended_installed": system["recommended_installed"],
                  "profiles": {k: self.settings[k] for k in ("gamemode", "mangohud", "gamescope")},
                  "selected_runner_name": Path(self.settings["proton"]).name if self.settings["proton"] else "UMU default",
                  "gaming_environment": gaming_environment_report(),
                  "play_profile_comparison": self.play_profile_report(),
                  "x11_available": bool(os.environ.get("DISPLAY")),
                  "wayland_available": bool(os.environ.get("WAYLAND_DISPLAY")),
                  "inherited_wayland_override": any(os.environ.get(k) for k in ("PROTON_USE_WAYLAND", "PROTON_ENABLE_WAYLAND")),
                  "proton": "custom path" if "/" in self.settings["proton"] else
                            ("GE-Proton" if self.settings["proton"] == "GE-Proton" else "other/default"),
                  "note": "No raw logs or account data included; review before sharing."}
        fd, name = tempfile.mkstemp(prefix="diagnostic-", suffix=".json", dir=self.logdir)
        with os.fdopen(fd, "w") as handle:
            json.dump(report, handle, indent=2)
        return Path(name)

    def resolution(self):
        try:
            width, height = (int(x) for x in self.settings["resolution"].lower().split("x"))
        except (ValueError, TypeError):
            raise ValueError("Resolution must be WIDTHxHEIGHT.")
        if not (640 <= width <= 7680 and 480 <= height <= 4320):
            raise ValueError("Resolution is outside the supported range.")
        return width, height

    def doctor(self):
        info = self.status()
        checks = []
        for tool, required in (("umu", True), ("winetricks", False), ("vulkaninfo", False),
                               ("gamemode", False), ("mangohud", False), ("gamescope", False)):
            checks.append({"tool": tool, "available": bool(info[tool]), "required": required})
        try:
            import tkinter
            tk = True
        except ImportError:
            tk = False
        checks.append({"tool": "tkinter", "available": tk, "required": False})
        return {"system": info, "checks": checks, "guidance": dependency_guidance(info["distro"]),
                "umu_instructions": "https://github.com/Open-Wine-Components/umu-launcher",
                "note": "Tool presence is not proof of Vulkan or Windows launcher compatibility."}

    def status(self):
        return {"version": VERSION, "prefix": str(self.prefix),
                "umu": shutil.which("umu-run"), "proton": self.settings["proton"] or "UMU default",
                "launcher": str(self.launcher() or ""), "logs": str(self.logdir),
                "session": os.environ.get("XDG_SESSION_TYPE", "unknown"),
                "session_status": self.session_status(),
                "play_profile": self.settings["play_profile"],
                "webview": self.settings["webview"], "installed_proton": self.installed_runners(),
                "webview_versions": self.webview_inventory(), "recommended_proton": RECOMMENDED_GE,
                "recommended_installed": bool(self.recommended_runner()), "selected_runner": self.selected_runner_info(),
                "winetricks": shutil.which("winetricks"),
                "gamemode": shutil.which("gamemoderun"), "gamemode_profile": self.settings["gamemode"],
                "architecture": platform.machine(), "kernel": platform.release(),
                "distro": distro_id(), "gpus": gpu_inventory(),
                "mangohud_profile": self.settings["mangohud"], "gamescope_profile": self.settings["gamescope"],
                "vulkaninfo": shutil.which("vulkaninfo"), "mangohud": shutil.which("mangohud"),
                "gamescope": shutil.which("gamescope"),
                "free_gib": round(shutil.disk_usage(self.root).free / 1024**3, 1)}

def gui(manager, smoke=False, quick=False, initial_message="", first_run=False):
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
    root = tk.Tk()
    root.title("Firestorm Linux Settings | " + VERSION)
    root.minsize(680, 480)
    root.geometry("780x570")
    style = ttk.Style(root)
    style.theme_use("clam")
    bg, panel, text, muted, accent = "#141923", "#202837", "#edf1f7", "#a8b5c7", "#217d8b"
    root.configure(background=bg)
    style.configure(".", background=bg, foreground=text, font=("TkDefaultFont", 10))
    style.configure("TFrame", background=bg)
    style.configure("TLabel", background=bg, foreground=text)
    style.configure("Muted.TLabel", foreground=muted)
    style.configure("Heading.TLabel", font=("TkDefaultFont", 19, "bold"))
    style.configure("TButton", background=panel, foreground=text, padding=(10, 6), borderwidth=0)
    style.map("TButton", background=[("active", "#334258"), ("disabled", "#202630")],
              foreground=[("disabled", "#778293")])
    style.configure("Primary.TButton", background=accent, foreground="#ffffff", padding=(14, 8))
    style.map("Primary.TButton", background=[("active", "#2994a3"), ("disabled", "#202630")])
    style.configure("TCombobox", fieldbackground=panel, background=panel, foreground=text, arrowcolor=text)
    style.map("TCombobox", fieldbackground=[("readonly", panel)], foreground=[("readonly", text)])
    style.configure("TCheckbutton", background=bg, foreground=text, indicatorbackground=panel)
    style.map("TCheckbutton", background=[("active", bg)])
    style.configure("TNotebook", background=bg, borderwidth=0)
    style.configure("TNotebook.Tab", background=panel, foreground=muted, padding=(14, 8))
    style.map("TNotebook.Tab", background=[("selected", accent)], foreground=[("selected", "#ffffff")])
    root.option_add("*TCombobox*Listbox.background", panel)
    root.option_add("*TCombobox*Listbox.foreground", text)
    frame = ttk.Frame(root, padding=20)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="Firestorm Linux Settings", style="Heading.TLabel").pack(anchor="w")
    ttk.Label(frame, text="Compatibility and maintenance • Games and account are managed by Firestorm",
              style="Muted.TLabel", wraplength=650).pack(anchor="w", pady=(0, 12))
    status = tk.StringVar()
    ttk.Label(frame, textvariable=status, wraplength=650).pack(anchor="w", pady=(0, 12))
    tabs = ttk.Notebook(frame)
    tabs.pack(fill="both", expand=True)
    launch_page = ttk.Frame(tabs, padding=12)
    settings_page = ttk.Frame(tabs, padding=12)
    recovery_page = ttk.Frame(tabs, padding=12)
    activity_page = ttk.Frame(tabs, padding=12)
    for page, name in ((launch_page, "Setup"), (settings_page, "Compatibility"),
                       (recovery_page, "Recovery"), (activity_page, "Activity")):
        tabs.add(page, text=name)
    settings = ttk.Frame(settings_page)
    settings.pack(fill="x", pady=12)
    ttk.Label(settings, text="Proton version or path").pack(side="left")
    proton = tk.StringVar(value=manager.settings["proton"])
    runner_box = ttk.Combobox(settings, textvariable=proton, values=["GE-Proton", "", *manager.installed_runners()], width=24)
    runner_box.pack(side="left", fill="x", expand=True, padx=8)
    def choose_recommended():
        path = manager.recommended_runner()
        if path:
            proton.set(path)
        else:
            messagebox.showinfo("Compatibility runner", "Install " + RECOMMENDED_GE + " with your Proton manager, then select its directory. GE-Proton automatic selection remains available.")
    ttk.Button(settings, text="Use recommended", command=choose_recommended).pack(side="left")
    recommended = ttk.Label(settings_page, text="Compatibility candidate: " + RECOMMENDED_GE + " (upstream WebView2 fix)")
    recommended.pack(anchor="w")
    runner_actions = ttk.Frame(settings_page)
    runner_actions.pack(fill="x", pady=4)
    def browse_runner():
        path = filedialog.askdirectory(title="Select a Proton installation folder containing proton")
        if path:
            if not (Path(path) / "proton").is_file():
                messagebox.showerror("Proton folder", "Choose the folder containing the proton executable, not the game or Wine prefix.")
                return
            proton.set(path)
    ttk.Button(runner_actions, text="Browse Proton", command=browse_runner).pack(side="left")
    ttk.Button(runner_actions, text="Refresh list", command=lambda: runner_box.configure(values=["GE-Proton", "", *manager.installed_runners()])).pack(side="left", padx=4)
    ttk.Label(settings_page, text="Choose a runner, then Save settings. Close the game first. Steam Proton selection does not control the native Firestorm shortcut.", wraplength=600, style="Muted.TLabel").pack(anchor="w")
    runner_status = tk.StringVar()
    ttk.Label(settings_page, textvariable=runner_status, wraplength=600).pack(anchor="w", pady=4)
    profiles = ttk.Frame(settings_page)
    profiles.pack(fill="x")
    ttk.Label(profiles, text="WebView compatibility").pack(side="left")
    webview = tk.StringVar(value=manager.settings["webview"])
    ttk.Combobox(profiles, textvariable=webview, values=["default", "software", "x11", "opengl", "debug"], state="readonly", width=14).pack(side="left", padx=8)
    gamemode = tk.BooleanVar(value=manager.settings["gamemode"] == "on")
    ttk.Checkbutton(profiles, text="GameMode", variable=gamemode).pack(side="left", padx=8)
    performance = ttk.Frame(settings_page)
    performance.pack(fill="x", pady=4)
    mango = tk.BooleanVar(value=manager.settings["mangohud"] == "on")
    scope = tk.BooleanVar(value=manager.settings["gamescope"] == "on")
    resolution = tk.StringVar(value=manager.settings["resolution"])
    ttk.Checkbutton(performance, text="MangoHud", variable=mango).pack(side="left")
    ttk.Checkbutton(performance, text="Gamescope (whole session)", variable=scope).pack(side="left", padx=8)
    ttk.Combobox(performance, textvariable=resolution, values=["1920x1080", "2560x1440", "3840x2160"], width=12).pack(side="left")
    play_row = ttk.Frame(settings_page)
    play_row.pack(fill="x", pady=4)
    ttk.Label(play_row, text="Normal Play mode").pack(side="left")
    play_profile = tk.StringVar(value=manager.settings["play_profile"])
    ttk.Combobox(play_row, textvariable=play_profile, values=PLAY_PROFILES,
                 state="readonly", width=12).pack(side="left", padx=8)
    ttk.Label(settings_page, text="Safe: software WebView2, no optional wrappers. X11: same, with XWayland. Both use your selected Proton and existing prefix.", wraplength=600, style="Muted.TLabel").pack(anchor="w")
    actions = ttk.Frame(launch_page)
    actions.pack(fill="x")
    logpanel = ttk.Frame(activity_page)
    logpanel.pack(fill="both", expand=True, pady=12)
    output = tk.Text(logpanel, height=9, wrap="word", state="disabled", background=panel, foreground=text,
                     insertbackground=text, relief="flat", padx=10, pady=10, font="TkFixedFont")
    scrollbar = ttk.Scrollbar(logpanel, command=output.yview)
    output.configure(yscrollcommand=scrollbar.set)
    scrollbar.pack(side="right", fill="y")
    output.pack(side="left", fill="both", expand=True)
    events = queue.Queue()
    manager.interactive_sessions = True
    busy = False
    quick_active = False
    buttons = []
    def refresh():
        info = manager.status()
        selected = info["selected_runner"]
        runner_status.set("Saved runner: " + selected["selection"] + " • " +
                          ("local Proton found" if selected["resolved"] else "resolved by UMU at launch" if selected["mode"] != "explicit_path" else "local Proton missing"))
        status.set(("Official launcher installed" if info["launcher"] else "First-time setup required") +
                   "   |   UMU " + ("available" if info["umu"] else "missing") +
                   "   |   WebView2 " + (", ".join(info["webview_versions"]) or "not detected") +
                   "\n" + str(info["free_gib"]) + " GiB free  •  " + Path(info["proton"]).name + "  •  Play: " + info["play_profile"])
    def append(message):
        output.configure(state="normal")
        output.insert("end", message + "\n")
        output.see("end")
        output.configure(state="disabled")
    def start(action, save_preferences=True):
        nonlocal busy
        if busy:
            return
        if save_preferences:
            manager.settings["proton"] = proton.get().strip()
            manager.settings["webview"] = webview.get()
            manager.settings["gamemode"] = "on" if gamemode.get() else "off"
            manager.settings["mangohud"] = "on" if mango.get() else "off"
            manager.settings["gamescope"] = "on" if scope.get() else "off"
            manager.settings["resolution"] = resolution.get().strip()
            manager.settings["play_profile"] = play_profile.get()
            try:
                manager.resolution()
                if manager.settings["play_profile"] not in PLAY_PROFILES:
                    raise ValueError("Choose a valid Play mode.")
                manager.save()
            except (OSError, ValueError) as exc:
                messagebox.showerror("Settings error", str(exc))
                return
        busy = True
        tabs.select(activity_page)
        for button in buttons:
            button.configure(state="disabled")
        def work():
            try:
                action(lambda msg: events.put(("message", msg)))
            except SessionStopped as exc:
                events.put(("stopped", str(exc)))
            except SessionBusy as exc:
                events.put(("message", str(exc)))
                events.put(("done", ""))
            except Exception as exc:
                events.put(("error", str(exc)))
            else:
                events.put(("done", ""))
        threading.Thread(target=work, daemon=False).start()
    def install_official(local=None, open_after=False):
        if local is None and manager.launcher():
            if messagebox.askyesno("Official launcher already installed", "Open the existing official launcher instead? It manages its own updates. For explicit reinstall choose Local installer."):
                start(manager.launch)
            return
        if messagebox.askyesno("Install official Firestorm", "Prepare the tested GE-Proton runner (if automatic selection is enabled), Microsoft WebView2, and the official Firestorm launcher? Downloads are from GitHub, Microsoft and Firestorm."):
            if open_after:
                start(manager.open_official)
            else:
                start(lambda emit: manager.install(local, emit, silent=True))
    def local():
        path = filedialog.askopenfilename(filetypes=[("Windows installer", "*.exe")])
        if path:
            install_official(path)
    def select():
        path = filedialog.askopenfilename(initialdir=manager.prefix, filetypes=[("Windows launcher", "*.exe")])
        if path:
            try:
                manager.select_launcher(path)
                refresh()
            except (OSError, ValueError) as exc:
                messagebox.showerror("Launcher selection", str(exc))
    def poll():
        nonlocal busy, quick_active
        try:
            while True:
                kind, message = events.get_nowait()
                if kind == "message":
                    append(message)
                else:
                    busy = False
                    if kind == "stopped":
                        append(message)
                    elif kind == "error":
                        append("Error: " + message)
                        if quick_active:
                            root.deiconify()
                            root.lift()
                    elif quick_active:
                        root.destroy()
                        return
                    quick_active = False
                    for button in buttons:
                        button.configure(state="normal")
                    proton.set(manager.settings["proton"])
                    webview.set(manager.settings["webview"])
                    play_profile.set(manager.settings["play_profile"])
                    refresh()
        except queue.Empty:
            pass
        root.after(150, poll)

    def refresh_session():
        status_info = manager.session_status()
        own = busy and manager.session_active()
        can_stop = (own and not manager._stop_requested.is_set()) or (
            not busy and status_info["recoverable"] and not status_info["stop_pending"])
        stop_button.configure(state="normal" if can_stop else "disabled")
        label = {"idle": "No managed session", "active": "Firestorm session active",
                 "unknown": "Session status unavailable"}[status_info["state"]]
        if status_info["stop_pending"]:
            label += " — stop requested"
        elif status_info["state"] == "active" and not (own or status_info["recoverable"]):
            label += " — close normally (older session or setup)"
        session_label.set(label)
        root.after(500, refresh_session)
    def stop_session():
        own = busy and manager.session_active()
        record = manager._active_session_record() if not own and not busy else {}
        if not own and not record:
            return
        if not messagebox.askyesno("Stop Firestorm session", "Stop only the managed Firestorm session? This may interrupt a game or update. Close normally whenever possible."):
            return
        try:
            accepted = manager.request_session_stop() if own else manager.request_background_stop(record["token"])
            if accepted:
                append("Stop requested for the managed session only. Wait for the session lock to release.")
                stop_button.configure(state="disabled")
            else:
                append("Session already ended or changed; no stop request sent.")
        except OSError:
            messagebox.showerror("Session recovery", "Could not write the stop request. Close the original session normally.")
    def close():
        if busy:
            if manager.session_active():
                stop_session()
            else:
                messagebox.showinfo("Setup active", "A setup or file operation is running. The session stop control becomes available when UMU starts.")
        else:
            root.destroy()
    for label, action in (
        ("Install official launcher", install_official),
        ("Open official launcher", lambda: start(manager.open_official) if manager.launcher() else install_official(open_after=True)),
        ("Safe launch", lambda: start(manager.launch_safe)),
        ("Local installer", local), ("Select EXE", select)):
        button = ttk.Button(actions, text=label, command=action, style="Primary.TButton" if label == "Open official launcher" else "TButton")
        button.pack(side="top", anchor="w", fill="x", pady=2)
        buttons.append(button)
    recovery = ttk.Frame(recovery_page)
    recovery.pack(fill="x", pady=4)
    fallback = ttk.Button(recovery, text="OpenGL recovery (login only)", command=lambda: start(lambda emit: manager.launch_safe(emit, profile="opengl")))
    fallback.pack(side="left")
    buttons.append(fallback)
    x11 = ttk.Button(recovery, text="X11 recovery", command=lambda: start(lambda emit: manager.launch_safe(emit, profile="x11")))
    x11.pack(side="left", padx=4)
    buttons.append(x11)
    session_controls = ttk.Frame(frame)
    session_controls.pack(fill="x", pady=(8, 0))
    session_label = tk.StringVar(value="Checking managed session")
    ttk.Label(session_controls, textvariable=session_label, style="Muted.TLabel", wraplength=440).pack(side="left")
    stop_button = ttk.Button(session_controls, text="Stop active session", command=stop_session, state="disabled")
    stop_button.pack(side="right")
    footer = ttk.Frame(recovery_page)
    footer.pack(fill="x")
    ttk.Button(launch_page, text="Official download page", command=lambda: webbrowser.open(DOWNLOAD_PAGE)).pack(anchor="w", pady=2)
    def show_diagnostics():
        append(json.dumps(manager.doctor(), indent=2))
        tabs.select(activity_page)
    ttk.Button(footer, text="Diagnostics", command=show_diagnostics).pack(side="left", padx=6)
    repair = ttk.Button(footer, text="Repair WebView2", command=lambda: (
        start(lambda emit: manager.repair_component("webview2", emit))
        if messagebox.askyesno("Repair WebView2", "Run Winetricks WebView2 installation in the managed prefix? This changes the prefix and may not work with every Proton version.") else None))
    repair.pack(side="left", padx=6)
    offline = ttk.Button(footer, text="Offline WebView2", command=lambda: (
        start(manager.prepare_webview) if messagebox.askyesno("Prepare WebView2", "Download and run Microsoft’s official x64 offline runtime installer in the managed prefix?") else None))
    offline.pack(side="left", padx=4)
    buttons.append(offline)
    buttons.append(repair)
    library = ttk.Frame(launch_page)
    library.pack(fill="x", pady=5)
    def link():
        directory = filedialog.askdirectory(title="Select existing Firestorm game folder")
        if directory and messagebox.askyesno("Link existing game", "Expose this folder to the official launcher? Its updater may modify the game files. No files are copied or moved by this application."):
            def task(emit):
                drive = manager.link_game(directory)
                emit("In the official launcher choose the expansion and locate the existing game at " + drive)
            start(task)
    def scan(emit):
        found = manager.discover_games()
        emit("Possible existing WoW folders (not verified Firestorm):")
        for item in found:
            emit(item)
        if not found:
            emit("None in standard locations. Use Link existing game to choose manually.")
    for label, action in (("Find existing games", lambda: start(scan)), ("Link existing game", link),
                          ("Create desktop shortcut", lambda: start(lambda emit: emit(str(manager.create_shortcut()))))):
        button = ttk.Button(library, text=label, command=action)
        button.pack(side="left", padx=2)
        buttons.append(button)
    diagnostic = ttk.Button(recovery_page, text="Export diagnostics",
                            command=lambda: start(lambda emit: emit("Report: " + str(manager.export_diagnostics()))))
    diagnostic.pack(anchor="w", pady=8)
    buttons.append(diagnostic)
    def inspect_connection():
        choice = messagebox.askyesnocancel("Game connection report", "Choose a game folder?\nYes: folder (including custom or nested installations)\nNo: select the actual game .exe, even if renamed")
        if choice is None:
            return
        directory = (filedialog.askdirectory(title="Select the game folder or its parent") if choice else
                     filedialog.askopenfilename(title="Select WoW executable", filetypes=[("Windows executable", "*.exe *.EXE"), ("All files", "*")]))
        if not directory:
            return
        try:
            data = inspect_game(directory)
            data["gaming_environment"] = gaming_environment_report()
            report = json.dumps(data, indent=2)
        except ValueError as exc:
            messagebox.showerror("Game connection report", str(exc))
            return
        except OSError:
            messagebox.showerror("Game connection report", "Unable to read selected storage. Check that it is mounted and accessible.")
            return
        # Keep this report separate from general activity logs, which can contain paths.
        dialog = tk.Toplevel(root)
        dialog.title("Game connection report")
        dialog.geometry("640x460")
        body = ttk.Frame(dialog, padding=12)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Read-only report. Review before sharing. No network or login test was performed.", wraplength=580).pack(anchor="w", pady=(0, 8))
        report_box = tk.Text(body, wrap="word", background=panel, foreground=text, relief="flat", padx=8, pady=8)
        report_box.insert("1.0", report)
        report_box.configure(state="disabled")
        report_box.pack(fill="both", expand=True)
        def copy_report():
            root.clipboard_clear()
            root.clipboard_append(report)
        ttk.Button(body, text="Copy report", command=copy_report).pack(side="left", pady=8)
        ttk.Button(body, text="Close", command=dialog.destroy).pack(side="right", pady=8)
    connection_button = ttk.Button(recovery_page, text="Game connection report", command=inspect_connection)
    connection_button.pack(anchor="w", pady=2)
    buttons.append(connection_button)
    def gaming_report():
        report = json.dumps(gaming_environment_report(), indent=2)
        root.clipboard_clear()
        root.clipboard_append(report)
        messagebox.showinfo("Gaming Mode report", "Copied a presence-only report. If Gaming Mode is black, check Steam shader pre-caching, disable nested Gamescope and try X11/software recovery. This does not confirm the cause. Generate from the affected session if possible.")
    ttk.Button(recovery_page, text="Copy Gaming Mode report", command=gaming_report).pack(anchor="w", pady=2)
    def direct_comparison_dialog():
        executable = filedialog.askopenfilename(title="Select your trusted Firestorm game executable",
                                                filetypes=[("Windows executable", "*.exe *.EXE"), ("All files", "*")])
        if not executable:
            return
        try:
            explicit_game_exe(executable)
        except (OSError, ValueError):
            messagebox.showerror("Direct game comparison", "Select a valid Windows PE game executable.")
            return
        dialog = tk.Toplevel(root)
        dialog.title("Direct game comparison")
        dialog.transient(root)
        dialog.grab_set()
        body = ttk.Frame(dialog, padding=16)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Choose a local Proton runner for this experiment only. The official launcher prefix and saved settings are not changed.", wraplength=480).pack(anchor="w", pady=(0, 8))
        selected = tk.StringVar(value=manager.settings["proton"] if Path(manager.settings["proton"]).is_absolute() else "")
        ttk.Combobox(body, textvariable=selected, values=manager.installed_runners(), width=42).pack(fill="x", pady=4)
        def browse():
            path = filedialog.askdirectory(parent=dialog, title="Choose folder containing proton")
            if path:
                selected.set(path)
        ttk.Button(body, text="Browse Proton", command=browse).pack(anchor="w", pady=4)
        def launch_test():
            runner = Path(selected.get()).expanduser()
            if not runner.is_absolute() or not (runner / "proton").is_file():
                messagebox.showerror("Direct game comparison", "Choose a local Proton directory containing proton.", parent=dialog)
                return
            if not messagebox.askyesno("Run direct comparison?", "Close the official launcher and other game sessions first. Run only a trusted game executable. The game may write its own settings, and Proton may download runtime components. A separate test prefix will be used. Continue?", parent=dialog):
                return
            dialog.destroy()
            start(lambda emit: manager.direct_game_comparison(executable, runner, emit), save_preferences=False)
        ttk.Button(body, text="Run comparison", command=launch_test, style="Primary.TButton").pack(side="left", pady=8)
        ttk.Button(body, text="Cancel", command=dialog.destroy).pack(side="right", pady=8)
    comparison_button = ttk.Button(recovery_page, text="Direct game comparison", command=direct_comparison_dialog)
    comparison_button.pack(anchor="w", pady=2)
    buttons.append(comparison_button)
    def profile_report():
        report = json.dumps(manager.play_profile_report(), indent=2)
        root.clipboard_clear()
        root.clipboard_append(report)
        messagebox.showinfo("Play profile report", "Copied saved Normal/Safe/X11 profile comparison. Save settings before generating this report.")
    ttk.Button(recovery_page, text="Copy Play profile report", command=profile_report).pack(anchor="w", pady=2)
    def graphics_check(emit):
        report = manager.graphics_report()
        emit(json.dumps(report, indent=2))
    graphics_button = ttk.Button(recovery_page, text="Check host graphics", command=lambda: start(graphics_check, save_preferences=False))
    graphics_button.pack(anchor="w", pady=2)
    buttons.append(graphics_button)
    updates = ttk.Frame(launch_page)
    updates.pack(fill="x", pady=4)
    def steam_setup():
        try:
            target = manager.steam_entry()
            root.clipboard_clear()
            root.clipboard_append(str(target))
            append("Steam native shortcut: " + str(target))
            messagebox.showinfo("Add Firestorm to Steam", "The executable path has been copied. In Steam, choose Add a Non-Steam Game, browse to this file, and leave forced compatibility disabled. Firestorm manages its own Proton session.\n\n" + str(target))
        except (OSError, RuntimeError, ValueError) as exc:
            messagebox.showerror("Steam setup", str(exc))
    steam_button = ttk.Button(updates, text="Steam shortcut", command=steam_setup)
    steam_button.pack(side="left", padx=4)
    buttons.append(steam_button)
    def check_update(emit):
        found = manager.check_updates(preview=True)
        if found:
            emit("Wrapper update available: " + found["version"] + "\n" + found["page"])
        else:
            emit("No newer compatible published wrapper package found.")
    check_button = ttk.Button(updates, text="Check wrapper updates", command=lambda: start(check_update))
    check_button.pack(side="left", padx=4)
    buttons.append(check_button)
    ttk.Button(updates, text="Open releases", command=lambda: webbrowser.open(RELEASE_PAGE)).pack(side="left")
    def save_settings():
        start(lambda emit: emit("Compatibility settings saved."))
    save_button = ttk.Button(settings_page, text="Save settings", command=save_settings, style="Primary.TButton")
    save_button.pack(anchor="w", pady=12)
    buttons.append(save_button)
    root.protocol("WM_DELETE_WINDOW", close)
    refresh()
    if initial_message:
        append(initial_message)
        tabs.select(activity_page)
    elif not first_run:
        tabs.select(settings_page)
    if smoke:
        # Real Tk widgets and layout, no external processes or account access.
        root.update_idletasks()
        root.update()
        assert root.winfo_ismapped()
        for page in (launch_page, settings_page, recovery_page, activity_page):
            tabs.select(page)
            root.update_idletasks()
            root.update()
            assert page.winfo_ismapped()
        assert all(button.winfo_exists() for button in buttons)
        root.destroy()
        print("GUI smoke test passed.")
        return
    poll()
    refresh_session()
    if quick:
        def direct_open():
            nonlocal quick_active
            if not manager.launcher():
                append("First-time setup required. Select Open official launcher to install.")
                return
            quick_active = True
            start(manager.launch)
            if busy:
                root.iconify()
            else:
                quick_active = False
        root.after(0, direct_open)
    if first_run:
        root.after(0, lambda: install_official(open_after=True))
    root.mainloop()

def quick_launch(manager, emit=print, settings_ui=gui):
    """No Tk window for normal installed launches. Only show setup or errors."""
    if not manager.launcher():
        settings_ui(manager, first_run=True)
        return
    try:
        manager.launch(emit)
    except SessionBusy:
        message = "Firestorm is already running or performing setup. Close the existing session normally, or use Stop active session if available."
        emit(message)
        settings_ui(manager, initial_message=message)
    except SessionStopped as exc:
        emit(str(exc))
    except Exception as exc:
        emit("Firestorm: " + str(exc))
        settings_ui(manager, initial_message="Launch failed: " + str(exc))

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proton", help="GE-Proton, version name, or absolute Proton path")
    parser.add_argument("--webview", choices=["default", "software", "x11", "opengl", "debug"])
    parser.add_argument("--gamemode", choices=["on", "off"])
    parser.add_argument("--mangohud", choices=["on", "off"])
    parser.add_argument("--gamescope", choices=["on", "off"])
    parser.add_argument("--resolution")
    parser.add_argument("--play-profile", choices=PLAY_PROFILES, help="Persist a Normal, Safe or X11 Play mode.")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("gui")
    commands.add_parser("quick-launch", help="Open the installed official launcher without a Linux window.")
    commands.add_parser("controlled-launch", help="Open with the optional visible recovery controller.")
    commands.add_parser("gui-smoke", help=argparse.SUPPRESS)
    safe = commands.add_parser("safe-launch")
    recover = safe.add_mutually_exclusive_group()
    recover.add_argument("--opengl", action="store_true", help="Use WineD3D OpenGL for this session; not recommended for gameplay.")
    recover.add_argument("--x11", action="store_true", help="Use XWayland and software WebView2 for this session.")
    commands.add_parser("prepare-webview")
    commands.add_parser("acquire-proton")
    commands.add_parser("export-diagnostics")
    connection = commands.add_parser("connection-report", help="Read-only game portal and build information; no network requests.")
    connection.add_argument("game_directory", help="Game folder, parent folder, or exact WoW executable")
    commands.add_parser("gaming-report", help="Privacy-filtered Steam/Gamescope environment presence report.")
    comparison = commands.add_parser("direct-game-comparison", help="Explicit direct UMU game test in a separate runner-specific prefix.")
    comparison.add_argument("executable")
    comparison.add_argument("--runner", required=True, help="Absolute local Proton directory")
    commands.add_parser("status")
    commands.add_parser("session-status", help="Inspect the managed session lock without signalling processes.")
    stop = commands.add_parser("stop-session", help="Request stop of the current recoverable managed launch.")
    stop.add_argument("--confirm", action="store_true", required=True, help="Confirm interruption of the current managed session.")
    commands.add_parser("doctor")
    commands.add_parser("play-profile-report", help="Compare saved Normal/Safe/X11 configuration without running a game.")
    commands.add_parser("graphics-report", help="Optional bounded host Vulkan probe; no raw output.")
    update = commands.add_parser("check-updates")
    update.add_argument("--preview", action="store_true")
    install = commands.add_parser("install")
    install.add_argument("--file", help="Official installer already downloaded")
    modes = install.add_mutually_exclusive_group()
    modes.add_argument("--passive", action="store_true", help="Tauri NSIS passive install with progress window.")
    modes.add_argument("--interactive", action="store_true", help="Show the official installer wizard.")
    install.add_argument("--no-proton-download", action="store_true", help="Use the selected runner without acquiring the pinned version.")
    install.add_argument("--reinstall", action="store_true", help="Explicitly rerun the official installer even when installed.")
    install.add_argument("--skip-webview", action="store_true", help="Diagnostic only: do not prepare WebView2.")
    commands.add_parser("launch")
    commands.add_parser("open", help="Install if missing, then open official launcher.")
    commands.add_parser("runners")
    scan = commands.add_parser("scan-games")
    scan.add_argument("roots", nargs="*")
    link = commands.add_parser("link-game")
    link.add_argument("path")
    commands.add_parser("shortcut")
    commands.add_parser("steam-entry", help="Create native executable for manual Steam library addition.")
    repair = commands.add_parser("repair")
    repair.add_argument("component", choices=sorted(COMPONENTS))
    select = commands.add_parser("select")
    select.add_argument("path")
    args = parser.parse_args()
    try:
        if args.command == "connection-report":
            try:
                print(json.dumps(inspect_game(args.game_directory), indent=2))
            except ValueError as exc:
                parser.exit(1, str(exc) + "\n")
            except OSError:
                parser.exit(1, "Cannot read selected game storage. Check mount and permissions.\n")
            return 0
        if args.command == "gaming-report":
            print(json.dumps(gaming_environment_report(), indent=2))
            return 0
        if args.command == "direct-game-comparison":
            Manager().direct_game_comparison(args.executable, args.runner)
            return 0
        manager = Manager()
        if args.play_profile is not None:
            manager.settings["play_profile"] = args.play_profile
            manager.save()
        if args.proton is not None:
            manager.settings["proton"] = args.proton
            manager.save()
        if args.webview is not None:
            manager.settings["webview"] = args.webview
            manager.save()
        if args.gamemode is not None:
            manager.settings["gamemode"] = args.gamemode
            manager.save()
        for key in ("mangohud", "gamescope", "resolution"):
            value = getattr(args, key)
            if value is not None:
                manager.settings[key] = value
                if key == "resolution":
                    manager.resolution()
                manager.save()
        if args.command == "check-updates":
            print(json.dumps(manager.check_updates(args.preview), indent=2))
        elif args.command == "quick-launch":
            quick_launch(manager)
        elif args.command == "controlled-launch":
            gui(manager, quick=True)
        elif args.command == "gui-smoke":
            gui(manager, smoke=True)
        elif args.command == "acquire-proton":
            print(manager.acquire_recommended())
        elif args.command == "prepare-webview":
            manager.prepare_webview()
        elif args.command == "safe-launch":
            manager.launch_safe(profile="opengl" if args.opengl else ("x11" if args.x11 else "software"))
        elif args.command == "export-diagnostics":
            print(manager.export_diagnostics())
        elif args.command == "doctor":
            print(json.dumps(manager.doctor(), indent=2))
        elif args.command == "play-profile-report":
            print(json.dumps(manager.play_profile_report(), indent=2))
        elif args.command == "graphics-report":
            print(json.dumps(manager.graphics_report(), indent=2))
        elif args.command == "scan-games":
            print(json.dumps(manager.discover_games(args.roots or None), indent=2))
        elif args.command == "link-game":
            print("Locate existing game in the official launcher at " + manager.link_game(args.path))
        elif args.command == "shortcut":
            print(manager.create_shortcut())
        elif args.command == "steam-entry":
            print(manager.steam_entry())
        elif args.command == "runners":
            print(json.dumps(manager.installed_runners(), indent=2))
        elif args.command == "repair":
            manager.repair_component(args.component)
        elif args.command == "session-status":
            print(json.dumps(manager.session_status(), indent=2))
        elif args.command == "stop-session":
            record = manager._active_session_record()
            if not record or not manager.request_background_stop(record["token"]):
                raise RuntimeError("No recoverable managed session. Close the original session normally.")
            print("Stop requested; wait for session-status to become idle.")
        elif args.command == "status":
            print(json.dumps(manager.status(), indent=2))
        elif args.command == "install":
            manager.install(args.file, passive=args.passive, prepare=not args.skip_webview,
                            silent=not (args.passive or args.interactive), acquire=not args.no_proton_download,
                            reinstall=args.reinstall)
        elif args.command == "open":
            manager.open_official()
        elif args.command == "launch":
            manager.launch()
        elif args.command == "select":
            manager.select_launcher(args.path)
        else:
            gui(manager)
    except Exception as exc:
        print("Firestorm: " + str(exc), file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    sys.exit(main())
