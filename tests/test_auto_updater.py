"""Tests for zero-Git GitHub main-branch auto-updater."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

from rorishper.services.auto_updater import (
    _is_update_available,
    check_and_stage_update,
    parse_version_tuple,
)


def _build_zip_bytes(entries: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    return buf.getvalue()


class AutoUpdaterTests(unittest.TestCase):
    def test_version_and_commit_comparison(self) -> None:
        self.assertEqual(parse_version_tuple("2.2.1"), (2, 2, 1))
        self.assertTrue(_is_update_available("2.2.0", "", "2.2.1", ""))
        self.assertFalse(_is_update_available("2.2.1", "", "2.2.1", "abcdef1"))
        self.assertTrue(_is_update_available("2.2.1", "1111111", "2.2.1", "2222222"))
        self.assertFalse(_is_update_available("2.2.1", "abcdef1", "2.2.1", "abcdef123456"))

    def test_check_and_stage_update_preserves_user_files_and_stamps_commit(self) -> None:
        zip_bytes = _build_zip_bytes({
            "Rorishper-main/version.json": json.dumps({
                "version": "2.2.2",
                "commit": "",
                "release_date": "2026-12-15",
                "description": "Test release",
            }),
            "Rorishper-main/app.py": "print('updated')\n",
            "Rorishper-main/settings.json": '{"should_not_overwrite": true}\n',
            "Rorishper-main/dictionary.json": '{"should_not_overwrite": true}\n',
        })

        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/version.json":
                    body = json.dumps({"version": "2.2.2", "description": "Test release"}).encode("utf-8")
                    ctype = "application/json"
                elif self.path == "/commit":
                    body = json.dumps({"sha": "deadbeef1234567"}).encode("utf-8")
                    ctype = "application/json"
                elif self.path == "/main.zip":
                    body = zip_bytes
                    ctype = "application/zip"
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        srv = HTTPServer(("127.0.0.1", 0), _Handler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            base = f"http://127.0.0.1:{srv.server_address[1]}"
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                staging = root / "staging"
                with patch(
                    "rorishper.services.auto_updater.load_version_info",
                    return_value={"version": "2.2.0", "commit": ""},
                ):
                    result = check_and_stage_update(
                        app_dir=root / "app",
                        staging_dir=staging,
                        version_url=f"{base}/version.json",
                        commit_url=f"{base}/commit",
                        archive_url=f"{base}/main.zip",
                        install_deps=False,
                    )
                self.assertIsNotNone(result)
                assert result is not None
                self.assertEqual(result["version"], "2.2.2")
                self.assertEqual(result["commit"], "deadbee")
                staged_root = Path(result["staged_root"])
                self.assertTrue((staged_root / "app.py").is_file())
                self.assertFalse((staged_root / "settings.json").exists())
                self.assertFalse((staged_root / "dictionary.json").exists())
                stamped = json.loads((staged_root / "version.json").read_text(encoding="utf-8"))
                self.assertEqual(stamped["commit"], "deadbee")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_zip_slip_rejected(self) -> None:
        bad_zip = _build_zip_bytes({"../../evil.txt": "bad"})

        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/version.json":
                    body = json.dumps({"version": "9.9.9"}).encode("utf-8")
                elif self.path == "/commit":
                    body = json.dumps({"sha": "1234567"}).encode("utf-8")
                else:
                    body = bad_zip
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        srv = HTTPServer(("127.0.0.1", 0), _Handler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            base = f"http://127.0.0.1:{srv.server_address[1]}"
            with tempfile.TemporaryDirectory() as tmp:
                with patch(
                    "rorishper.services.auto_updater.load_version_info",
                    return_value={"version": "2.2.0", "commit": ""},
                ):
                    with self.assertRaises(ValueError):
                        check_and_stage_update(
                            app_dir=Path(tmp) / "app",
                            staging_dir=Path(tmp) / "staging",
                            version_url=f"{base}/version.json",
                            commit_url=f"{base}/commit",
                            archive_url=f"{base}/main.zip",
                            install_deps=False,
                        )
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
