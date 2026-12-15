"""Unit and integration tests for Rorishper 2.0 features."""

from __future__ import annotations

import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from rorishper.config.dictionary import DictionaryEntry, DictionaryManager
from rorishper.config.settings import SettingsManager
from rorishper.constants import CONFIG_SCHEMA_VERSION
from rorishper.platform.gpu_monitor import GpuStatus
from rorishper.services.live_preview_service import reconcile_transcript_windows
from rorishper.services.llm_backends import LLMBackend
from rorishper.services.refinement_service import RefinementService, build_refinement_prompts, detect_app_profile
from rorishper.services.resource_manager import ComputePolicy, ResourceManager
from rorishper.services.runtime_downloader import RuntimeDownloader
from rorishper.services.transcription_service import TranscriptionService


class _DummyTranscription:
    def __init__(self, has_model: bool = False, device: str | None = None):
        self._has_model = has_model
        self._device = device
        self.constraints: tuple[str, int] | None = None
        self.unload_called = False

    def has_model(self) -> bool:
        return self._has_model

    def is_busy(self) -> bool:
        return False

    def get_device_used(self) -> str | None:
        return self._device

    def set_compute_constraints(self, device_preference: str = "auto", cpu_threads: int = 4) -> None:
        self.constraints = (device_preference, cpu_threads)

    def request_unload(self) -> None:
        self.unload_called = True
        self._has_model = False
        self._device = None


class _FailingBackend(LLMBackend):
    @property
    def name(self) -> str:
        return "llama_cpp"

    def is_available(self) -> bool:
        return True

    def start(self, device: str, cpu_threads: int) -> None:
        raise RuntimeError("Simulated LLM failure")

    def refine(self, system_prompt: str, user_prompt: str, timeout: float = 8.0) -> str:
        return ""

    def stop(self) -> None:
        pass


