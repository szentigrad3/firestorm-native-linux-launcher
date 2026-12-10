# Firestorm Linux 2.0.3 — development candidate

Recognizes versioned World of Warcraft executable names and accepts explicitly selected renamed PE executables for read-only diagnostics without exporting unknown filenames. Adds a Steam/Gamescope environment presence report and an opt-in Recovery UI and CLI direct UMU game comparison with a separate per-runner prefix, no WebView2 or performance wrappers and explicit game-directory exposure. Official launcher startup and default runner remain unchanged. Direct game testing may write game configuration; use only an existing trusted Firestorm client. No confirmed fix for the Gaming Mode dark window, BLZ51901016 or BLZ51903006. Physical Steam Deck testing pending.

The comparison can be stopped from the existing session controller. Its runner selection does not save or overwrite the official launcher's preferences. Exact 2.0.2 upgrade and rollback validation is included in CI.
