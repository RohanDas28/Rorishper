"""End-to-end upgrade tests simulating v1.1.1 -> v2.0.0 -> v2.0.1 upgrades & rollback."""

from __future__ import annotations

import functools
import http.server
import json
import os
from pathlib import Path
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent
V1_COMMIT = "69ddd6e"


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


class _LocalGitHubMock:
    def __init__(self, directory: Path):
        self.directory = directory
        self.httpd: socketserver.TCPServer | None = None
        self.thread: threading.Thread | None = None
        self.port = 0

    def __enter__(self):
        self._prev_no_proxy = os.environ.get("NO_PROXY")
        os.environ["NO_PROXY"] = "127.0.0.1,localhost"
        handler = functools.partial(_QuietHandler, directory=str(self.directory))
        self.httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
        if self._prev_no_proxy is None:
            os.environ.pop("NO_PROXY", None)
        else:
            os.environ["NO_PROXY"] = self._prev_no_proxy

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"


def _package_current_v2_workspace(dest_zip: Path, override_version: dict | None = None, break_app: bool = False) -> None:
    """Bundle the current v2.0.0 workspace files into a GitHub-style ZIP archive."""
    dest_zip.parent.mkdir(parents=True, exist_ok=True)
    include_roots = [
        "app.py",
        "updater.py",
        "version.json",
        "requirements.txt",
        "pyproject.toml",
        "run.bat",
        "launch.vbs",
        "settings.json",
        "rorishper",
        "icons",
        "packaging",
    ]
    exclude_names = {"__pycache__", ".venv", ".git", ".pytest_cache"}

    with zipfile.ZipFile(dest_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for entry in include_roots:
            src = REPO_ROOT / entry
            if not src.exists():
                continue
            if src.is_file():
                if entry == "version.json" and override_version is not None:
                    zf.writestr(f"Rorishper-main/{entry}", json.dumps(override_version, indent=2))
                elif entry == "app.py" and break_app:
                    zf.writestr(f"Rorishper-main/{entry}", "raise RuntimeError('Simulated v2.0.2 broken release!')\n")
                else:
                    zf.write(src, f"Rorishper-main/{entry}")
            else:
                for item in src.rglob("*"):
                    if any(part in exclude_names for part in item.parts):
                        continue
                    if item.is_file():
                        rel = item.relative_to(REPO_ROOT).as_posix()
                        zf.write(item, f"Rorishper-main/{rel}")


class UpgradeFromV1Tests(unittest.TestCase):
    def _extract_v1_release(self, dest_dir: Path) -> None:
        archive_zip = dest_dir.parent / "v1.1.1.zip"
        subprocess.run(
            ["git", "archive", "--format=zip", V1_COMMIT, "-o", str(archive_zip)],
            cwd=REPO_ROOT,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        dest_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(archive_zip, "r") as zf:
            zf.extractall(dest_dir)

    def test_v1_1_1_zip_upgrade_to_v2_preserves_settings_models_and_boots_pyside6(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install_dir = root / "Rorishper_v1_install"
            srv_dir = root / "mock_github"

            # 1. Install exact released v1.1.1 copy + custom user preferences + cached models
            self._extract_v1_release(install_dir)
            custom_v1_settings = {
                "hotkey": ["ctrl", "space"],
                "model": "small",
                "paste": False,
                "idle_unload": False,
                "show_overlay": True,
                "animation_style": "Glowing Bars (Capsule)",
                "auto_update": True,
                "language": "auto",
                "model_paths": {"small": str(install_dir / "models" / "small")},
            }
            (install_dir / "settings.json").write_text(json.dumps(custom_v1_settings, indent=2), encoding="utf-8")
            (install_dir / "models" / "small").mkdir(parents=True)
            (install_dir / "models" / "small" / "model.bin").write_bytes(b"cached-small-weights")
            (install_dir / "huggingface" / "hub").mkdir(parents=True)
            (install_dir / "huggingface" / "hub" / "marker.txt").write_text("cached", encoding="utf-8")

            # 2. Build v2.0.0 archive from current workspace and serve via local HTTP
            v2_sha = "2000000000000000000000000000000000000002"
            v2_zip_path = srv_dir / "RohanDas28" / "Rorishper" / "zip" / v2_sha
            _package_current_v2_workspace(
                v2_zip_path,
                override_version={
                    "version": "2.0.0",
                    "commit": v2_sha[:7],
                    "release_date": "2026-12-09",
                    "description": "v2.0.0",
                },
            )
            api_commits = srv_dir / "repos" / "RohanDas28" / "Rorishper" / "commits"
            api_commits.mkdir(parents=True)
            (api_commits / "main").write_text(json.dumps({"sha": v2_sha}), encoding="utf-8")

            with _LocalGitHubMock(srv_dir) as srv:
                # Run v1.1.1's ACTUAL updater.py inside a child Python process using monkeypatched URLs
                # (exact same code path executed when v1.1.1 updates from GitHub!)
                v1_upgrade_driver = f"""
import json, sys, urllib.request
sys.path.insert(0, {str(install_dir)!r})
import updater

# Rewrite github.com / api.github.com / codeload.github.com requests in v1 updater to local mock server
_orig_urlopen = urllib.request.urlopen
def _local_urlopen(req, *args, **kwargs):
    url = req.full_url if hasattr(req, "full_url") else str(req)
    for host in ("https://api.github.com", "https://raw.githubusercontent.com", "https://codeload.github.com", "https://github.com"):
        if url.startswith(host):
            new_url = {srv.base_url!r} + url[len(host):]
            if hasattr(req, "full_url"):
                req = urllib.request.Request(new_url, headers=dict(req.header_items()))
            else:
                req = new_url
            break
    return _orig_urlopen(req, *args, **kwargs)
urllib.request.urlopen = _local_urlopen

# Keep pip fast/no-op in isolated test since current .venv already holds PySide6 & deps
updater._file_md5 = lambda p: "unchanged"

has_upd, info, msg = updater.check_for_updates()
assert has_upd, f"v1.1.1 failed to discover v2.0.0: {{msg}}"
ok, apply_msg = updater.apply_update(info)
assert ok, f"v1.1.1 failed to apply v2.0.0: {{apply_msg}}"
print("V1_APPLY_OK", info.get("remote_commit"))
"""
                res = subprocess.run(
                    [sys.executable, "-c", v1_upgrade_driver],
                    cwd=install_dir,
                    capture_output=True,
                    text=True,
                    timeout=60,
                )
                self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
                self.assertIn("V1_APPLY_OK", res.stdout)

                # 3. Verify v1.1.1 preserved user settings & model caches while replacing code with v2.0.0
                self.assertTrue((install_dir / "rorishper" / "main.py").is_file())
                self.assertTrue((install_dir / "models" / "small" / "model.bin").is_file())
                self.assertTrue((install_dir / "huggingface" / "hub" / "marker.txt").is_file())
                self.assertEqual(
                    json.loads((install_dir / "settings.json").read_text(encoding="utf-8"))["hotkey"],
                    ["ctrl", "space"],
                )

                # 4. Boot upgraded v2.0.0 SettingsManager & PySide6 UI from the upgraded install_dir!
                v2_boot_check = f"""
import json, sys
sys.path.insert(0, {str(install_dir)!r})
from pathlib import Path
from PySide6.QtWidgets import QApplication
from rorishper.config.settings import SettingsManager
from rorishper.app.application import create_qt_application
from rorishper.ui.main_window import MainWindow
import updater

mgr = SettingsManager()
assert mgr.last_migration.migrated, "Expected v1->v2 settings migration"
assert mgr.last_migration.backup_created, "Expected v1 settings backup"
assert mgr.hotkey == ["ctrl", "space"], mgr.hotkey
assert mgr.model == "small", mgr.model
assert mgr.paste is False
assert mgr.idle_unload is False
assert mgr.show_overlay is True
assert mgr.animation_style == "Glowing Bars (Capsule)"
assert mgr.model_paths["small"].endswith("small")

app = create_qt_application(["app.py"])
ver_info = updater.get_local_version_info()
assert ver_info["version"] == "2.0.0", ver_info
win = MainWindow(
    models=mgr.available_models(mgr.model),
    settings_dict=mgr.as_dict(),
    version_info=ver_info,
    cache_root=str(Path({str(install_dir)!r}) / "huggingface"),
    cuda_available=False,
    can_minimize_to_tray_fn=lambda: False,
)
win.show()
app.processEvents()
win.prepare_force_quit()
win.close()
print("V2_BOOT_OK")
"""
                res2 = subprocess.run(
                    [sys.executable, "-c", v2_boot_check],
                    cwd=install_dir,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                self.assertEqual(res2.returncode, 0, res2.stderr + res2.stdout)
                self.assertIn("V2_BOOT_OK", res2.stdout)
                self.assertTrue((install_dir / "settings.v1.backup.json").is_file())

                # 5. Verify upgraded v2.0.0 can discover & install a subsequent v2.0.1 update,
                #    and automatically roll back if a subsequent v2.0.2 update fails!
                v201_sha = "2010000000000000000000000000000000000201"
                _package_current_v2_workspace(
                    srv_dir / "RohanDas28" / "Rorishper" / "zip" / v201_sha,
                    override_version={"version": "2.0.1", "commit": v201_sha[:7], "description": "Patch 2.0.1"},
                )
                (api_commits / "main").write_text(json.dumps({"sha": v201_sha}), encoding="utf-8")
                raw_ver_dir = srv_dir / "RohanDas28" / "Rorishper" / "main"
                raw_ver_dir.mkdir(parents=True, exist_ok=True)
                (raw_ver_dir / "version.json").write_text(
                    json.dumps({"version": "2.0.1", "commit": v201_sha[:7], "description": "Patch 2.0.1"}),
                    encoding="utf-8",
                )

                v201_env = dict(os.environ)
                v201_env["RORISHPER_API_BASE"] = srv.base_url
                v201_env["RORISHPER_RAW_BASE"] = srv.base_url
                v201_env["RORISHPER_CODELOAD_BASE"] = srv.base_url
                v201_env["RORISHPER_GITHUB_BASE"] = srv.base_url

                v2_subsequent = f"""
import sys
sys.path.insert(0, {str(install_dir)!r})
import updater
has_upd, info, msg = updater.check_for_updates()
assert has_upd and info["remote_version"] == "2.0.1", (has_upd, info, msg)
ok, amsg = updater.apply_update(info)
assert ok, amsg
assert updater.get_local_version_info()["version"] == "2.0.1"
has_upd2, _, _ = updater.check_for_updates()
assert not has_upd2, "Should not offer 2.0.1 twice"
print("V201_OK")
"""
                res3 = subprocess.run(
                    [sys.executable, "-c", v2_subsequent],
                    cwd=install_dir,
                    env=v201_env,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                self.assertEqual(res3.returncode, 0, res3.stderr + res3.stdout)
                self.assertIn("V201_OK", res3.stdout)

                # 6. Simulate failed staged v2.0.2 external bootstrapper launch -> auto-rollback to 2.0.1!
                v202_sha = "2020000000000000000000000000000000000202"
                _package_current_v2_workspace(
                    srv_dir / "RohanDas28" / "Rorishper" / "zip" / v202_sha,
                    override_version={"version": "2.0.2", "commit": v202_sha[:7], "description": "Broken 2.0.2"},
                    break_app=True,
                )
                (api_commits / "main").write_text(json.dumps({"sha": v202_sha}), encoding="utf-8")
                (raw_ver_dir / "version.json").write_text(
                    json.dumps({"version": "2.0.2", "commit": v202_sha[:7], "description": "Broken 2.0.2"}),
                    encoding="utf-8",
                )

                # Stage v2.0.2, simulate external bootstrapper verifying broken app.py & auto-rolling back
                rollback_test = f"""
import json, subprocess, sys
sys.path.insert(0, {str(install_dir)!r})
from pathlib import Path
import updater

has_upd, info, msg = updater.check_for_updates()
assert has_upd and info["remote_version"] == "2.0.2"
ok_bak, bak_path, _ = updater.create_backup()
assert ok_bak
ok_st, staged, st_msg = updater.stage_update(info)
assert ok_st, st_msg

installed = updater._copy_app_tree(Path(staged["payload_dir"]), updater.APP_DIR, skip_protected=True)
proc = subprocess.run([sys.executable, str(updater.APP_DIR / "app.py")], cwd=updater.APP_DIR, capture_output=True, text=True)
assert proc.returncode != 0, "Expected broken v2.0.2 app.py to fail"

ok_rb, rb_msg = updater.rollback_from_backup(bak_path, installed_files=installed)
assert ok_rb, rb_msg
assert updater.get_local_version_info()["version"] == "2.0.1"
assert json.loads((updater.APP_DIR / "settings.json").read_text(encoding="utf-8"))["hotkey"] == ["ctrl", "space"]
print("ROLLBACK_OK")
"""
                res4 = subprocess.run(
                    [sys.executable, "-c", rollback_test],
                    cwd=install_dir,
                    env=v201_env,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                self.assertEqual(res4.returncode, 0, res4.stderr + res4.stdout)
                self.assertIn("ROLLBACK_OK", res4.stdout)

    def test_v1_1_1_git_upgrade_with_dirty_settings_succeeds_without_conflict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bare = root / "bare.git"
            seed = root / "seed"
            user_clone = root / "user_clone"

            # Create bare repo seeded with exact v1.1.1 files
            subprocess.run(["git", "init", "--bare", "--initial-branch=main", str(bare)], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            subprocess.run(["git", "clone", str(bare), str(seed)], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=seed, check=True)
            subprocess.run(["git", "config", "user.name", "Tester"], cwd=seed, check=True)

            self._extract_v1_release(seed)
            subprocess.run(["git", "add", "."], cwd=seed, check=True)
            subprocess.run(["git", "commit", "-m", "v1.1.1"], cwd=seed, check=True, stdout=subprocess.PIPE)
            subprocess.run(["git", "branch", "-M", "main"], cwd=seed, check=True)
            subprocess.run(["git", "push", "-u", "origin", "main"], cwd=seed, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

            # User clones v1.1.1 and modifies tracked settings.json locally
            subprocess.run(["git", "clone", str(bare), str(user_clone)], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            subprocess.run(["git", "config", "user.email", "user@example.com"], cwd=user_clone, check=True)
            subprocess.run(["git", "config", "user.name", "User"], cwd=user_clone, check=True)
            (user_clone / "settings.json").write_text(
                json.dumps({"hotkey": ["ctrl", "alt"], "model": "base", "paste": False}, indent=2),
                encoding="utf-8",
            )

            # Seed repo pushes v2.0.0 (preserving tracked settings.json untouched in git)
            pkg_tmp = root / "v2.zip"
            _package_current_v2_workspace(pkg_tmp)
            with zipfile.ZipFile(pkg_tmp, "r") as zf:
                for name in zf.namelist():
                    if name.endswith("/"):
                        continue
                    rel = name.split("/", 1)[1]
                    if rel == "settings.json":
                        continue
                    dest = seed / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(zf.read(name))
            subprocess.run(["git", "add", "."], cwd=seed, check=True)
            subprocess.run(["git", "commit", "-m", "v2.0.0"], cwd=seed, check=True, stdout=subprocess.PIPE)
            subprocess.run(["git", "push", "origin", "main"], cwd=seed, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

            # Run v1.1.1 updater in user_clone -> verifies stash + pull + stash pop has ZERO conflict
            driver = f"""
import json, sys
sys.path.insert(0, {str(user_clone)!r})
import updater
updater._file_md5 = lambda p: "unchanged"
has_upd, info, msg = updater.check_for_updates()
assert has_upd and info["mode"] == "git", (has_upd, info, msg)
ok, amsg = updater.apply_update(info)
assert ok, amsg
saved = json.loads((updater.APP_DIR / "settings.json").read_text(encoding="utf-8"))
assert saved["hotkey"] == ["ctrl", "alt"], saved
assert saved["model"] == "base", saved
print("GIT_UPGRADE_OK")
"""
            res = subprocess.run(
                [sys.executable, "-c", driver],
                cwd=user_clone,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            self.assertIn("GIT_UPGRADE_OK", res.stdout)


if __name__ == "__main__":
    unittest.main()