class RorishperV2Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_v2_to_v3_settings_migration_and_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root / "settings.json"
            bak1 = root / "settings.v1.backup.json"
            cfg.write_text(
                json.dumps({"config_version": 2, "model": "medium", "hotkey": ["alt", "shift"]}),
                encoding="utf-8",
            )
            mgr = SettingsManager(config_path=cfg, backup_path=bak1)
            self.assertTrue(mgr.last_migration.migrated)
            self.assertTrue((root / "settings.v2.backup.json").is_file())
            self.assertEqual(mgr.get("config_version"), CONFIG_SCHEMA_VERSION)
            self.assertEqual(mgr.model, "medium")
            self.assertEqual(mgr.operating_mode, "smart")
            self.assertEqual(mgr.llm_model, "qwen3-4b-q4_k_m")

    def test_premiere_pro_and_battery_resource_constraints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mgr = SettingsManager(config_path=root / "s.json", backup_path=root / "b.json")
            trans = _DummyTranscription(has_model=True, device="cuda")

            class _FakeGpuMon:
                def __init__(self, status: GpuStatus):
                    self._status = status

                def query_status(self) -> GpuStatus:
                    return self._status

                def shutdown(self) -> None:
                    pass

            # Premiere / Media Encoder busy -> force CPU fallback
            busy_gpu = GpuStatus(
                available=True,
                name="RTX 4060",
                total_vram_mb=8188,
                free_vram_mb=2400,
                used_vram_mb=5788,
                gpu_util_pct=82,
                creative_apps=("adobe media encoder.exe",),
                creative_app_busy=True,
            )
            rm = ResourceManager(mgr, trans, gpu_monitor=_FakeGpuMon(busy_gpu))
            with patch("rorishper.services.resource_manager.get_system_power_status", return_value={
                "ac_online": True, "battery_pct": 100, "has_battery": False, "battery_saver": False
            }):
                policy = rm.prepare_for_whisper(wants_llm=True)
            self.assertEqual(policy.whisper_device, "cpu")
            self.assertTrue(policy.resource_constrained)
            self.assertEqual(policy.llm_device, "cpu")
            self.assertTrue(trans.unload_called)

            # Battery Saver active -> disable LLM
            idle_gpu = GpuStatus(available=True, total_vram_mb=8188, free_vram_mb=7200, gpu_util_pct=5)
            rm2 = ResourceManager(mgr, _DummyTranscription(), gpu_monitor=_FakeGpuMon(idle_gpu))
            with patch("rorishper.services.resource_manager.get_system_power_status", return_value={
                "ac_online": False, "battery_pct": 40, "has_battery": True, "battery_saver": True
            }):
                policy2 = rm2.evaluate_policy(wants_llm=True)
            self.assertFalse(policy2.llm_allowed)
            self.assertTrue(policy2.battery_constrained)

    def test_dictionary_selective_matching_and_hints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dm = DictionaryManager(path=Path(tmp) / "dictionary.json")
            dm.upsert_entry(DictionaryEntry(term="Rorishper", aliases=["rory spur"], category="product"))
            dm.upsert_entry(DictionaryEntry(term="PySide6", category="technical"))
            dm.upsert_entry(DictionaryEntry(term="Kubernetes", category="technical"))

            prompt, hotwords = dm.build_whisper_hints()
            self.assertIn("Rorishper", prompt or "")
            self.assertIn("PySide6", hotwords or "")

            matched = dm.match_relevant_entries("I am building rory spur with PySide6 today")
            terms = [m.term for m in matched]
            self.assertIn("Rorishper", terms)
            self.assertIn("PySide6", terms)
            self.assertNotIn("Kubernetes", terms)

    def test_app_profile_and_refinement_raw_fallback(self) -> None:
        self.assertEqual(detect_app_profile("WindowsTerminal.exe", ""), "terminal")
        self.assertEqual(detect_app_profile("Code.exe", "main.py"), "code_editor")
        self.assertEqual(detect_app_profile("chrome.exe", "Inbox - Gmail"), "email")

        sys_p, _ = build_refinement_prompts("first buy milk second buy bread", "English", "email", [])
        self.assertIn("numbered list", sys_p)
        self.assertIn("Paragraphs", sys_p)
        self.assertIn("structured email", sys_p)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mgr = SettingsManager(config_path=root / "s.json", backup_path=root / "b.json")
            dm = DictionaryManager(path=root / "d.json")
            rm = ResourceManager(mgr, _DummyTranscription())
            ref = RefinementService(mgr, dm, rm, {"llama_cpp": _FailingBackend()})

            results: list[tuple[str, str, str, bool]] = []
            ref.refinement_ready.connect(lambda f, r, p, w: results.append((f, r, p, w)))

            policy = ComputePolicy(
                whisper_device="cpu", llm_allowed=True, llm_device="cpu",
                cpu_threads=4, resource_constrained=False, battery_constrained=False,
                reason="test", gpu_status=GpuStatus(),
            )
            ref.refine_async("hello world raw text", "English", policy, {"process_name": "notepad.exe", "window_title": ""})

            for _ in range(40):
                self._app.processEvents()
                if results:
                    break
                threading.Event().wait(0.02)

            self.assertEqual(len(results), 1)
            self.assertEqual(results[0][0], "hello world raw text")
            self.assertFalse(results[0][3])

    def test_live_preview_word_reconciliation(self) -> None:
        committed, c_str, t_str = reconcile_transcript_windows([], [], "hello world this is a test")
        self.assertEqual(c_str, "hello world this is")
        self.assertEqual(t_str, "a test")

        committed2, c_str2, t_str2 = reconcile_transcript_windows(committed, t_str.split(), "this is a test of streaming")
        self.assertEqual(c_str2, "hello world this is a test")
        self.assertEqual(t_str2, "of streaming")

    def test_runtime_downloader_sha256_verification(self) -> None:
        payload = b"test-gguf-binary-payload" * 1024
        good_sha = hashlib.sha256(payload).hexdigest()

        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        srv = HTTPServer(("127.0.0.1", 0), _Handler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                dl = RuntimeDownloader(downloads_dir=Path(tmp))
                dest = Path(tmp) / "model.bin"
                url = f"http://127.0.0.1:{srv.server_address[1]}/model.bin"
                dl._download_file_resumable(url, dest, "Test", expected_sha256=good_sha)
                self.assertTrue(dest.is_file())

                with self.assertRaises(ValueError):
                    dl._download_file_resumable(url, Path(tmp) / "bad.bin", "Bad", expected_sha256="0" * 64)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_transcription_service_unload_pending_updates_ready_and_allows_wake(self) -> None:
        svc = TranscriptionService()
        try:
            with svc._state_lock:
                svc._model = object()
                svc._loaded_model_name = "large-v3-turbo"
                svc._device_used = "cuda"

            self.assertTrue(svc.is_ready())
            self.assertFalse(svc.is_unloading())

            # Stop worker briefly or patch _cmd_queue? Wait: worker is running!
            # We can test request_load right after request_unload on the live service.
            with patch.object(svc, "_load_model_with_fallback", return_value=(object(), "cpu", "test")):
                svc.request_unload()
                # Immediately (even before worker drains), is_ready() must be False so callers know it is waking/sleeping
                # Note: worker may drain very fast, so either is_unloading() is True or has_model() is False; either way is_ready() is False.
                self.assertFalse(svc.is_ready())
                started = svc.request_load("large-v3-turbo", force=False, quiet_status=True)
                self.assertTrue(started)

                deadline = threading.Event()
                for _ in range(50):
                    self._app.processEvents()
                    if svc.is_ready():
                        break
                    deadline.wait(0.02)
                self.assertTrue(svc.is_ready())
                self.assertFalse(svc.is_unloading())
                self.assertEqual(svc.get_device_used(), "cpu")
        finally:
            svc.stop()


if __name__ == "__main__":
    unittest.main()
