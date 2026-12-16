"""Zero-Git background auto-updater for GitHub push-to-main updates."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import urllib.request
import zipfile
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from rorishper.constants import APP_DATA_DIR, APP_DIR
from rorishper.version import load_version_info

GITHUB_OWNER = "RohanDas28"
GITHUB_REPO = "Rorishper"
GITHUB_BRANCH = "main"

VERSION_RAW_URL = f"https://raw.githubusercontent.com/{GITHUB_OWNER}/{GITHUB_REPO}/{GITHUB_BRANCH}/version.json"
COMMIT_API_URL = (
    f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/commits/{GITHUB_BRANCH}"
)
ARCHIVE_ZIP_URL = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/archive/refs/heads/{GITHUB_BRANCH}.zip"

UPDATE_STAGING_DIR = APP_DATA_DIR / "update_staging"

_PROTECTED_FILES = frozenset(
    {
        "settings.json",
        "settings.v1.backup.json",
        "settings.v2.backup.json",
        "settings.corrupt.backup.json",
        "dictionary.json",
    }
)
_PROTECTED_DIRS = frozenset({".venv", "venv", ".git", "__pycache__"})


def parse_version_tuple(version: str) -> tuple[int, ...]:
    """Parse a semantic version string like '2.2.1' into a comparable integer tuple."""
    parts: list[int] = []
    for token in str(version or "").strip().lstrip("vV").split("."):
        digits = "".join(ch for ch in token if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts) or (0,)


def _win32_no_window_kwargs() -> dict:
    if os.name != "nt":
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0
    return {"creationflags": subprocess.CREATE_NO_WINDOW, "startupinfo": si}


def _fetch_json(url: str, timeout: float = 8.0) -> dict:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Rorishper-AutoUpdater/1.0",
            "Accept": "application/vnd.github+json",
            "Cache-Control": "no-cache",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object from {url}")
    return data


def _download_file(url: str, dest: Path, timeout: float = 45.0) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(
        url, headers={"User-Agent": "Rorishper-AutoUpdater/1.0"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp, open(dest, "wb") as fh:
        while True:
            chunk = resp.read(256 * 1024)
            if not chunk:
                break
            fh.write(chunk)
    return dest


def _file_sha256(path: Path) -> str:
    if not path.is_file():
        return ""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _is_update_available(
    local_version: str,
    local_commit: str,
    remote_version: str,
    remote_commit: str,
) -> bool:
    if parse_version_tuple(remote_version) > parse_version_tuple(local_version):
        return True
    l_sha = str(local_commit or "").strip().lower()
    r_sha = str(remote_commit or "").strip().lower()
    if l_sha and r_sha:
        return not (r_sha.startswith(l_sha) or l_sha.startswith(r_sha))
    return False


def _extract_archive_safely(zip_path: Path, extract_dir: Path) -> Path:
    if extract_dir.exists():
        shutil.rmtree(extract_dir, ignore_errors=True)
    extract_dir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(zip_path, "r") as zf:
        if zf.testzip() is not None:
            raise ValueError("Downloaded update archive failed CRC check")
        root_resolved = extract_dir.resolve()
        for member in zf.infolist():
            target = (extract_dir / member.filename).resolve()
            if target != root_resolved and not str(target).startswith(
                str(root_resolved) + os.sep
            ):
                raise ValueError(f"Unsafe path in update archive: {member.filename}")
        zf.extractall(extract_dir)

    children = [p for p in extract_dir.iterdir() if p.is_dir()]
    if len(children) == 1:
        return children[0]
    return extract_dir


def check_and_stage_update(
    app_dir: Path = APP_DIR,
    staging_dir: Path = UPDATE_STAGING_DIR,
    version_url: str = VERSION_RAW_URL,
    commit_url: str = COMMIT_API_URL,
    archive_url: str = ARCHIVE_ZIP_URL,
    install_deps: bool = True,
) -> dict | None:
    """Check GitHub main branch for a newer version/commit, download, and stage it."""
    local_info = load_version_info()
    local_ver = local_info.get("version", "0.0.0")
    local_commit = local_info.get("commit", "")

    remote_meta = _fetch_json(version_url, timeout=8.0)
    remote_ver = str(remote_meta.get("version", "0.0.0")).strip()
    remote_desc = str(remote_meta.get("description", "")).strip()

    remote_commit = ""
    try:
        commit_data = _fetch_json(commit_url, timeout=8.0)
        remote_commit = str(commit_data.get("sha", "")).strip()
    except Exception:
        remote_commit = str(remote_meta.get("commit", "")).strip()

    if not _is_update_available(local_ver, local_commit, remote_ver, remote_commit):
        return None

    staging_dir.mkdir(parents=True, exist_ok=True)
    zip_path = staging_dir / "update.zip"
    extract_dir = staging_dir / "extracted"
    _download_file(archive_url, zip_path, timeout=45.0)
    staged_root = _extract_archive_safely(zip_path, extract_dir)
    zip_path.unlink(missing_ok=True)

    # Remove protected user files from staged_root so they can never overwrite user data
    for fname in _PROTECTED_FILES:
        protected = staged_root / fname
        if protected.is_file():
            protected.unlink(missing_ok=True)
    for dname in _PROTECTED_DIRS:
        protected_dir = staged_root / dname
        if protected_dir.is_dir():
            shutil.rmtree(protected_dir, ignore_errors=True)

    # Stamp the resolved commit SHA into staged version.json so the next launch won't re-offer
    staged_ver_file = staged_root / "version.json"
    if staged_ver_file.is_file() and remote_commit:
        try:
            ver_payload = json.loads(staged_ver_file.read_text(encoding="utf-8"))
            if isinstance(ver_payload, dict):
                ver_payload["commit"] = remote_commit[:7]
                staged_ver_file.write_text(
                    json.dumps(ver_payload, indent=2) + "\n", encoding="utf-8"
                )
        except (OSError, json.JSONDecodeError) as exc:
            logging.getLogger(__name__).debug(
                "Failed to stamp staged version.json: %s", exc
            )

    # If requirements.txt changed, install dependencies into the active Python env silently
    if install_deps:
        local_req = app_dir / "requirements.txt"
        staged_req = staged_root / "requirements.txt"
        if staged_req.is_file() and _file_sha256(local_req) != _file_sha256(staged_req):
            subprocess.run(
                [sys.executable, "-m", "pip", "install", "-r", str(staged_req)],
                cwd=str(app_dir),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=300,
                **_win32_no_window_kwargs(),
            )

    return {
        "version": remote_ver,
        "commit": remote_commit[:7] if remote_commit else "",
        "description": remote_desc,
        "staged_root": str(staged_root),
        "staging_dir": str(staging_dir),
    }


def launch_apply_and_restart(
    staged_info: dict,
    on_before_quit,
    app_dir: Path = APP_DIR,
) -> tuple[bool, str]:
    """Spawn a detached helper script that waits for exit, copies staged files, and relaunches."""
    if os.name != "nt":
        return False, "Automatic restart apply is only supported on Windows."

    staged_root = Path(str(staged_info.get("staged_root", "")))
    staging_dir = Path(str(staged_info.get("staging_dir", UPDATE_STAGING_DIR)))
    if not staged_root.is_dir():
        return False, "Staged update files are missing."

    pid = os.getpid()
    vbs_path = app_dir / "launch.vbs"
    if vbs_path.is_file():
        relaunch_cmd = f'start "" wscript.exe //nologo "{vbs_path}"'
    else:
        pyw = app_dir / ".venv" / "Scripts" / "pythonw.exe"
        exe = str(pyw) if pyw.is_file() else sys.executable
        relaunch_cmd = f'start "" "{exe}" "{app_dir / "app.py"}"'

    script_path = staging_dir / "apply_update.bat"
    bat_lines = [
        "@echo off",
        "setlocal",
        f'set "TARGET_PID={pid}"',
        "set /a TRIES=0",
        ":wait_loop",
        'tasklist /FI "PID eq %TARGET_PID%" 2>NUL | find /I "%TARGET_PID%" >NUL',
        "if errorlevel 1 goto copy_files",
        "set /a TRIES+=1",
        "if %TRIES% GEQ 30 goto copy_files",
        "ping -n 2 127.0.0.1 >NUL",
        "goto wait_loop",
        ":copy_files",
        f'robocopy "{staged_root}" "{app_dir}" /E /IS /IT /NFL /NDL /NJH /NJS /NC /NS /XD .venv venv .git __pycache__ /XF settings.json settings.v1.backup.json settings.v2.backup.json settings.corrupt.backup.json dictionary.json >NUL',
        relaunch_cmd,
        f'rmdir /S /Q "{staging_dir}" 2>NUL',
        "exit /b 0",
    ]
    script_path.write_text("\r\n".join(bat_lines) + "\r\n", encoding="utf-8")

    on_before_quit()

    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0
    flags = (
        subprocess.CREATE_NEW_PROCESS_GROUP
        | subprocess.DETACHED_PROCESS
        | subprocess.CREATE_NO_WINDOW
    )
    subprocess.Popen(
        ["cmd.exe", "/c", str(script_path)],
        cwd=str(app_dir.parent),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
        startupinfo=si,
    )
    return True, ""


class AutoUpdaterService(QObject):
    """Non-blocking background auto-updater that checks and stages GitHub main pushes."""

    update_ready = Signal(object)  # staged_info dict

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._lock = threading.Lock()
        self._checking = False

    def check_and_stage_async(self) -> None:
        if getattr(sys, "frozen", False):
            return
        with self._lock:
            if self._checking:
                return
            self._checking = True

        def _worker() -> None:
            try:
                staged = check_and_stage_update()
                if staged:
                    self.update_ready.emit(staged)
            except Exception as exc:
                logging.getLogger(__name__).debug(
                    "Background update check failed: %s", exc
                )
            finally:
                with self._lock:
                    self._checking = False

        threading.Thread(
            target=_worker, name="RorishperAutoUpdater", daemon=True
        ).start()
