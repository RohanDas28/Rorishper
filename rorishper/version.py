"""Single-source-of-truth version reader backed by version.json."""

from __future__ import annotations

import json
from pathlib import Path
import sys


def _version_file_candidates() -> tuple[Path, ...]:
    if getattr(sys, "frozen", False):
        app_dir = Path(sys.executable).resolve().parent
        bundle_dir = Path(getattr(sys, "_MEIPASS", app_dir))
        return (app_dir / "version.json", bundle_dir / "version.json")
    repo_root = Path(__file__).resolve().parent.parent
    return (repo_root / "version.json",)


def load_version_info() -> dict[str, str]:
    """Read version metadata from version.json."""
    info: dict[str, str] = {
        "version": "0.0.0",
        "commit": "",
        "release_date": "",
        "description": "",
    }
    for candidate in _version_file_candidates():
        if candidate.is_file():
            try:
                loaded = json.loads(candidate.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    for k, v in loaded.items():
                        info[str(k)] = "" if v is None else str(v)
                    break
            except Exception:
                continue
    return info


def get_version() -> str:
    """Return the authoritative application version string from version.json."""
    return load_version_info().get("version", "0.0.0").strip() or "0.0.0"
