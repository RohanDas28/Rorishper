"""
updater.py - Automatic update checker, staged installer, and rollback manager for Rorishper.

Preserves backward compatibility with Rorishper v1.x updater APIs while adding:
- Semantic version + commit comparison (prevents duplicate offers & accidental downgrades).
- Staged download & archive integrity validation (CRC testzip, ZipSlip check, optional SHA-256).
- Automatic backup of previous application files before replacing anything.
- External detached updater helper so Windows never hits locked-file errors during replacement.
- Automatic launch-health verification and automatic rollback if installation or startup fails.
- Full preservation of settings.json, .venv/, models/, and Hugging Face caches.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Callable
import urllib.error
import urllib.request
import zipfile

APP_DIR = Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "settings.json"
VERSION_FILE = APP_DIR / "version.json"
REQUIREMENTS_FILE = APP_DIR / "requirements.txt"

STAGING_DIR = APP_DIR / ".rorishper_staging"
BACKUP_DIR = APP_DIR / ".rorishper_backup"
BACKUP_PREV_DIR = BACKUP_DIR / "prev"
PENDING_STATE_FILE = APP_DIR / ".rorishper_update_pending.json"
LAUNCH_OK_FILE = APP_DIR / ".rorishper_launch_ok"
NOTICE_FILE = APP_DIR / ".rorishper_update_notice.json"

REPO_OWNER = "RohanDas28"
REPO_NAME = "Rorishper"
BRANCH = "main"

GITHUB_API_BASE = os.environ.get("RORISHPER_API_BASE", "https://api.github.com").rstrip("/")
GITHUB_RAW_BASE = os.environ.get("RORISHPER_RAW_BASE", "https://raw.githubusercontent.com").rstrip("/")
GITHUB_CODELOAD_BASE = os.environ.get("RORISHPER_CODELOAD_BASE", "https://codeload.github.com").rstrip("/")
GITHUB_WEB_BASE = os.environ.get("RORISHPER_GITHUB_BASE", "https://github.com").rstrip("/")

DEFAULT_VERSION = {
    "version": "2.1.0",
    "commit": "a680c09",
    "release_date": "2026-12-09",
    "description": "Floating widget styles (Aurora Pill, Compact Capsule, Spectrum Dock, Halo Orb), screen positioning, and animated preview",
}

PROTECTED_DIRS = {
    ".venv",
    "venv",
    ".git",
    "__pycache__",
    "models",
    "huggingface",
    ".rorishper_staging",
    ".rorishper_backup",
    ".pytest_cache",
}

PROTECTED_FILES = {
    "settings.json",
    "settings.v1.backup.json",
    "settings.corrupt.backup.json",
    ".rorishper_update_pending.json",
    ".rorishper_launch_ok",
    ".rorishper_update_notice.json",
}

ProgressCallback = Callable[[str, int, str], None]


def _subprocess_kwargs() -> dict:
    """Return kwargs that suppress console windows on Windows."""
    if os.name != "nt":
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0  # SW_HIDE
    return {
        "creationflags": subprocess.CREATE_NO_WINDOW,
        "startupinfo": si,
    }


def _run_hidden(cmd: list[str], timeout: int = 15, text: bool = False, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        cwd=str(cwd or APP_DIR),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=text,
        timeout=timeout,
        **_subprocess_kwargs(),
    )


def _file_md5(path: Path) -> str:
    if not path.is_file():
        return ""
    try:
        return hashlib.md5(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def _file_sha256(path: Path) -> str:
    if not path.is_file():
        return ""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _atomic_write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def parse_semver(ver: str) -> tuple[int, ...]:
    """Parse version string like '2.0.0' or 'v1.1.1' into comparable integer tuple."""
    cleaned = str(ver or "").strip().lstrip("vV")
    nums = [int(part) for part in re.findall(r"\d+", cleaned.split("-")[0])]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums[:4])


def is_git_repo() -> bool:
    """Check if the application is running inside a Git clone with git installed."""
    git_dir = APP_DIR / ".git"
    if not git_dir.is_dir():
        return False
    try:
        res = _run_hidden(["git", "rev-parse", "--is-inside-work-tree"], timeout=3, text=True)
        return res.returncode == 0
    except (FileNotFoundError, subprocess.SubprocessError):
        return False


def get_local_version_info() -> dict:
    """Return local version information from version.json and git."""
    info = dict(DEFAULT_VERSION)
    if VERSION_FILE.is_file():
        try:
            loaded = json.loads(VERSION_FILE.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                info.update(loaded)
        except Exception:
            pass

    if is_git_repo():
        try:
            res = _run_hidden(["git", "rev-parse", "--short", "HEAD"], timeout=2, text=True)
            if res.returncode == 0 and res.stdout.strip():
                info["commit"] = res.stdout.strip()
        except Exception:
            pass

    return info


def fetch_remote_version_info() -> dict | None:
    """Fetch remote version.json metadata from GitHub raw endpoint if reachable."""
    raw_url = f"{GITHUB_RAW_BASE}/{REPO_OWNER}/{REPO_NAME}/{BRANCH}/version.json"
    try:
        req = urllib.request.Request(raw_url, headers={"User-Agent": "Rorishper-AutoUpdater/2.0"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data if isinstance(data, dict) else None
    except Exception:
        return None


def fetch_remote_commit_sha() -> tuple[str | None, str | None]:
    """Fetch the latest commit SHA for the branch from GitHub API or raw version.json."""
    url = f"{GITHUB_API_BASE}/repos/{REPO_OWNER}/{REPO_NAME}/commits/{BRANCH}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Rorishper-AutoUpdater/2.0",
            "Accept": "application/vnd.github.v3+json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            full_sha = str(data.get("sha", "")).strip()
            if full_sha:
                return full_sha[:7], full_sha
    except Exception:
        pass

    remote_meta = fetch_remote_version_info()
    if remote_meta:
        commit = str(remote_meta.get("commit", "")).strip()
        if commit:
            return commit[:7], commit
    return None, None


def check_for_updates() -> tuple[bool, dict, str]:
    """Check if an update is available on GitHub (Git mode or HTTP ZIP mode)."""
    local = get_local_version_info()
    local_version = str(local.get("version", "2.1.0")).strip()
    local_commit = str(local.get("commit", "")).strip()

    if is_git_repo():
        try:
            fetch_res = _run_hidden(["git", "fetch", "--quiet", "origin", BRANCH], timeout=10)
            if fetch_res.returncode == 0:
                rev_local = _run_hidden(["git", "rev-parse", "HEAD"], timeout=2, text=True).stdout.strip()
                rev_remote = _run_hidden(["git", "rev-parse", f"origin/{BRANCH}"], timeout=2, text=True).stdout.strip()

                if rev_local and rev_remote:
                    if rev_local == rev_remote:
                        return False, local, "Rorishper is up to date"

                    behind_res = _run_hidden(
                        ["git", "rev-list", "--count", f"HEAD..origin/{BRANCH}"],
                        timeout=3,
                        text=True,
                    )
                    behind_count = int(behind_res.stdout.strip()) if (behind_res.returncode == 0 and behind_res.stdout.strip().isdigit()) else 1
                    if behind_count == 0:
                        return False, local, "Rorishper is up to date (local build ahead)"

                    remote_meta = {}
                    show_res = _run_hidden(["git", "show", f"origin/{BRANCH}:version.json"], timeout=3, text=True)
                    if show_res.returncode == 0 and show_res.stdout.strip():
                        try:
                            remote_meta = json.loads(show_res.stdout)
                        except Exception:
                            remote_meta = {}

                    remote_ver = str(remote_meta.get("version", "")).strip()
                    update_info = {
                        "local_version": local_version,
                        "local_commit": rev_local[:7],
                        "local_full": rev_local,
                        "remote_version": remote_ver,
                        "remote_commit": rev_remote[:7],
                        "remote_full": rev_remote,
                        "remote_description": str(remote_meta.get("description", "")).strip(),
                        "mode": "git",
                    }
                    label = f"v{remote_ver} ({rev_remote[:7]})" if remote_ver else rev_remote[:7]
                    return True, update_info, f"New version available ({label})"
        except Exception:
            pass

    remote_meta = fetch_remote_version_info() or {}
    remote_short, remote_full = fetch_remote_commit_sha()
    remote_ver = str(remote_meta.get("version", "")).strip()
    remote_desc = str(remote_meta.get("description", "")).strip()
    remote_sha256 = str(remote_meta.get("sha256", "")).strip()

    if not remote_short and not remote_ver:
        return False, local, "Could not reach update server (check internet)"

    has_update = False
    if remote_ver:
        v_rem = parse_semver(remote_ver)
        v_loc = parse_semver(local_version)
        if v_rem > v_loc:
            has_update = True
        elif v_rem < v_loc:
            return False, local, "Rorishper is up to date"
        elif remote_short and (not local_commit or remote_short != local_commit):
            has_update = True
    elif remote_short and (not local_commit or remote_short != local_commit):
        has_update = True

    if has_update:
        update_info = {
            "local_version": local_version,
            "local_commit": local_commit or "initial",
            "remote_version": remote_ver,
            "remote_commit": remote_short or "",
            "remote_full": remote_full or "",
            "remote_description": remote_desc,
            "remote_sha256": remote_sha256,
            "mode": "git" if is_git_repo() else "download",
        }
        if remote_meta.get("zip_url"):
            update_info["zip_url"] = str(remote_meta["zip_url"])
        label = f"v{remote_ver} ({remote_short})" if (remote_ver and remote_short) else (f"v{remote_ver}" if remote_ver else remote_short)
        return True, update_info, f"New version available ({label})"

    return False, local, "Rorishper is up to date"


def _copy_app_tree(src_root: Path, dst_root: Path, skip_protected: bool = True) -> list[str]:
    """Copy application files from src_root to dst_root while protecting user data."""
    copied_rel_paths: list[str] = []
    for item in src_root.rglob("*"):
        rel = item.relative_to(src_root)
        if skip_protected:
            if any(part in PROTECTED_DIRS for part in rel.parts):
                continue
            if len(rel.parts) == 1 and rel.name in PROTECTED_FILES:
                continue

        dest = dst_root / rel
        if item.is_dir():
            dest.mkdir(parents=True, exist_ok=True)
        elif item.is_file():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, dest)
            copied_rel_paths.append(rel.as_posix())
    return copied_rel_paths


def create_backup() -> tuple[bool, Path | None, str]:
    """Create a clean recoverable backup of current application files (never touches settings/models/venv)."""
    try:
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        tmp_backup = BACKUP_DIR / f"prev_tmp_{os.getpid()}"
        if tmp_backup.exists():
            shutil.rmtree(tmp_backup, ignore_errors=True)
        tmp_backup.mkdir(parents=True, exist_ok=True)

        copied = _copy_app_tree(APP_DIR, tmp_backup, skip_protected=True)
        meta = {
            "version_info": get_local_version_info(),
            "files": copied,
            "timestamp": time.time(),
            "is_git": is_git_repo(),
        }
        if CONFIG_PATH.is_file():
            try:
                shutil.copy2(CONFIG_PATH, BACKUP_DIR / "settings.pre_update.backup.json")
            except OSError:
                pass
        _atomic_write_json(tmp_backup / ".backup_meta.json", meta)

        if BACKUP_PREV_DIR.exists():
            shutil.rmtree(BACKUP_PREV_DIR, ignore_errors=True)
        tmp_backup.rename(BACKUP_PREV_DIR)
        return True, BACKUP_PREV_DIR, "Backup created"
    except Exception as exc:
        return False, None, f"Backup creation failed: {exc}"


def has_recoverable_backup() -> bool:
    return (BACKUP_PREV_DIR / ".backup_meta.json").is_file() and (BACKUP_PREV_DIR / "app.py").is_file()


def rollback_from_backup(backup_dir: Path | None = None, installed_files: list[str] | None = None) -> tuple[bool, str]:
    """Restore previous application version safely without touching settings.json, models, or venv."""
    bdir = Path(backup_dir) if backup_dir else BACKUP_PREV_DIR
    meta_file = bdir / ".backup_meta.json"
    if not bdir.is_dir() or not meta_file.is_file():
        return False, "No valid backup found to restore"

    try:
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        backed_up_files = set(meta.get("files", []))

        # Remove files added strictly by the failed update (if tracked)
        if installed_files:
            for rel_str in installed_files:
                if rel_str in backed_up_files:
                    continue
                if rel_str in PROTECTED_FILES or any(p in PROTECTED_DIRS for p in Path(rel_str).parts):
                    continue
                candidate = APP_DIR / rel_str
                if candidate.is_file():
                    try:
                        candidate.unlink()
                    except OSError:
                        pass

        # Restore backed up files
        for item in bdir.rglob("*"):
            if item.name == ".backup_meta.json":
                continue
            rel = item.relative_to(bdir)
            if any(part in PROTECTED_DIRS for part in rel.parts):
                continue
            if len(rel.parts) == 1 and rel.name in PROTECTED_FILES:
                continue
            dest = APP_DIR / rel
            if item.is_dir():
                dest.mkdir(parents=True, exist_ok=True)
            elif item.is_file():
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, dest)

        # If git repo backup recorded a commit SHA, reset HEAD cleanly while leaving untracked/settings safe
        if meta.get("is_git"):
            prev_commit = str(meta.get("version_info", {}).get("commit", "")).strip()
            if prev_commit:
                _run_hidden(["git", "reset", "--mixed", prev_commit], timeout=10)

        for marker in (PENDING_STATE_FILE, LAUNCH_OK_FILE):
            if marker.is_file():
                try:
                    marker.unlink()
                except OSError:
                    pass

        return True, "Restored previous Rorishper version safely"
    except Exception as exc:
        return False, f"Rollback failed: {exc}"


def _build_zip_urls(update_info: dict | None) -> list[str]:
    info = update_info or {}
    urls: list[str] = []
    explicit_url = str(info.get("zip_url", "")).strip()
    if explicit_url:
        urls.append(explicit_url)

    remote_full = str(info.get("remote_full", "")).strip()
    is_full_sha = len(remote_full) == 40 and all(c in "0123456789abcdefABCDEF" for c in remote_full)
    if is_full_sha:
        urls.append(f"{GITHUB_CODELOAD_BASE}/{REPO_OWNER}/{REPO_NAME}/zip/{remote_full}")

    urls.extend(
        [
            f"{GITHUB_CODELOAD_BASE}/{REPO_OWNER}/{REPO_NAME}/zip/refs/heads/{BRANCH}",
            f"{GITHUB_WEB_BASE}/{REPO_OWNER}/{REPO_NAME}/archive/refs/heads/{BRANCH}.zip",
        ]
    )
    return urls


def _download_with_progress(
    urls: list[str],
    dest_zip: Path,
    progress_callback: ProgressCallback | None = None,
) -> tuple[bool, str]:
    last_error = "No download URLs available"
    for url in urls:
        tmp_zip = dest_zip.with_suffix(".part")
        try:
            if tmp_zip.exists():
                tmp_zip.unlink()
            req = urllib.request.Request(url, headers={"User-Agent": "Rorishper-AutoUpdater/2.0"})
            with urllib.request.urlopen(req, timeout=45) as resp:
                total = int(resp.headers.get("Content-Length") or 0)
                downloaded = 0
                with open(tmp_zip, "wb") as out:
                    while True:
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        out.write(chunk)
                        downloaded += len(chunk)
                        if progress_callback:
                            if total > 0:
                                pct = min(65, int(round(65.0 * downloaded / total)))
                                progress_callback(
                                    "download",
                                    pct,
                                    f"Downloading package… {downloaded // 1024} / {total // 1024} KB",
                                )
                            else:
                                progress_callback("download", -1, f"Downloading package… {downloaded // 1024} KB")

            if tmp_zip.stat().st_size == 0:
                raise ValueError("Downloaded archive is empty")
            os.replace(tmp_zip, dest_zip)
            return True, ""
        except Exception as err:
            last_error = str(err)
            if tmp_zip.exists():
                try:
                    tmp_zip.unlink()
                except OSError:
                    pass
    return False, f"Failed to download update package: {last_error}"


def _validate_and_extract_zip(
    zip_path: Path,
    extract_dir: Path,
    expected_sha256: str = "",
    progress_callback: ProgressCallback | None = None,
) -> tuple[bool, Path | None, str]:
    try:
        if expected_sha256:
            actual = _file_sha256(zip_path)
            if actual.lower() != expected_sha256.strip().lower():
                return False, None, "Archive checksum verification failed (SHA-256 mismatch)"

        if progress_callback:
            progress_callback("verify", 75, "Verifying archive integrity…")

        if extract_dir.exists():
            shutil.rmtree(extract_dir, ignore_errors=True)
        extract_dir.mkdir(parents=True, exist_ok=True)
        extract_root = extract_dir.resolve()

        with zipfile.ZipFile(zip_path, "r") as zf:
            bad_entry = zf.testzip()
            if bad_entry is not None:
                return False, None, f"Corrupt update archive entry: {bad_entry}"

            for info in zf.infolist():
                target_path = (extract_root / info.filename).resolve()
                if target_path != extract_root and extract_root not in target_path.parents:
                    return False, None, "Unsafe path detected in update archive"

            if progress_callback:
                progress_callback("extract", 88, "Staging update files…")
            zf.extractall(extract_dir)

        subfolders = [p for p in extract_dir.iterdir() if p.is_dir()]
        source_root = subfolders[0] if len(subfolders) == 1 and not (extract_dir / "app.py").is_file() else extract_dir

        if not (source_root / "app.py").is_file():
            return False, None, "Update archive missing application entry point (app.py)"

        if progress_callback:
            progress_callback("ready", 100, "Update verified and ready to install")
        return True, source_root, ""
    except zipfile.BadZipFile:
        return False, None, "Downloaded file is not a valid ZIP archive"
    except Exception as exc:
        return False, None, f"Archive verification error: {exc}"


def stage_update(
    update_info: dict | None = None,
    progress_callback: ProgressCallback | None = None,
) -> tuple[bool, dict | None, str]:
    """Download and verify update into staging without modifying live application files."""
    info = dict(update_info or {})
    if is_git_repo() and info.get("mode") != "download":
        try:
            if progress_callback:
                progress_callback("fetch", 35, "Fetching latest git objects…")
            fetch_res = _run_hidden(["git", "fetch", "--quiet", "origin", BRANCH], timeout=20, text=True)
            if fetch_res.returncode != 0:
                return False, None, f"Git fetch failed: {fetch_res.stderr.strip()[:120]}"

            rev_local = _run_hidden(["git", "rev-parse", "HEAD"], timeout=3, text=True).stdout.strip()
            rev_remote = _run_hidden(["git", "rev-parse", f"origin/{BRANCH}"], timeout=3, text=True).stdout.strip()
            if progress_callback:
                progress_callback("ready", 100, "Git update verified and ready to install")
            return True, {
                "mode": "git",
                "pre_commit": rev_local,
                "remote_commit": info.get("remote_commit") or rev_remote[:7],
                "remote_full": rev_remote,
                "remote_version": info.get("remote_version", ""),
            }, "Update ready to install"
        except Exception as exc:
            return False, None, f"Git staging error: {exc}"

    if STAGING_DIR.exists():
        shutil.rmtree(STAGING_DIR, ignore_errors=True)
    STAGING_DIR.mkdir(parents=True, exist_ok=True)

    zip_path = STAGING_DIR / "update.zip"
    extract_dir = STAGING_DIR / "extracted"
    ok_dl, err_dl = _download_with_progress(_build_zip_urls(info), zip_path, progress_callback=progress_callback)
    if not ok_dl:
        shutil.rmtree(STAGING_DIR, ignore_errors=True)
        return False, None, err_dl

    ok_ext, payload_root, err_ext = _validate_and_extract_zip(
        zip_path,
        extract_dir,
        expected_sha256=str(info.get("remote_sha256", "")),
        progress_callback=progress_callback,
    )
    if not ok_ext or payload_root is None:
        shutil.rmtree(STAGING_DIR, ignore_errors=True)
        return False, None, err_ext

    return True, {
        "mode": "download",
        "payload_dir": str(payload_root),
        "remote_commit": info.get("remote_commit", ""),
        "remote_version": info.get("remote_version", ""),
    }, "Update verified and staged"


def _resolve_python_executables() -> tuple[str, str]:
    """Return (console_python, windowless_python) preferring .venv."""
    venv_py = APP_DIR / ".venv" / "Scripts" / "python.exe"
    venv_pyw = APP_DIR / ".venv" / "Scripts" / "pythonw.exe"
    py_console = str(venv_py) if venv_py.is_file() else sys.executable
    py_gui = str(venv_pyw) if venv_pyw.is_file() else py_console
    return py_console, py_gui


def _sync_dependencies(python_exe: str, timeout: int = 300) -> tuple[bool, str]:
    if not REQUIREMENTS_FILE.is_file():
        return True, ""
    try:
        res = _run_hidden([python_exe, "-m", "pip", "install", "-r", str(REQUIREMENTS_FILE)], timeout=timeout, text=True)
        if res.returncode != 0:
            err_tail = (res.stderr or res.stdout or "").strip()[-240:]
            return False, f"Dependency installation failed: {err_tail}"
        return True, ""
    except Exception as exc:
        return False, f"Dependency installation error: {exc}"


def apply_update(update_info: dict | None = None, progress_callback: ProgressCallback | None = None) -> tuple[bool, str]:
    """
    Synchronously back up, verify, apply update, install changed dependencies, and roll back on failure.
    Preserves compatibility with v1.x callers while guaranteeing safe rollback.
    """
    req_hash_before = _file_md5(REQUIREMENTS_FILE)
    ok_bak, backup_path, bak_err = create_backup()
    if not ok_bak:
        return False, bak_err

    if is_git_repo() and (update_info or {}).get("mode") != "download":
        try:
            rev_before = _run_hidden(["git", "rev-parse", "HEAD"], timeout=3, text=True).stdout.strip()
            status_res = _run_hidden(["git", "status", "--porcelain"], timeout=5, text=True)
            did_stash = False
            if status_res.returncode == 0 and status_res.stdout.strip():
                stash_res = _run_hidden(["git", "stash", "push", "-m", "rorishper-auto-updater"], timeout=5, text=True)
                did_stash = stash_res.returncode == 0 and "No local changes to save" not in stash_res.stdout

            pull_res = _run_hidden(["git", "pull", "--ff-only", "origin", BRANCH], timeout=25, text=True)
            if pull_res.returncode != 0:
                pull_res = _run_hidden(["git", "pull", "origin", BRANCH], timeout=25, text=True)

            if did_stash:
                _run_hidden(["git", "stash", "pop"], timeout=5)

            if pull_res.returncode != 0:
                rollback_from_backup(backup_path)
                return False, f"Git pull failed (restored previous version): {pull_res.stderr.strip()[:120]}"

            req_hash_after = _file_md5(REQUIREMENTS_FILE)
            if req_hash_before and req_hash_after and req_hash_before != req_hash_after:
                py_console, _ = _resolve_python_executables()
                ok_pip, pip_err = _sync_dependencies(py_console)
                if not ok_pip:
                    if rev_before:
                        _run_hidden(["git", "reset", "--hard", rev_before], timeout=10)
                    rollback_from_backup(backup_path)
                    return False, f"{pip_err} (rolled back)"
            return True, "Update applied successfully"
        except Exception as exc:
            rollback_from_backup(backup_path)
            return False, f"Git update error (rolled back): {exc}"

    ok_stage, staged_data, stage_msg = stage_update(update_info, progress_callback=progress_callback)
    if not ok_stage or not staged_data:
        return False, stage_msg

    payload_dir = Path(staged_data["payload_dir"])
    installed_files: list[str] = []
    try:
        installed_files = _copy_app_tree(payload_dir, APP_DIR, skip_protected=True)
        req_hash_after = _file_md5(REQUIREMENTS_FILE)
        if req_hash_before != req_hash_after:
            py_console, _ = _resolve_python_executables()
            ok_pip, pip_err = _sync_dependencies(py_console)
            if not ok_pip:
                rollback_from_backup(backup_path, installed_files=installed_files)
                return False, f"{pip_err} (rolled back)"

        if staged_data.get("remote_commit"):
            try:
                meta = get_local_version_info()
                meta["commit"] = staged_data["remote_commit"]
                _atomic_write_json(VERSION_FILE, meta)
            except Exception:
                pass
        return True, "Update applied successfully"
    except Exception as exc:
        rollback_from_backup(backup_path, installed_files=installed_files)
        return False, f"Update installation failed (rolled back): {exc}"
    finally:
        if STAGING_DIR.exists():
            shutil.rmtree(STAGING_DIR, ignore_errors=True)


_EXTERNAL_BOOTSTRAP_SCRIPT = '''"""External detached updater helper for Rorishper."""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time


def wait_for_pid_exit(pid: int, timeout_s: float = 15.0) -> None:
    if pid <= 0 or os.name != "nt":
        time.sleep(0.6)
        return
    SYNCHRONIZE = 0x00100000
    k32 = ctypes.windll.kernel32
    handle = k32.OpenProcess(SYNCHRONIZE, False, int(pid))
    if handle:
        try:
            k32.WaitForSingleObject(handle, int(timeout_s * 1000))
        finally:
            k32.CloseHandle(handle)
    time.sleep(0.25)


def md5_file(p: Path) -> str:
    return hashlib.md5(p.read_bytes()).hexdigest() if p.is_file() else ""


def launch_detached(python_bin: str, app_script: Path, app_dir: Path) -> subprocess.Popen:
    kwargs = {"cwd": str(app_dir)}
    if os.name == "nt":
        kwargs["creationflags"] = 0x00000008 | 0x00000200
    return subprocess.Popen([python_bin, str(app_script)], **kwargs)


def run_hidden(cmd: list[str], cwd: Path, timeout: int = 300) -> subprocess.CompletedProcess:
    kwargs = {}
    if os.name == "nt":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        kwargs["startupinfo"] = si
    return subprocess.run(cmd, cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=timeout, **kwargs)


def main() -> int:
    cfg = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    app_dir = Path(cfg["app_dir"])
    sys.path.insert(0, str(app_dir))
    wait_for_pid_exit(int(cfg.get("parent_pid", 0)))

    import updater

    staged = cfg["staged"]
    py_console = cfg["py_console"]
    py_gui = cfg["py_gui"]
    notice_file = app_dir / ".rorishper_update_notice.json"
    launch_ok_file = app_dir / ".rorishper_launch_ok"
    pending_file = app_dir / ".rorishper_update_pending.json"

    if launch_ok_file.is_file():
        launch_ok_file.unlink()

    req_before = md5_file(app_dir / "requirements.txt")
    ok_bak, backup_path, bak_err = updater.create_backup()
    if not ok_bak:
        notice_file.write_text(json.dumps({"kind": "error", "message": bak_err}), encoding="utf-8")
        launch_detached(py_gui, app_dir / "app.py", app_dir)
        return 1

    installed_files: list[str] = []
    mode = staged.get("mode", "download")
    try:
        if mode == "git":
            status_res = run_hidden(["git", "status", "--porcelain"], app_dir, timeout=5)
            did_stash = False
            if status_res.returncode == 0 and status_res.stdout.strip():
                stash_res = run_hidden(["git", "stash", "push", "-m", "rorishper-auto-updater"], app_dir, timeout=5)
                did_stash = stash_res.returncode == 0 and "No local changes to save" not in stash_res.stdout

            res = run_hidden(["git", "pull", "--ff-only", "origin", updater.BRANCH], app_dir, timeout=30)
            if res.returncode != 0:
                res = run_hidden(["git", "pull", "origin", updater.BRANCH], app_dir, timeout=30)

            if did_stash:
                run_hidden(["git", "stash", "pop"], app_dir, timeout=5)

            if res.returncode != 0:
                raise RuntimeError(res.stderr.strip() or "Git pull failed")
        else:
            payload = Path(staged["payload_dir"])
            installed_files = updater._copy_app_tree(payload, app_dir, skip_protected=True)
            if staged.get("remote_commit"):
                meta = updater.get_local_version_info()
                meta["commit"] = staged["remote_commit"]
                updater._atomic_write_json(app_dir / "version.json", meta)

        req_after = md5_file(app_dir / "requirements.txt")
        if req_before != req_after:
            pip_res = run_hidden([py_console, "-m", "pip", "install", "-r", str(app_dir / "requirements.txt")], app_dir, timeout=600)
            if pip_res.returncode != 0:
                raise RuntimeError((pip_res.stderr or pip_res.stdout or "pip install failed")[-200:])

        pending_file.write_text(json.dumps({"staged": staged, "installed_files": installed_files}), encoding="utf-8")
        proc = launch_detached(py_gui, app_dir / "app.py", app_dir)

        # Wait for new version startup confirmation or immediate crash
        deadline = time.monotonic() + 20.0
        verified = False
        while time.monotonic() < deadline:
            if launch_ok_file.is_file():
                verified = True
                break
            rc = proc.poll()
            if rc is not None:
                if rc == 0:
                    verified = True
                break
            time.sleep(0.25)

        if not verified:
            try:
                proc.terminate()
            except Exception:
                pass
            raise RuntimeError("Updated version failed startup verification")

        notice_file.write_text(
            json.dumps({"kind": "success", "message": f"Updated to Rorishper {staged.get('remote_version') or 'latest'} cleanly"}),
            encoding="utf-8",
        )
    except Exception as exc:
        updater.rollback_from_backup(backup_path, installed_files=installed_files)
        notice_file.write_text(
            json.dumps({"kind": "rollback", "message": f"Update could not start ({exc}); restored previous version."}),
            encoding="utf-8",
        )
        launch_detached(py_gui, app_dir / "app.py", app_dir)
    finally:
        staging = app_dir / ".rorishper_staging"
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        try:
            Path(sys.argv[1]).unlink()
            Path(__file__).unlink()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def launch_staged_installer_and_restart(staged_data: dict, on_before_quit=None) -> tuple[bool, str]:
    """Spawn detached external bootstrapper, cleanly quit current app, replace files, and verify launch."""
    py_console, py_gui = _resolve_python_executables()
    try:
        tmp_dir = Path(tempfile.gettempdir())
        helper_py = tmp_dir / f"rorishper_updater_{os.getpid()}.py"
        cfg_json = tmp_dir / f"rorishper_updater_{os.getpid()}.json"
        helper_py.write_text(_EXTERNAL_BOOTSTRAP_SCRIPT, encoding="utf-8")
        cfg_json.write_text(
            json.dumps(
                {
                    "app_dir": str(APP_DIR),
                    "parent_pid": os.getpid(),
                    "staged": staged_data,
                    "py_console": py_console,
                    "py_gui": py_gui,
                }
            ),
            encoding="utf-8",
        )

        kwargs: dict = {"cwd": str(tmp_dir)}
        if os.name == "nt":
            kwargs["creationflags"] = 0x00000008 | 0x00000200 | subprocess.CREATE_NO_WINDOW
        subprocess.Popen([py_console, str(helper_py), str(cfg_json)], **kwargs)
    except Exception as exc:
        return False, str(exc)

    if on_before_quit:
        try:
            on_before_quit()
        except Exception:
            pass

    sys.exit(0)


def confirm_launch_success() -> None:
    """Signal to any running external updater bootstrapper that the new version booted cleanly."""
    try:
        _atomic_write_json(LAUNCH_OK_FILE, {"ok": True, "timestamp": time.time()})
        if PENDING_STATE_FILE.is_file():
            PENDING_STATE_FILE.unlink()
        if STAGING_DIR.exists():
            shutil.rmtree(STAGING_DIR, ignore_errors=True)
    except Exception:
        pass


def consume_post_update_notice() -> dict | None:
    """Read and remove any one-shot post-update or rollback notification."""
    if not NOTICE_FILE.is_file():
        return None
    try:
        data = json.loads(NOTICE_FILE.read_text(encoding="utf-8"))
        NOTICE_FILE.unlink()
        return data if isinstance(data, dict) else None
    except Exception:
        try:
            NOTICE_FILE.unlink()
        except OSError:
            pass
        return None


def restart_application(on_before_quit=None) -> None:
    """Cleanly relaunch Rorishper and exit the current process."""
    if on_before_quit:
        try:
            on_before_quit()
        except Exception:
            pass

    app_script = APP_DIR / "app.py"
    py_console, py_gui = _resolve_python_executables()

    try:
        if os.name == "nt":
            creationflags = 0x00000008 | 0x00000200
            subprocess.Popen([py_gui, str(app_script)], cwd=str(APP_DIR), creationflags=creationflags)
        else:
            subprocess.Popen([py_gui, str(app_script)], cwd=str(APP_DIR))
    except Exception:
        subprocess.Popen([py_console, str(app_script)], cwd=str(APP_DIR))

    sys.exit(0)
