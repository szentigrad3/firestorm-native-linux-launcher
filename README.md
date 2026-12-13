# Firestorm Native Linux Launcher 2.0

Unofficial Linux integration for the original Windows [Firestorm launcher](https://firestorm-servers.com). Version 2 uses the genuine launcher inside a managed UMU/GE-Proton environment rather than recreating its account, expansion and update interfaces.

**Status: [2.0.4 is published and stable](https://github.com/szentigrad3/firestorm-native-linux-launcher/releases/tag/v2.0.4).** Steam Deck community testing has confirmed normal Steam-shortcut launch through Midnight character selection. Alpha 16 has been confirmed working by the maintainer on CachyOS, including World of Warcraft gameplay. The known-working build is preserved on [fallback-v2-alpha16](https://github.com/szentigrad3/firestorm-native-linux-launcher/tree/fallback-v2-alpha16). The simplified RC2 startup and installer were also confirmed on CachyOS; the exact tested source is retained on [fallback-v2-rc2](https://github.com/szentigrad3/firestorm-native-linux-launcher/tree/fallback-v2-rc2). Legacy 1.0.1 releases remain available and unchanged.

## Installation

Development builds are available from [GitHub Actions](https://github.com/szentigrad3/firestorm-native-linux-launcher/actions) (GitHub sign-in may be required). Public releases are on the [Releases page](https://github.com/szentigrad3/firestorm-native-linux-launcher/releases).

Three packaging formats share the same installer and managed data:

- Single-file Python archive: run `python3 firestorm-linux-2.0.4.pyz`.
- Standard tar.gz: extract it and run `sh install.sh`.
- x86-64 AppImage: make executable and run it, or set `APPIMAGE_EXTRACT_AND_RUN=1` to avoid FUSE.

Verify the accompanying SHA-256 checksum before running downloaded packages. All three install the user-local Linux wrapper. They do not bundle the proprietary launcher, game files, or Proton.

## Requirements

- Modern x86-64 Linux distribution with working graphics drivers and Vulkan for normal Proton gameplay.
- Python 3.10+ with current security fixes and Tkinter, including for the thin AppImage.
- Distribution-provided UMU recommended. A supported user-local UMU fallback is available where host namespace policy permits.
- Storage for the compatibility environment and your selected game expansion.

CachyOS/Arch users can install prerequisites with `sudo pacman -Syu --needed python tk umu-launcher` where those packages are available. The wrapper itself never invokes sudo.

## First run

Open **Firestorm (Play)**. On a new installation, the settings window offers setup for confirmation. The wrapper prepares GE-Proton11-17 and Microsoft WebView2, then installs the official launcher. Sign in and select your expansion within Firestorm itself.

On subsequent runs, **Firestorm (Play)** opens the official launcher without creating a Linux settings window. Open **Firestorm Linux Settings** only for compatibility changes or recovery. The optional controlled-launch command retains the visible/minimized session controller when required. Add the stable executable `~/.local/share/firestorm-hybrid-app/firestorm-play` to Steam manually as a non-Steam game, without forcing Steam compatibility.

## Steam Deck — community-confirmed startup (2.0.3)

A Steam Deck user [reported success through Midnight character selection](https://github.com/szentigrad3/firestorm-native-linux-launcher/issues/2#issuecomment-7596855480) on 10 December 2026 UTC after following this sequence:

1. Update the Linux wrapper to 2.0.3 using **Firestorm Linux Updates**, or install the current release.
2. Close Firestorm. In **Firestorm Linux Settings → Compatibility**, choose **Use recommended**, then **Save settings**. The recommended runner for this release is GE-Proton11-17. If it is not installed, prepare the recommended runtime first.
3. Exit Steam completely and reopen it.
4. Open Firestorm from the native non-Steam shortcut. Do not force Steam compatibility on this Linux shortcut.
5. Press Play in the official Firestorm launcher.

The reporter confirmed that the launcher opened, the game connected and character selection appeared. The exact reason for the recovery is unknown: updating, restoring recommended Proton and restarting Steam occurred together. Gaming Mode versus Desktop Mode and in-world gameplay have not yet been explicitly confirmed. This is a community-reported configuration, not a guarantee for every Steam Deck. If your current setup works, there is no need to change runners or use the experimental direct comparison.

## Existing installations and migration

Version 2 uses a separate managed prefix at `~/.local/share/firestorm-hybrid/prefix` by default. It does not automatically import credentials, delete or overwrite version 1 prefixes, or move game files. To reuse a game, select **Link existing game** in the native setup UI, then locate the mapped Windows drive in the matching expansion within the official launcher. Keep backups of settings and addons; official repair or patching can modify game files.

For existing 2.0 alpha and release-candidate users, close Firestorm before upgrading. Installing the newer wrapper preserves saved Proton settings, WebView profile, linked drives, game files, and prefix. Do not reinstall the Windows launcher merely to update the Linux wrapper.

## Troubleshooting

- Blank window: close the active session, use **Safe launch**, or check the installation status if the launcher has not yet been installed. X11 and OpenGL recovery are optional; OpenGL recovery affects the full session and is not recommended for gameplay.
- Frozen window: if launched from Settings or controlled-launch, restore the controller and use **Stop active session** with confirmation. For recoverable 2.0.4 windowless Play sessions, open a separate Settings window to see live session status and request Stop active session. Close normally whenever possible. Older sessions or setup operations without recovery support still require normal closure.
- Diagnostics: use **Export diagnostics** for a limited report. Review local raw logs for personal data before sharing.
- Updates: **Firestorm Linux Updates** handles the wrapper, while the genuine Firestorm program handles its own launcher and game updates.

## Validation and limitations

Automated checks cover package reproducibility, installer/upgrade/rollback behavior, prefix preservation, desktop shortcuts, process recovery, and real graphical controller smoke tests. AppImage installation and upgrade passed in extract-and-run mode. Alpha 16 official dashboard and gameplay, and RC2 installation and direct startup, are maintainer-confirmed on CachyOS. Steam-client shortcut launch through Midnight character selection is community-confirmed on Steam Deck with 2.0.3; Gaming Mode and in-world gameplay await explicit confirmation. Official launcher self-update, game patching and native FUSE mounting remain unverified. Other distribution gameplay has not been independently qualified. The v1 native addon catalogue is not reproduced by the hybrid wrapper; availability of equivalent features depends on the official launcher.

See [release notes](RELEASE_NOTES_2.0.4.md) and [hybrid/README.md](hybrid/README.md) for technical commands and historical development notes.

## Disclaimer

Unofficial community project, not affiliated with or endorsed by Firestorm or Blizzard Entertainment. No game files or proprietary artwork distributed. Wine is not a security sandbox. Use at your own risk.

## Connection report (2.0.1)

The published 2.0.1 release includes a read-only game connection report under Settings → Recovery. It helps investigate portal and build information without modifying the game or testing authentication. The Steam Deck reporter confirmed installation, official launcher, downloads and game startup in 2.0.0, but reported a connection error. The diagnostic does not itself repair authentication. See the Steam Deck section above for the subsequent 2.0.3 success report.

## Version 2.0.2

Version 2.0.2 accepts a game folder, its parent (bounded search) or the executable itself for connection reports. If more than one installation is found, select the intended executable. Custom and mounted storage directories are supported; the volume must be mounted and readable. The Compatibility tab discovers local Steam library Proton installations and offers Browse Proton and Refresh list. The saved runner is not proof of the runner actually active in a game. Close Firestorm before changing compatibility settings. Selecting an alternate runner can change prefix compatibility; the tested recommended GE-Proton remains the default for new setup. At that release, the Midnight authentication and realm-list errors were still unresolved; see the subsequent 2.0.3 report.
 
## Version 2.0.3

Recovery now accepts renamed executable selections and offers a Gaming Mode presence report. Direct game comparison is an opt-in experiment using a separate prefix for each selected local Proton path. Close the official launcher and any other game session first. The game may modify its own files; only run a trusted client. This does not perform an update or authenticate on your behalf. The official launcher remains the normal Play route. A Steam Deck reporter subsequently reached character selection after updating and restoring the recommended runner. This does not establish a specific code-level authentication or Gaming Mode fix.

## Version 2.0.4

An opt-in saved Play mode (Normal, Safe or X11) lets users retain the existing Safe launch behavior for the usual desktop and Steam shortcuts. Normal remains the default. Select Proton and Play mode in Compatibility, save settings, then use normal Play. Safe disables optional performance wrappers and uses software WebView2 without changing the existing prefix. X11 additionally needs an X display; OpenGL is still temporary recovery only. Recovery offers a saved-profile comparison and optional host graphics check. See [issue #3](https://github.com/szentigrad3/firestorm-native-linux-launcher/issues/3) for the reporter's working Proton Experimental + Safe launch setup. No general black-screen fix is confirmed. The revised 2.0.4 candidate passed all seven CI jobs, including exact 2.0.3 upgrade and rollback, and the maintainer confirmed it works on CachyOS.

### Managed background session recovery

Normal Play retains the existing exclusive prefix lock. Duplicate Play attempts now explain that Firestorm is already running. Settings displays live session status and offers Stop active session for recoverable 2.0.4 launches. A confirmed stop is a cooperative request to the original controller, which signals only its own process group. Older sessions and setup operations without a recovery record must be closed normally; the lock is never removed or forcibly bypassed. Close normally whenever possible, and wait until status is idle before restarting. CLI: `launcher.py session-status` and `launcher.py stop-session --confirm` (using the installed wrapper). This does not guarantee termination of detached processes outside the managed group.
