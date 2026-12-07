# Firestorm Native Linux Launcher 2.0.0

## A new architecture

The original Windows Firestorm launcher runs through a dedicated UMU/GE-Proton prefix, with the official interface, account flow and expansion management. Normal Play launches directly; a separate Linux Settings application is available for compatibility, setup, recovery and activity logs. The integration does not reproduce the legacy native addon catalogue. Features provided by the official launcher depend on the upstream program.

## Downloads and installation

Choose one distribution format. All install the same user-local wrapper.

- `firestorm-linux-2.0.0.pyz` — run with Python 3.
- `Firestorm-Linux-2.0.0-x86_64.AppImage` — chmod +x and run; use APPIMAGE_EXTRACT_AND_RUN=1 if needed.
- `firestorm-hybrid-2.0.0.tar.gz` — extract and run sh install.sh.

Verify the matching SHA-256 file before executing. These are thin installers, not bundled Proton or Python distributions. Host Python 3.10+, Tkinter and suitable Linux runtime dependencies are required.

## Changes since 1.0.1

- Genuine official launcher rather than a duplicate API-driven frontend.
- Guided first-time setup, tested GE-Proton selection and Microsoft WebView2 preparation.
- Windowless direct Play shortcut, independent Linux Settings and wrapper updater.
- Optional scoped session recovery, diagnostics and existing game-folder linking.
- Stable native executable for manual Steam library addition.
- Checksummed installer packages, explicit wrapper upgrades and rollback.
- Separate version 2 prefix; no automatic migration of credentials or deletion of version 1 files.

## Validation boundaries

The maintainer confirmed Alpha 16 launcher and WoW gameplay on CachyOS, and confirmed the simplified RC2 installation/direct startup. RC2 automated core, packaging, desktop, upgrade and AppImage extract-and-run checks passed. The 2.0.0 final-version packages must pass their own CI and smoke test before publication. Steam client execution, official launcher self-update, official game patching, other Linux distributions and native FUSE mounting have not been independently verified. Issue #3 is addressed architecturally by using the genuine login flow, but the original reporter has not confirmed resolution.

## Upgrade and fallback

Close Firestorm before upgrading. Existing managed settings, game folders and prefix remain intact. Keep the known-working Alpha 16 and RC2 packages. Source snapshots are available on fallback-v2-alpha16 and fallback-v2-rc2. The installed updater retains the previous wrapper for rollback. Version 1.0.1 releases remain unchanged.

Unofficial community project, not affiliated with Firestorm or Blizzard. No proprietary game files or artwork distributed.
