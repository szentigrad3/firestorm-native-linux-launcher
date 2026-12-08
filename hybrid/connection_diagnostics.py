#!/usr/bin/env python3
"""Standalone entry point for the installed launcher's read-only connection report."""
import sys
from launcher import inspect_game, portal_value, main

if __name__ == "__main__":
    sys.argv.insert(1, "connection-report")
    sys.exit(main())
