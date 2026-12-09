# Firestorm Linux 2.0.1 — connection diagnostics

Adds a read-only **Game connection report** under Firestorm Linux Settings → Recovery and the `connection-report` CLI command. Select the folder containing the game executable. The report includes recognized executable names, allowlisted portal settings and active build metadata. It excludes account configuration and full paths, and does not modify game files or contact authentication servers.

The genuine official launcher, existing compatibility prefix, Proton preferences, shortcuts and game installation are preserved. The archive member contract is unchanged for upgrades from 2.0.0.

## Known limitations

Issue #2: Steam Deck installation, launcher, game downloading and startup were independently reported working with 2.0.0; server authentication failed with BLZ51901016. This update provides diagnostic assistance only. The cause is not established. Issue #3 remains open pending reporter confirmation. Native FUSE, Steam client integration, official self-updates and game patching have not been independently qualified.

Review reports before sharing. Do not post complete WTF files or authentication data.
