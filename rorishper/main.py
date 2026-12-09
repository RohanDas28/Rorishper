"""Application entry point module for Rorishper."""

from __future__ import annotations

import sys

from rorishper.app.application import run_application


def main(argv: list[str] | None = None) -> int:
    return run_application(argv)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
