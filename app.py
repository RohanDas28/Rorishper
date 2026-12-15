"""
Rorishper application entry point and dependency bootstrapper.

Preserves compatibility with existing launcher scripts (run.bat, launch.vbs)
while ensuring PySide6 and runtime dependencies are available.
"""

from __future__ import annotations

import ctypes
import importlib
import importlib.util
import os
from pathlib import Path
import subprocess
import sys

APP_DIR = Path(__file__).resolve().parent
REQUIREMENTS_FILE = APP_DIR / "requirements.txt"


def _set_app_user_model_id() -> None:
    if os.name == "nt":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("rohandas.rorishper.app.1.0")
        except Exception:
            pass


def _show_error_box(title: str, message: str) -> None:
    if os.name == "nt":
        try:
            ctypes.windll.user32.MessageBoxW(None, message, title, 0x00000010)
            return
        except Exception:
            pass
    print(f"{title}: {message}", file=sys.stderr)


def _missing_core_modules() -> list[str]:
    required = (
        "PySide6.QtCore",
        "PySide6.QtGui",
        "PySide6.QtWidgets",
        "PySide6.QtSvg",
        "faster_whisper",
        "numpy",
        "sounddevice",
        "pyperclip",
    )
    missing: list[str] = []
    for mod in required:
        try:
            if importlib.util.find_spec(mod) is None:
                missing.append(mod)
        except Exception:
            missing.append(mod)
    return missing


def _ensure_dependencies() -> bool:
    missing = _missing_core_modules()
    if not missing:
        return True

    if not REQUIREMENTS_FILE.is_file():
        _show_error_box(
            "Rorishper Startup Error",
            f"Missing required dependencies ({', '.join(missing)}) and requirements.txt was not found.",
        )
        return False

    venv_py = APP_DIR / ".venv" / "Scripts" / "python.exe"
    python_exe = str(venv_py) if venv_py.is_file() else sys.executable
    kwargs: dict = {"cwd": str(APP_DIR), "stdout": subprocess.PIPE, "stderr": subprocess.PIPE, "text": True, "timeout": 600}
    if os.name == "nt":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        kwargs["startupinfo"] = si

    try:
        res = subprocess.run([python_exe, "-m", "pip", "install", "-r", str(REQUIREMENTS_FILE)], **kwargs)
        importlib.invalidate_caches()
        still_missing = _missing_core_modules()
        if res.returncode != 0 or still_missing:
            tail = (res.stderr or res.stdout or "").strip()[-350:]
            _show_error_box(
                "Rorishper Dependency Setup Failed",
                f"Could not install required packages ({', '.join(still_missing or missing)}).\n"
                "Please check your internet connection or run run.bat.\n\n"
                f"{tail}",
            )
            return False
        return True
    except Exception as exc:
        _show_error_box(
            "Rorishper Dependency Setup Failed",
            f"Automatic package installation encountered an error:\n{exc}\n\n"
            "Try running run.bat to repair the Python environment.",
        )
        return False


def main() -> int:
    _set_app_user_model_id()
    if not _ensure_dependencies():
        return 1
    from rorishper.main import main as run_rorishper

    return run_rorishper(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
