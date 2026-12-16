"""Application entry point module for Rorishper."""

from __future__ import annotations

import sys

from rorishper.app.application import run_application as main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
