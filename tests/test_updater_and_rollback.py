"""Tests for updater v2.0: version comparison, archive validation, error isolation, and rollback."""

from __future__ import annotations

import functools
import hashlib
import http.server
import json
import os
from pathlib import Path
import shutil
import socketserver
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

import updater


def _build_zip_from_dict(zip_path: Path, files: dict[str, str | bytes], root_prefix: str = "Rorishper-main") -> str:
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel, content in files.items():
            arcname = f"{root_prefix}/{rel}" if root_prefix else rel
            data = content.encode("utf-8") if isinstance(content, str) else content
            zf.writestr(arcname, data)
    h = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    return h


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


class _TestHTTPServer:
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


class UpdaterAndRollbackTests(unittest.TestCase):
    def test_single_source_version_matches_version_json(self) -> None:
        import rorishper

        expected = json.loads((Path(updater.__file__).parent / "version.json").read_text(encoding="utf-8"))["version"]
        self.assertEqual(rorishper.__version__, expected)
        self.assertEqual(updater.get_local_version_info()["version"], expected)

    def _configure_temp_updater_paths(self, root: Path):
        return (
            patch.object(updater, "APP_DIR", root),
            patch.object(updater, "CONFIG_PATH", root / "settings.json"),
            patch.object(updater, "VERSION_FILE", root / "version.json"),
            patch.object(updater, "REQUIREMENTS_FILE", root / "requirements.txt"),
            patch.object(updater, "STAGING_DIR", root / ".rorishper_staging"),
            patch.object(updater, "BACKUP_DIR", root / ".rorishper_backup"),
            patch.object(updater, "BACKUP_PREV_DIR", root / ".rorishper_backup" / "prev"),
            patch.object(updater, "PENDING_STATE_FILE", root / ".rorishper_update_pending.json"),
            patch.object(updater, "LAUNCH_OK_FILE", root / ".rorishper_launch_ok"),
            patch.object(updater, "NOTICE_FILE", root / ".rorishper_update_notice.json"),
        )

    def test_zip_update_validation_apply_no_repeat_offer_and_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app_dir = root / "install"
            srv_dir = root / "server"
            app_dir.mkdir()
            srv_dir.mkdir()

            # Initial local v2.0.0 installation + protected user files
            (app_dir / "app.py").write_text("# v2.0.0\nprint('v2.0.0')\n", encoding="utf-8")
            (app_dir / "updater.py").write_text("# updater v2.0.0\n", encoding="utf-8")
            (app_dir / "requirements.txt").write_text("PySide6>=6.7,<7\n", encoding="utf-8")
            (app_dir / "version.json").write_text(
                json.dumps({"version": "2.0.0", "commit": "aaa1111", "description": "Initial 2.0"}),
                encoding="utf-8",
            )
            user_settings = {"hotkey": ["ctrl", "space"], "model": "small", "paste": False}
            (app_dir / "settings.json").write_text(json.dumps(user_settings), encoding="utf-8")
            (app_dir / "models" / "small").mkdir(parents=True)
            (app_dir / "models" / "small" / "model.bin").write_bytes(b"weights")

            # Prepare server metadata & ZIP for v2.0.1
            commit_sha = "bbbb2222cccc3333dddd4444eeee5555ffff6666"
            pkg_files = {
                "app.py": "# v2.0.1\nprint('v2.0.1')\n",
                "updater.py": "# updater v2.0.1\n",
                "requirements.txt": "PySide6>=6.7,<7\n",
                "version.json": json.dumps({"version": "2.0.1", "commit": "bbbb222", "description": "Patch 2.0.1"}),
                "settings.json": json.dumps({"hotkey": ["alt", "shift"], "model": "tiny"}),  # must NOT overwrite user!
                "rorishper/new_module.py": "VALUE = 201\n",
            }
            zip_rel = f"{updater.REPO_OWNER}/{updater.REPO_NAME}/zip/{commit_sha}"
            sha256 = _build_zip_from_dict(srv_dir / zip_rel, pkg_files)

            api_dir = srv_dir / "repos" / updater.REPO_OWNER / updater.REPO_NAME / "commits"
            api_dir.mkdir(parents=True)
            (api_dir / updater.BRANCH).write_text(json.dumps({"sha": commit_sha}), encoding="utf-8")

            raw_dir = srv_dir / updater.REPO_OWNER / updater.REPO_NAME / updater.BRANCH
            raw_dir.mkdir(parents=True)
            (raw_dir / "version.json").write_text(
                json.dumps(
                    {
                        "version": "2.0.1",
                        "commit": "bbbb222",
                        "description": "Patch 2.0.1",
                        "sha256": sha256,
                    }
                ),
                encoding="utf-8",
            )

            with _TestHTTPServer(srv_dir) as srv:
                patches = self._configure_temp_updater_paths(app_dir) + (
                    patch.object(updater, "GITHUB_API_BASE", srv.base_url),
                    patch.object(updater, "GITHUB_RAW_BASE", srv.base_url),
                    patch.object(updater, "GITHUB_CODELOAD_BASE", srv.base_url),
                    patch.object(updater, "GITHUB_WEB_BASE", srv.base_url),
                )
                for p in patches:
                    p.start()
                try:
                    # 1. Discover v2.0.1
                    has_upd, info, msg = updater.check_for_updates()
                    self.assertTrue(has_upd, msg)
                    self.assertEqual(info["remote_version"], "2.0.1")

                    # 2. Apply v2.0.1 update
                    ok, apply_msg = updater.apply_update(info)
                    self.assertTrue(ok, apply_msg)
                    self.assertIn("v2.0.1", (app_dir / "app.py").read_text(encoding="utf-8"))
                    self.assertTrue((app_dir / "rorishper" / "new_module.py").is_file())

                    # User settings and models preserved
                    self.assertEqual(json.loads((app_dir / "settings.json").read_text(encoding="utf-8")), user_settings)
                    self.assertEqual((app_dir / "models" / "small" / "model.bin").read_bytes(), b"weights")

                    # 3. Does not repeatedly offer completed v2.0.1 update
                    has_upd_again, _, msg_again = updater.check_for_updates()
                    self.assertFalse(has_upd_again, msg_again)

                    # 4. Rollback restores v2.0.0 cleanly while keeping settings & models
                    ok_rb, rb_msg = updater.rollback_from_backup()
                    self.assertTrue(ok_rb, rb_msg)
                    self.assertIn("v2.0.0", (app_dir / "app.py").read_text(encoding="utf-8"))
                    self.assertEqual(json.loads((app_dir / "settings.json").read_text(encoding="utf-8")), user_settings)
                    self.assertEqual((app_dir / "models" / "small" / "model.bin").read_bytes(), b"weights")
                finally:
                    for p in patches:
                        p.stop()

    def test_security_and_corrupt_archive_rejections(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            extract_dir = root / "ext"

            # ZipSlip traversal attempt
            evil_zip = root / "evil.zip"
            with zipfile.ZipFile(evil_zip, "w") as zf:
                zf.writestr("../../outside.txt", "pwned")
            ok, _, msg = updater._validate_and_extract_zip(evil_zip, extract_dir)
            self.assertFalse(ok)
            self.assertIn("Unsafe path", msg)
            self.assertFalse((root / "outside.txt").exists())

            # SHA-256 mismatch rejection
            good_zip = root / "good.zip"
            _build_zip_from_dict(good_zip, {"app.py": "print('ok')"})
            ok2, _, msg2 = updater._validate_and_extract_zip(good_zip, extract_dir, expected_sha256="0" * 64)
            self.assertFalse(ok2)
            self.assertIn("checksum", msg2.lower())

            # Corrupt / truncated archive rejection
            bad_zip = root / "truncated.zip"
            bad_zip.write_bytes(good_zip.read_bytes()[:32])
            ok3, _, _ = updater._validate_and_extract_zip(bad_zip, extract_dir)
            self.assertFalse(ok3)

    def test_git_mode_behind_and_ahead_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bare = root / "remote.git"
            dev = root / "dev"
            user = root / "user"

            subprocess.run(["git", "init", "--bare", "--initial-branch=main", str(bare)], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            subprocess.run(["git", "clone", str(bare), str(dev)], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=dev, check=True)
            subprocess.run(["git", "config", "user.name", "Tester"], cwd=dev, check=True)

            (dev / "app.py").write_text("print('v1')\n", encoding="utf-8")
            (dev / "version.json").write_text(json.dumps({"version": "2.0.0", "commit": "1"}), encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=dev, check=True)
            subprocess.run(["git", "commit", "-m", "v2.0.0"], cwd=dev, check=True, stdout=subprocess.PIPE)
            subprocess.run(["git", "branch", "-M", "main"], cwd=dev, check=True)
            subprocess.run(["git", "push", "-u", "origin", "main"], cwd=dev, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

            subprocess.run(["git", "clone", str(bare), str(user)], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=user, check=True)
            subprocess.run(["git", "config", "user.name", "Tester"], cwd=user, check=True)

            # Push v2.0.1 to bare repo
            (dev / "app.py").write_text("print('v2.0.1')\n", encoding="utf-8")
            (dev / "version.json").write_text(json.dumps({"version": "2.0.1", "commit": "2"}), encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=dev, check=True)
            subprocess.run(["git", "commit", "-m", "v2.0.1"], cwd=dev, check=True, stdout=subprocess.PIPE)
            subprocess.run(["git", "push", "origin", "main"], cwd=dev, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

            patches = self._configure_temp_updater_paths(user)
            for p in patches:
                p.start()
            try:
                has_upd, info, _ = updater.check_for_updates()
                self.assertTrue(has_upd)
                self.assertEqual(info["mode"], "git")
                self.assertEqual(info["remote_version"], "2.0.1")

                ok, msg = updater.apply_update(info)
                self.assertTrue(ok, msg)
                self.assertIn("v2.0.1", (user / "app.py").read_text(encoding="utf-8"))

                # Up to date now
                has_upd2, _, _ = updater.check_for_updates()
                self.assertFalse(has_upd2)

                # Local commit ahead of origin/main must NOT offer downgrade
                (user / "app.py").write_text("print('v2.0.2-dev')\n", encoding="utf-8")
                subprocess.run(["git", "add", "app.py"], cwd=user, check=True)
                subprocess.run(["git", "commit", "-m", "dev"], cwd=user, check=True, stdout=subprocess.PIPE)
                has_upd3, _, msg3 = updater.check_for_updates()
                self.assertFalse(has_upd3, msg3)
            finally:
                for p in patches:
                    p.stop()

    def test_external_bootstrapper_verified_launch_and_auto_rollback(self) -> None:
        """Exercise the real detached external bootstrapper script for both success and crash-rollback."""
        import sys
        import time

        root = Path(tempfile.mkdtemp(prefix="rorishper_boot_test_"))
        try:
            install_dir = root / "app_install"
            stage_ok = root / "stage_ok"
            stage_bad = root / "stage_bad"
            install_dir.mkdir()
            stage_ok.mkdir()
            stage_bad.mkdir()

            # Initial v2.0.0 installation
            (install_dir / "updater.py").write_text(
                (Path(updater.__file__)).read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            (install_dir / "requirements.txt").write_text("PySide6>=6.7,<7\n", encoding="utf-8")
            (install_dir / "settings.json").write_text(json.dumps({"model": "small", "hotkey": ["ctrl", "space"]}), encoding="utf-8")
            (install_dir / "version.json").write_text(json.dumps({"version": "2.0.0", "commit": "1111111"}), encoding="utf-8")
            (install_dir / "app.py").write_text(
                "import json\nfrom pathlib import Path\n"
                "(Path(__file__).parent / '.rorishper_launch_ok').write_text(json.dumps({'ok': True}), encoding='utf-8')\n",
                encoding="utf-8",
            )

            # 1. Valid v2.0.1 update that signals launch_ok cleanly
            (stage_ok / "app.py").write_text(
                "import json\nfrom pathlib import Path\n"
                "(Path(__file__).parent / '.rorishper_launch_ok').write_text(json.dumps({'ok': True}), encoding='utf-8')\n",
                encoding="utf-8",
            )
            (stage_ok / "version.json").write_text(json.dumps({"version": "2.0.1", "commit": "2222222"}), encoding="utf-8")
            (stage_ok / "requirements.txt").write_text("PySide6>=6.7,<7\n", encoding="utf-8")

            helper_py = root / "helper.py"
            cfg_ok = root / "cfg_ok.json"
            helper_py.write_text(updater._EXTERNAL_BOOTSTRAP_SCRIPT, encoding="utf-8")
            cfg_ok.write_text(
                json.dumps(
                    {
                        "app_dir": str(install_dir),
                        "parent_pid": 0,
                        "staged": {
                            "mode": "download",
                            "payload_dir": str(stage_ok),
                            "remote_commit": "2222222",
                            "remote_version": "2.0.1",
                        },
                        "py_console": sys.executable,
                        "py_gui": sys.executable,
                    }
                ),
                encoding="utf-8",
            )
            res = subprocess.run([sys.executable, str(helper_py), str(cfg_ok)], capture_output=True, text=True, timeout=30)
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            self.assertEqual(json.loads((install_dir / "version.json").read_text(encoding="utf-8"))["version"], "2.0.1")
            notice = json.loads((install_dir / ".rorishper_update_notice.json").read_text(encoding="utf-8"))
            self.assertEqual(notice["kind"], "success")

            # 2. Broken v2.0.2 update that crashes on startup -> automatic rollback to v2.0.1!
            (stage_bad / "app.py").write_text("raise SystemExit(2)\n", encoding="utf-8")
            (stage_bad / "version.json").write_text(json.dumps({"version": "2.0.2", "commit": "3333333"}), encoding="utf-8")
            (stage_bad / "requirements.txt").write_text("PySide6>=6.7,<7\n", encoding="utf-8")
            (stage_bad / "bad_extra_file.py").write_text("X = 1\n", encoding="utf-8")

            helper_py2 = root / "helper2.py"
            cfg_bad = root / "cfg_bad.json"
            helper_py2.write_text(updater._EXTERNAL_BOOTSTRAP_SCRIPT, encoding="utf-8")
            cfg_bad.write_text(
                json.dumps(
                    {
                        "app_dir": str(install_dir),
                        "parent_pid": 0,
                        "staged": {
                            "mode": "download",
                            "payload_dir": str(stage_bad),
                            "remote_commit": "3333333",
                            "remote_version": "2.0.2",
                        },
                        "py_console": sys.executable,
                        "py_gui": sys.executable,
                    }
                ),
                encoding="utf-8",
            )
            res2 = subprocess.run([sys.executable, str(helper_py2), str(cfg_bad)], capture_output=True, text=True, timeout=30)
            self.assertEqual(res2.returncode, 0, res2.stderr + res2.stdout)
            # Rolled back to 2.0.1, removed bad extra file, preserved user settings, wrote rollback notice!
            self.assertEqual(json.loads((install_dir / "version.json").read_text(encoding="utf-8"))["version"], "2.0.1")
            self.assertFalse((install_dir / "bad_extra_file.py").exists())
            self.assertEqual(json.loads((install_dir / "settings.json").read_text(encoding="utf-8"))["model"], "small")
            notice2 = json.loads((install_dir / ".rorishper_update_notice.json").read_text(encoding="utf-8"))
            self.assertEqual(notice2["kind"], "rollback")

            # Wait briefly for the relaunched v2.0.1 app.py to signal launch_ok & exit
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline and not (install_dir / ".rorishper_launch_ok").is_file():
                time.sleep(0.1)
            self.assertTrue((install_dir / ".rorishper_launch_ok").is_file())
            time.sleep(0.3)
        finally:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
