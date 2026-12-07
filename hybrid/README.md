# Firestorm Hybrid 2.0 alpha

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

Not yet validated: live installer URL, official installation, login, launcher self-update, expansion updates, game launch, and Wayland/X11 integration. No public release until these pass. The initial GUI uses Tkinter to minimize dependencies and enable headless core tests; it is not the final polished interface.
