# Firestorm Hybrid 2.0.3

Stable release: 2.0.3 (published). RC2 direct startup was confirmed by the maintainer on CachyOS. Normal Play starts without a Linux window; first-run setup and launch errors show the compact tabbed settings UI. The prior RC1 behavior is retained as the optional `controlled-launch` mode. Alpha 16 has been confirmed by the maintainer to install, render the official dashboard and run World of Warcraft on CachyOS. AppImage installation and upgrade passed in extract-and-run CI. The final-version source preserves the known-working Proton and WebView configuration; it does not change the official launcher or game runtime. See the [project installation and migration guide](../README.md) for current instructions.

The remaining sections are chronological development notes. Earlier statements about missing tests or experimental defaults describe their respective historical versions, not current status. Steam shortcut launch through Midnight character selection is [community-confirmed on Steam Deck](https://github.com/szentigrad3/firestorm-native-linux-launcher/issues/2#issuecomment-7596855480) after updating to 2.0.3, selecting the recommended Proton and fully restarting Steam. The exact cause of recovery is unknown. Gaming Mode versus Desktop Mode and in-world gameplay remain unconfirmed. Real official launcher self-update and game patching remain unverified.

# Historical alpha development notes

Experimental Linux frontend for the unmodified official Windows launcher. Legacy releases remain untouched. Authentication, updates and game downloads are delegated to the official program, not replicated.

Requirements: Python 3.10+, Tkinter for the graphical interface, and umu-run (install from your distribution). On CachyOS/Arch, check package availability for python, tk and umu-launcher.

Run from the repository root:
```sh
python3 hybrid/launcher.py status
python3 hybrid/launcher.py
```

Use the official download page and Local installer if the automatic download endpoint is unavailable. The installer must be downloaded from Firestorm, not an unofficial mirror. The PE header check is not publisher signature verification. The installer runs with ordinary user privileges; Wine is not a security sandbox.

The new prefix lives under XDG_DATA_HOME/firestorm-hybrid (default ~/.local/share/firestorm-hybrid). Existing v1 installations are not migrated or deleted. If automatic executable detection fails, select the installed launcher EXE inside prefix/drive_c. Set the Proton field to GE-Proton or a compatible installed Proton path. Logs are local; review and redact them before sharing.

Tests: python3 -m unittest discover -s hybrid -v

The official download page links to the Tauri installer at https://app-cdn.firestorm-servers.com/launcher-tauri/Firestorm%20Launcher%20Setup.exe . The link is confirmed from the site, but its binary has not been downloaded or executed during development.

Not yet validated: live installer download, official installation, login, launcher self-update, expansion updates, game launch, and Wayland/X11 integration. No public release until these pass. The initial GUI uses Tkinter to minimize dependencies and enable headless core tests; it is not the final polished interface.

## Alpha 2 compatibility

UMU manages automatic GE-Proton downloads when the Proton field is GE-Proton. An empty value selects UMU's default. The runner selector also lists discovered local Proton installations. For stable testing, prefer a specific installed Proton version.

If the official launcher shows a blank window, try the software WebView profile (disables browser GPU acceleration only). Debug enables UMU and Proton logging. Neither option disables web security or certificate checks.

Optional WebView2 repair runs through the same managed UMU prefix, only on explicit request:
```sh
python3 hybrid/launcher.py --webview software launch
python3 hybrid/launcher.py --webview debug launch
python3 hybrid/launcher.py repair webview2
python3 hybrid/launcher.py runners
```
WebView2 installation or rendering can still fail under Wine/Proton. This is a recovery mechanism, not a verified fix. The official updater is responsible for updating the installed Windows executable; known launcher filenames are rediscovered in standard application directories if the saved executable disappears. Ambiguous discoveries require manual selection.

References: https://firestorm-servers.com/en/welcome/play and https://man.archlinux.org/man/umu.1.en .

## Alpha 3: reuse an existing game

Firestorm officially supports linking existing full clients: https://firestorm-servers.com/en/news/post/554 .

1. Initialise the new managed prefix by installing the official launcher.
2. Close the official launcher.
3. Choose Find existing games or Link existing game. Discovery is bounded to standard locations; manually choose other paths. A recognised WoW executable does not establish that this is a Firestorm client.
4. Reopen the official launcher, choose the correct expansion, and locate the game at the displayed Windows drive letter (for example F:\).
5. Let the official launcher verify or update it. Its updater can change your game files, so keep backups of important settings/addons.

No game files are moved or copied by the wrapper. Drive mappings are persistent and existing mappings are not overwritten. This has not been verified through the official Windows file picker or updater yet.

CLI examples:
```sh
python3 hybrid/launcher.py scan-games ~/Games
python3 hybrid/launcher.py link-game "$HOME/Games/Firestorm"
python3 hybrid/launcher.py --gamemode on launch
python3 hybrid/launcher.py shortcut
```

GameMode is optional and wraps the whole UMU session; whether its effect reaches the game is a runtime test. Diagnostics report the presence of MangoHud, Gamescope and Vulkan tools but do not enable them. The desktop shortcut points to this source checkout and will need recreating if it moves.

## Alpha 4: diagnostics, performance and installation

Run `python3 hybrid/launcher.py doctor` for PCI GPU inventory, kernel, distribution, available runtime tools and distro-specific dependency guidance. This is a presence check, not a Vulkan benchmark. Install dependencies through trusted distribution or upstream packages; the wrapper does not invoke sudo.

Optional session-level GameMode, MangoHud and Gamescope controls are disabled by default. For example:
```sh
python3 hybrid/launcher.py --gamemode on --mangohud on launch
python3 hybrid/launcher.py --gamescope on --resolution 3840x2160 launch
```
Gamescope wraps the whole official launcher and its children, not just the game. These modes require live compatibility testing; turn them off if login, updater, or launch fails. Installer and compatibility repair do not use the performance wrappers.

Build a user-local distribution with `python3 hybrid/build_package.py`. GitHub Actions checks reproducibility and uploads the archive and SHA-256 file as a workflow artifact. This is a Python/Tkinter host-dependent package, not an AppImage. Extract the archive and run `sh install.sh`; it copies the wrapper into a stable per-user application directory and creates a desktop entry. Reinstalling the package replaces only the wrapper, preserving the managed prefix and game files. Do not run the installer as root. No automatic wrapper update or public release yet.

## Alpha 5: recovery and graphical validation

Safe launch uses software WebView rendering and temporarily disables performance wrappers without changing saved settings:
```sh
python3 hybrid/launcher.py safe-launch
python3 hybrid/launcher.py export-diagnostics
```
The exported JSON omits raw logs, account data, local paths and game names; it still contains hardware/OS details and should be reviewed before sharing. It is saved locally with restrictive permissions.

The package installer rejects root execution, serializes installation, refuses to replace the wrapper during an active managed session, syntax-checks the incoming file and retains one previous wrapper. Run `sh install.sh --rollback` from an extracted Alpha 5 or newer package to swap back to the previous wrapper. This does not roll back the Windows launcher, Proton, settings or game files. The installer depends on the standard Linux flock utility.

CI adds an Xvfb graphical smoke test, desktop-file validation and installation/reinstallation/rollback checks. These exercise the Linux frontend, not the official Windows authentication or updater. Live official launcher and game testing are still required.

## Alpha 6: official runtime investigation and update checks

The wrapper can check GitHub for newer compatible published packages:
```sh
python3 hybrid/launcher.py check-updates
python3 hybrid/launcher.py check-updates --preview
```
The check excludes drafts, incompatible asset formats and older releases. It does not install or execute downloaded updates automatically. The GUI checks preview releases on explicit request. Use the release page and package checksum before installing.

A community report on Firestorm's Spanish forum (Cataclysm, launcher 2.0.13/2.0.15) identifies GE-Proton11-1 as a working candidate for 2.0.15, and mentions WebView2, vcrun2022 and d3dcompiler_47. This is anecdotal, not our validation. Choose an already installed GE-Proton11-1 directory in the Proton selector or supply its absolute path. The wrapper does not adopt the reported sandbox-disabling flag, delete shared UMU runtime data, or kill unrelated Wine sessions.

The new runtime_probe.py downloads the official installer into a disposable prefix, attempts NSIS-style silent installation, and checks for a visible launcher window without entering credentials. CI runs a real Wine baseline, not Proton. On a Linux host with UMU, Xvfb and xdotool installed, the equivalent isolated probe is:
```sh
xvfb-run -a python3 hybrid/runtime_probe.py --runtime umu --output runtime-result
```
Use --proton /absolute/path/to/GE-Proton11-1 for a pinned test. This may download a runner/runtime through UMU. A matching window title is only a startup signal; it does not prove the browser rendered or authentication, self-update or game execution work. Silent installer support is an assumption being tested. No game data or account credentials are used.

## Alpha 8: installer failure isolation

The clean Wine 9 and pinned UMU 1.4.4 / GE-Proton11-17 runs both downloaded the same official installer successfully but returned installer exit code 2, without discovering an installed launcher. The Proton run detected no WebView2 runtime. This does not establish the root cause.

Try the explicit offline preparation action before installing Firestorm:
```sh
python3 hybrid/launcher.py prepare-webview
```
It downloads Microsoft's x64 Evergreen standalone runtime via its HTTPS download link and invokes /silent /install inside the same managed prefix. Existing detected WebView2 installations are not replaced. This is an experimental dependency preparation path, not a verified fix. See https://learn.microsoft.com/microsoft-edge/webview2/concepts/distribution .

CI now runs a second pinned Proton experiment using a fresh prefix and the offline runtime, and retains installer/launch logs alongside the structured results. These logs are from credential-free CI tests only. Never publish your own raw launcher logs without reviewing them. The official Firestorm installer remains unmodified, and no browser security options are disabled.

## Alpha 9: observe the installer

NSIS documents exit code 2 as a script abort (https://nsis.sourceforge.io/Docs/AppendixD.html). The Wine baseline log contains COM/RPC initialization errors, but it does not prove why Firestorm aborted. Tauri's upstream NSIS template supports /P passive installation (https://github.com/tauri-apps/tauri/blob/dev/crates/tauri-bundler/src/bundle/windows/nsis/installer.nsi). The official installer may use a customized template, so passive support is still under test.

```sh
python3 hybrid/launcher.py install --passive
xvfb-run -a python3 hybrid/runtime_probe.py --runtime umu --install-mode passive --output runtime-result
```

The probe captures installer window titles, optional screenshots, and a read-only 7-Zip archive listing if the respective tools are available. It never extracts or modifies the Windows installer. Use only a disposable display with no personal applications or account data. CI compares silent, offline WebView2 and passive installation separately. The recommended runner now recognizes GE-Proton11-17-x86_64 as well as GE-Proton11-17. Discovery also searches Firestorm-named per-user application folders.

## Alpha 10: verified official startup recipe

Run 47820182229, job 146632379586, confirmed the prepared fresh-prefix recipe with UMU 1.4.4 and GE-Proton11-17: Microsoft WebView2 158.0.4370.61 installation exit 0, official Firestorm installer exit 0, detected installed launcher and visible application window. The same job's unprepared control failed with exit 2. See https://github.com/szentigrad3/firestorm-native-linux-launcher/actions/runs/47820182229/job/146632379586 .

The normal GUI Install official launcher action now asks permission and performs the prepared installation automatically. The CLI install command uses the same silent installation recipe by default:
```sh
python3 hybrid/launcher.py --proton /absolute/path/to/GE-Proton11-17-x86_64 install
python3 hybrid/launcher.py launch
```
When automatic GE-Proton selection is configured and the tested version is found locally, the installer selects and saves its absolute path. Otherwise the selected UMU runner is used and the user is warned that the tested version is not installed. Explicit user runner choices remain unchanged. --interactive and --passive are alternate installer modes; --skip-webview is a diagnostic negative control, not recommended for normal installation.

The prepared startup experiment is now the required runtime CI check; unprepared and passive controls are informational, with their results retained. The probe additionally captures a settled unauthenticated launcher screenshot. Window detection is not proof of rendered content, authentication, self-updates or game execution; those remain release gates.

## Alpha 11: managed pinned Proton acquisition

The normal prepared installation now downloads GE-Proton11-17 for x86-64 if no matching installed runner is found and automatic GE-Proton selection is enabled. This uses the upstream GitHub release asset (598770705 bytes) and its pinned SHA-256 digest, with a private temporary staging directory, bounded extraction, Python's security-patched tarfile data filter, and atomic promotion. It checks for at least 8 GiB of free storage before downloading. Other explicit runner selections are not changed. Already-installed matching runners are reused by name and executable presence, not cryptographically reverified.

```sh
python3 hybrid/launcher.py acquire-proton
python3 hybrid/launcher.py install
python3 hybrid/launcher.py launch
```

The managed runner lives in the wrapper's data directory under runners/GE-Proton11-17-x86_64. Use `install --no-proton-download` to skip acquisition. UMU must still be installed separately; the wrapper does not request administrator privileges. Older unpatched Python versions without tarfile.data_filter must be upgraded for automatic acquisition. The runtime CI now exercises the production downloader against the genuine upstream archive, replacing the earlier shell extraction. Full archive compatibility and launcher rendering remain pending until that job completes.

## Alpha 11 package follow-up: wrapper updates

The user-local package now installs update.py beside launcher.py. From a normal installation, check or explicitly apply a newer compatible published release:

```sh
python3 ~/.local/share/firestorm-hybrid-app/update.py
python3 ~/.local/share/firestorm-hybrid-app/update.py --preview --apply
```

Use the actual XDG_DATA_HOME path if customized. Stable releases are selected by default; --preview opts into prereleases. --apply downloads only assets from this project's GitHub release path, validates the accompanying SHA-256, checks exact regular-file archive membership and the embedded wrapper version, then invokes the package installer. The existing installer locks prevent replacement during a managed session or concurrent installation, and a stale source hash prevents replacing a wrapper that changed during download. The checksum detects corruption; it is not an independently signed release. No automatic background update or new release is configured. Rollback restores the previous launcher.py only, not the updater, compatibility runtime or game.

This package-only follow-up deliberately retains Alpha 11's launcher version and does not change runtime-probe inputs while the live test is pending.

### Graphical update manager

The user-local installer adds a separate **Firestorm Linux Updates** application-menu entry. It opens the graphical wrapper updater with a stable-only default, an explicit preview checkbox, a manual check and an installation confirmation. Alternatively run `python3 ~/.local/share/firestorm-hybrid-app/update.py --gui`. No unattended update or official Firestorm account access is involved.

CI exercises the actual installed updater against a locally built release fixture (network bytes are mocked), including corrupted package rejection, refusal while a managed session is active, replacement, rollback and preservation of a prefix sentinel and settings. It also validates the updater desktop entry and opens its real Tk widgets under Xvfb. No public release is required for these tests.

### User-local UMU bootstrap

The installed desktop shortcut now starts through setup_runtime.py. If no system UMU is available, it offers to download the upstream 1.4.4 standalone zipapp (430080 bytes, pinned SHA-256) into Firestorm's private data directory. It validates the archive, copies only the regular umu-run zipapp, rewrites its Python shebang for the local interpreter and checks --version before atomic installation. System UMU takes precedence. No sudo, system package changes or shell profile edits are performed.

```sh
python3 hybrid/setup_runtime.py install-umu
python3 hybrid/setup_runtime.py doctor
python3 hybrid/setup_runtime.py start install
python3 hybrid/setup_runtime.py start launch
```

Use the installed copy of setup_runtime.py for packaged installations. The bootstrap does not supply host graphics drivers, Vulkan libraries, namespaces or other Linux runtime prerequisites. These still need distro support. The updater's exact file manifest now includes setup_runtime.py; no earlier preview package has been released publicly. The actual upstream zipapp is tested in the independent Managed UMU bootstrap workflow. Runtime probe inputs were left unchanged while the prepared launcher validation was running.

### Consolidated installed runtime verification

The corrected UMU zipapp bootstrap passed run 47823069858. The pinned production GE-Proton downloader and prepared launcher settled-window step passed in run 47821493908. The latter is not a content-rendering or login assertion.

The independent Installed Firestorm runtime workflow builds the distribution package, runs its normal user-local installer, then exercises the installed setup_runtime.py install-umu, start install, start status and start launch commands in a disposable CI environment. It requires the actual managed UMU and Proton paths, detected WebView2 versions, an installed launcher and a settled visible window. It collects credential-free logs and screenshots for inspection. It does not enter credentials, trigger an account action, download the game, or prove self-update behavior. The existing diagnostic probe is retained for failure isolation. Host prerequisites are installed on the disposable runner, not on users' computers.

### Verified rendered interface and packaged-host blocker

The completed pinned runtime run 47821493908 produced a screenshot of the actual Firestorm sign-in UI: logo, email/password inputs, account creation tab and Cloudflare widget in its verifying state. Rendering is confirmed; successful verification or authentication is not.

The first packaged integration run 47823703922 successfully installed UMU and downloaded/extracted Proton, but Steam Runtime 4's pressure-vessel failed at `bwrap: setting up uid map: Permission denied` before WebView2 could install. The standalone zipapp does not provision the Linux host's security policy. The new setup_runtime.py doctor namespace probe is diagnostic only. Prefer the distro UMU package and supported Bubblewrap/AppArmor profile on restricted systems. No sysctl or security policy is modified by the application. CI loads Ubuntu's shipped Bubblewrap profile if required on its disposable runner and verifies namespace operation before testing the package again. A later screenshot is captured without interacting with login or verification.

Evidence: https://github.com/szentigrad3/firestorm-native-linux-launcher/actions/runs/47821493908/artifacts/16060573027 and https://github.com/szentigrad3/firestorm-native-linux-launcher/actions/runs/47823703922 .

## Alpha 12: preserve existing installations and compare host runtime paths

The Ubuntu sandbox-profile retest stopped at the missing profile file check, before running Firestorm. The profile assumption has been removed. The installed-package test now compares the exact verified Ubuntu UMU packages and the standalone bootstrap in independent fresh CI runners using the normal XDG data location. Host namespace checks are diagnostic and no system security policy is altered. The native distribution UMU lane is expected to use a non-managed executable; the standalone lane must use the managed one. Both must use managed Proton, install WebView2 and Firestorm, and show a settled launcher window.

Repeating the default install command now preserves a detected official launcher and prepares missing WebView2 only. Launch it to use Firestorm's own updater. An explicit `install --reinstall` or GUI Local installer selection permits recovery installation. Known-path and saved executable discovery now validates the PE header. Runtime failures containing Bubblewrap permission errors provide targeted Linux host guidance while retaining the private log. No game files, existing settings or prefix contents are removed by these changes.

The screenshot from run 47821493908 proves UI rendering, not successful Cloudflare verification or login. The new packaged workflow retains later screenshots for review.

### Restricted-host preflight

UMU 1.4.4's Ubuntu Noble package includes its own `bwrap-userns-restrict-umu` AppArmor profile and a package post-install hook to reload AppArmor. The standalone zipapp does not provide this host policy. This is confirmed by the upstream packaging manifest at https://github.com/Open-Wine-Components/umu-launcher/blob/1.4.4/packaging/deb/ubuntu/noble/python3-umu-launcher.install .

The managed installed-runtime lane failed again at Bubblewrap's UID map setup, even at the normal XDG data location (run 47825033847). The desktop bootstrap and explicit runtime commands now stop before expensive downloads if the host reports both restricted AppArmor user namespaces and a failed Bubblewrap probe and no system UMU is available. Existing managed copies are covered too. Use a distribution-supported UMU package on these hosts; the application never modifies security settings. The standalone download/version check remains available independently of runtime execution. System UMU takes precedence and is not blocked by the generic Bubblewrap probe, since its packaged policy can apply differently. The distribution lane remains the reference for restricted systems.

## Alpha 13: real CachyOS validation and first-run recovery

A user test of Alpha 12 on CachyOS (KDE Wayland, AMD GPU) initially showed a blank window before the official launcher or WebView2 had been installed. The following explicit installation command completed sufficiently to display the original Firestorm games dashboard, including Midnight and Battle for Azeroth: Reforged:

```sh
python3 ~/.local/share/firestorm-hybrid-app/setup_runtime.py start --proton /path/to/GE-Proton11-17-x86_64 --webview software install
```

New installations now default to software WebView2 rendering, preserve the host display environment, and select an existing recommended Proton runner when available. Existing saved settings and prefixes are preserved. The normal software profile keeps Proton's game graphics path intact; the optional X11 recovery mode uses software WebView2 and an existing X display, while OpenGL recovery temporarily selects WineD3D for the entire session and is not recommended for gameplay. No browser security or certificate checks are disabled.

The Open official launcher button now offers installation when missing and opens it upon successful setup. The CLI equivalent is `start open`. Recovery options are `start safe-launch`, `start safe-launch --x11`, and `start safe-launch --opengl`. Close the current official session before switching profiles. Command-line preflight now also handles global options before the subcommand. Recreating the desktop shortcut uses the installed bootstrap if available.

The user's screenshot confirms the games dashboard renders on their hardware; game launch, patching, repair and self-update are not yet verified. Do not delete the existing prefix or reinstall the official launcher merely to update the Linux wrapper.

## Alpha 14: controlled session recovery

The native graphical wrapper now starts UMU in its own process session and exposes **Stop active session** while its owned child is running. Closing the wrapper during a managed runtime also offers the same explicit confirmation. It signals only the process group it created, first SIGTERM and then SIGKILL after a bounded grace period if the tracked child has not exited. It never runs global wineserver -k, pkill, or kills other Wine prefixes. Cancellation aborts the current install/launch sequence, rather than proceeding to the next installer. Do not stop a healthy game or updater unnecessarily; interruption may require official repair. Processes which independently detach from the original group are not guaranteed to be stopped, and other terminal-launched sessions are not controlled by the GUI. The control is unavailable during non-runtime operations such as downloads. CLI execution is unchanged.

Regression tests start actual local child processes, verify termination of the owned session and preservation of an unrelated process, and cover normal completion and idle stop. Existing settings, game files and the compatibility prefix are retained.

## Alpha 15: direct desktop launch

The installed package creates an additional **Firestorm (Play)** application-menu entry. It opens the existing official launcher using the saved runtime configuration; the native session controller is minimized but remains accessible for the stop and recovery controls. It closes automatically when the managed session exits successfully, and returns to the foreground with an error if launching fails. If Firestorm is not installed yet, it opens the normal setup interface instead of silently downloading anything. The original Firestorm Linux (Hybrid) setup entry and Firestorm Linux Updates entry remain available. No Steam configuration files are modified. To add Firestorm to Steam manually, use the system Python executable as a non-Steam application with launch options quoting the absolute installed setup_runtime.py path followed by `start quick-launch`. Do not enable Steam's forced compatibility tool for this native Python command. Steam launch itself has not been validated. CLI direct launch is `python3 ~/.local/share/firestorm-hybrid-app/setup_runtime.py start quick-launch`.

The new CI check validates the desktop entry and exercises the quick-launch GUI with a local fake launcher callback under a real Tk display. This is a controller lifecycle test, not a new official runtime or gameplay result. Alpha 14's regression and package checks passed.

## Alpha 16: native Steam entry

The package installs a stable executable at `~/.local/share/firestorm-hybrid-app/firestorm-play` (or the equivalent XDG data location). In Steam, use Add a Non-Steam Game, browse to this file, and leave forced Steam compatibility disabled. The entry launches the existing native recovery controller, which invokes UMU and the saved Firestorm Proton configuration. It does not create an additional prefix or modify Steam shortcut databases. The graphical Steam shortcut button copies the executable path and displays instructions; the CLI `start steam-entry` recreates it. The installer recreates the same stable path on upgrades. Tests exercise actual shell execution with spaces and quotes in paths, verify preservation of an unrelated Steam library fixture, and validate the installed executable before and after rollback. Actual launch from the Steam client and gameplay remain unverified.

## Single-file Linux installer (Alpha 16 distribution option)

The new `build_portable.py` produces `firestorm-linux-2.0.0-alpha.16.pyz` and its SHA-256 sidecar. Run `python3 firestorm-linux-2.0.0-alpha.16.pyz` for a confirmation dialog followed by installation and quick-launch, or add `--install` to install without opening Firestorm. The executable archive is a convenient single-file installer, not an AppImage or fully self-contained runtime. Host Python 3.10+, Tkinter, normal system tools and compatible UMU/graphics dependencies are still required. No FUSE mount is required. It embeds the ordinary package, verifies its checksum, and uses the same bounded package reader, install locks and stale-current-file check. Fresh installs refuse a concurrent existing installation. Equal or newer installed versions are preserved rather than downgraded. An existing prefix or game library is not copied or deleted.

The separate single-file CI workflow verifies reproducibility and actual installation, repeated setup, upgrade and newer-version preservation. Alpha 16 native Steam executable and normal install/rollback tests passed. Launching from the real Steam client, game execution and official updates remain user-test items.

## AppImage distribution (experimental)

The new `build_appimage.sh` produces an x86-64 Type 2 AppImage containing the same verified single-file installer. It is a thin installer AppImage: host Python 3.10+, Tk, UMU and graphics dependencies are still required, and the installed wrapper and managed prefix remain at their existing XDG locations. It does not bundle or redistribute proprietary Firestorm files or third-party Proton builds. The build uses checksum-pinned upstream appimagetool and Type 2 runtime artifacts; if the upstream continuous assets change, CI fails closed until the pins are reviewed. The CI test builds the actual AppImage and exercises installation and upgrade via APPIMAGE_EXTRACT_AND_RUN=1 without requiring FUSE. Actual desktop execution and native FUSE mounting remain separate validation items.

The single-file Python installer passed its complete installation/upgrade test in run 47830974579. AppImage validation is separate; do not assume success before that workflow completes.

## RC2: direct-first experience

Normal `quick-launch` uses the existing blocking managed launch path without initializing Tk. The process still holds the session lock and logs UMU output. No second window appears on successful installed launches. Missing installations open a settings dialog and request confirmation before downloading. Runtime errors open the Activity tab. Separate Firestorm Linux Settings offers dark tabbed compatibility, setup, recovery and activity controls and explicit Save settings. The optional `start controlled-launch` retains the previous minimized controller, including its scoped Stop active session action. For direct launches a separate settings process cannot stop the existing runtime; use the official window or normal desktop recovery. The existing runtime settings, prefix and Steam executable path are unchanged. The automated no-display test uses a local launch callback, not an official game session.

## Game connection report (2.0.1)

In Firestorm Linux Settings, open **Recovery → Game connection report** and choose the directory containing the game executable. Copy the resulting JSON after reviewing it. The CLI equivalent is:

```sh
python3 ~/.local/share/firestorm-hybrid-app/launcher.py connection-report /path/to/game
```

The report reads only recognized game executable names, active build entries and allowlisted portal values in recognized WTF files. Other portal values are redacted; account settings, full paths and arbitrary config lines are not included. It does not contact a server, test login, change files or identify the correct portal for an expansion. This diagnostic is intended to help investigate BLZ51901016 and CAS errors, not to claim a fix for them.

## Game connection report (2.0.2)

Choose a parent directory, the exact game directory, or the actual WoW executable. Parent searches are bounded and reject ambiguous installations. A retail-style parent `.build.info` may be read; full file paths and account data are not exported. Select an accessible Linux path, not a Windows drive-letter path. Compatibility offers Browse Proton and Refresh list for local Proton directories, including Steam libraries on mounted storage. Local detection does not certify a runner's compatibility. No authentication or network changes are made.

## Experimental direct game comparison (2.0.3)

In Settings → Recovery choose Direct game comparison, select your trusted actual game executable and a local Proton directory, then confirm. The test uses an isolated prefix under game-comparison and the existing managed session lock; Stop active session targets only its owned process group. Saved launcher settings are not changed. The game itself may write to its game directory. The equivalent command is `python3 ~/.local/share/firestorm-hybrid-app/setup_runtime.py start direct-game-comparison /path/to/game.exe --runner /path/to/Proton`. This is not a replacement for official installation and updates.
