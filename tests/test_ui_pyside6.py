"""PySide6 UI, visualizer, floating overlay, animation interruption, and controller integration tests."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent, QImage, QPainter
from PySide6.QtWidgets import QApplication

from rorishper.app.controller import AppController
from rorishper.config.settings import SettingsManager
from rorishper.constants import ANIMATION_STYLES
from rorishper.ui.styles.theme import load_stylesheet
from rorishper.ui.widgets.audio_visualizer import AudioVisualizerWidget
from rorishper.ui.widgets.floating_overlay import FloatingOverlay
from rorishper.ui.widgets.setup_dialog import FirstRunSetupDialog


class FakeTranscriptionService:
    """Deterministic test double preserving TranscriptionService signal surface."""

    def __init__(self) -> None:
        from PySide6.QtCore import QObject, Signal

        class _Emitter(QObject):
            status_changed = Signal(str, str)
            state_changed = Signal(str)
            overlay_status = Signal(str, str)
            download_progress = Signal(str, int, str)
            model_loaded = Signal(str, str, str)
            model_error = Signal(str)
            model_unloaded = Signal()
            transcription_ready = Signal(str, str, str, int)
            transcription_error = Signal(str, int)

        self._e = _Emitter()
        self.status_changed = self._e.status_changed
        self.state_changed = self._e.state_changed
        self.overlay_status = self._e.overlay_status
        self.download_progress = self._e.download_progress
        self.model_loaded = self._e.model_loaded
        self.model_error = self._e.model_error
        self.model_unloaded = self._e.model_unloaded
        self.transcription_ready = self._e.transcription_ready
        self.transcription_error = self._e.transcription_error

        self.desired_model = "large-v3-turbo"
        self.language = "auto"
        self.loaded_model: str | None = None
        self.device: str | None = None
        self.load_requests: list[tuple[str, bool]] = []
        self.unload_requests = 0

    def is_cuda_available(self) -> bool:
        return True

    def get_cache_root(self) -> str:
        return "C:/Users/test/.cache/huggingface/hub"

    def set_desired_model(self, model_name: str) -> None:
        self.desired_model = model_name

    def set_language(self, lang: str) -> None:
        self.language = lang

    def set_auto_punctuation(self, enabled: bool) -> None:
        self.auto_punctuation = bool(enabled)

    def request_load(self, model_name: str, force: bool = False, quiet_status: bool = False) -> bool:
        self.load_requests.append((model_name, force))
        return True

    def is_ready(self) -> bool:
        return self.loaded_model is not None

    def is_unloading(self) -> bool:
        return False

    def is_busy(self) -> bool:
        return False

    def has_model(self) -> bool:
        return self.loaded_model is not None

    def get_loaded_model_name(self) -> str | None:
        return self.loaded_model

    def get_device_used(self) -> str | None:
        return self.device

    def request_unload(self) -> None:
        self.unload_requests += 1
        self.loaded_model = None
        self.device = None
        self.model_unloaded.emit()

    def ensure_alive(self) -> None:
        pass

    def stop(self) -> None:
        pass


class PySide6UITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        qss = load_stylesheet()
        if qss:
            cls._app.setStyleSheet(qss)

    def test_visualizer_renders_all_styles_and_states_without_error(self) -> None:
        viz = AudioVisualizerWidget()
        viz.resize(380, 120)
        viz.show()
        self._app.processEvents()

        for style in ("waveform", "bars", "ribbon"):
            viz.set_style_key(style)
            for state in ("ready", "listening", "transcribing", "loading", "sleeping", "error", "done"):
                viz.set_state(state)
                viz.set_rms(0.65 if state == "listening" else 0.0)
                img = QImage(380, 120, QImage.Format.Format_ARGB32_Premultiplied)
                img.fill(Qt.GlobalColor.transparent)
                viz.render(img)
                self.assertFalse(img.isNull())

        # Verify timer pauses cleanly when hidden
        viz.hide()
        self._app.processEvents()
        self.assertFalse(viz._timer.isActive())
        viz.close()

    def test_floating_overlay_styles_positions_interrupt_and_opaque_fallback(self) -> None:
        for fallback in (False, True):
            overlay = FloatingOverlay(force_opaque_fallback=fallback)
            for ov_style in (
                "aurora_pill",
                "compact_capsule",
                "spectrum_dock",
                "halo_orb",
                "liquid_prism",
                "crystal_notch",
                "pulse_ring",
                "glass_bar",
            ):
                for pos in ("bottom_center", "top_center", "bottom_right"):
                    overlay.show_status(
                        "Listening · release to finish",
                        mode="listening",
                        style_key="ribbon",
                        overlay_style_key=ov_style,
                        overlay_position=pos,
                        preview=True,
                    )
                    self._app.processEvents()
                    self.assertTrue(overlay.isVisible())
                    self.assertEqual(overlay.overlay_style, ov_style)
                    self.assertEqual(overlay.overlay_position, pos)
                    self.assertEqual(overlay.is_translucent, not fallback)

                    img = QImage(overlay.width(), overlay.height(), QImage.Format.Format_ARGB32_Premultiplied)
                    img.fill(Qt.GlobalColor.transparent)
                    overlay.render(img)
                    self.assertFalse(img.isNull())

            # Rapid interruption: start fade out then immediately re-show
            overlay.hide_animated()
            self._app.processEvents()
            overlay.show_status("Transcribing…", mode="transcribing", style_key="bars", overlay_style_key="halo_orb")
            self._app.processEvents()
            self.assertTrue(overlay.isVisible())
            self.assertFalse(overlay._fading_out)

            overlay.hide_immediate()
            self.assertFalse(overlay.isVisible())
            overlay.close()

    def test_controller_navigation_settings_persistence_and_tray_minimize(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path = root / "settings.json"
            bak_path = root / "settings.v1.backup.json"
            mgr = SettingsManager(config_path=cfg_path, backup_path=bak_path)
            mgr.update(onboarding_completed=True)

            fake_trans = FakeTranscriptionService()
            with (
                patch("rorishper.app.controller.TranscriptionService", return_value=fake_trans),
                patch("rorishper.app.controller.AutoUpdaterService.check_and_stage_async"),
            ):
                ctrl = AppController(app=self._app, instance_guard=None, settings_manager=mgr)
                win = ctrl.window
                win.show()
                self._app.processEvents()

                # Simulate model load completion
                fake_trans.loaded_model = "large-v3-turbo"
                fake_trans.device = "cuda"
                fake_trans.model_loaded.emit("large-v3-turbo", "cuda", "")
                self._app.processEvents()
                self.assertEqual(ctrl.state_mgr.state, "ready")

                # Rapid page switching back and forth across all 8 pages
                for page in ("history", "dictionary", "voice", "ai", "widgets", "appearance", "about", "overview"):
                    win.navigate_to(page, animate=True)
                    self._app.processEvents()
                self.assertEqual(win.stack.currentWidget(), win.overview_page)

                # Simulate transcription result -> updates Overview & History
                ctrl.settings.update(paste=False, operating_mode="instant")
                fake_trans.transcription_ready.emit("Hello Rorishper", "English", "cuda", 0)
                self._app.processEvents()
                self.assertEqual(win.overview_page._transcript_edit.toPlainText(), "Hello Rorishper")
                self.assertEqual(win.history_page.entry_count(), 1)

                # Change settings across new dedicated pages and confirm persistence
                win.appearance_page.style_selector.set_selected(ANIMATION_STYLES[2], emit=True)
                win.widgets_page.overlay_style_selector._on_card_clicked("Spectrum Dock")
                idx_top = win.widgets_page._anchor_combo.findData("top_center")
                win.widgets_page._anchor_combo.setCurrentIndex(idx_top)
                win.voice_page.model_combo.setCurrentText("small")
                self._app.processEvents()

                reloaded = SettingsManager(config_path=cfg_path, backup_path=bak_path)
                self.assertEqual(reloaded.animation_style, ANIMATION_STYLES[2])
                self.assertEqual(reloaded.overlay_style, "Spectrum Dock")
                self.assertEqual(reloaded.overlay_position, "top_center")
                self.assertEqual(reloaded.model, "small")

                # Close minimizes to tray when tray is available
                if ctrl.tray.is_available():
                    ev = QCloseEvent()
                    win.closeEvent(ev)
                    self.assertFalse(ev.isAccepted())

                # Verify sizes, compact sidebar alignment & resize stability
                self.assertGreaterEqual(win.minimumWidth(), 980)
                win.set_sidebar_mode("compact")
                self._app.processEvents()
                active_btn = win.sidebar._buttons[win.sidebar._current_key]
                self.assertAlmostEqual(win.sidebar._indicator._y, float(active_btn.y()), delta=2.0)
                self.assertEqual(win.sidebar._nav_container.width(), active_btn.width())
                win.set_sidebar_mode("expanded")
                self._app.processEvents()

                win.resize(1200, 780)
                self._app.processEvents()
                win.resize(980, 660)
                self._app.processEvents()

                ctrl.shutdown()
                win.prepare_force_quit()
                win.close()

    def test_first_run_setup_dialog_defaults_and_selection(self) -> None:
        dlg_cpu = FirstRunSetupDialog(initial_hotkey=["alt", "shift"], cuda_available=False)
        self.assertEqual(dlg_cpu.selected_choices()["model"], "small")
        dlg_cpu._apply_hotkey_preset(["ctrl", "space"])
        dlg_cpu._on_mode_changed("instant")
        choices = dlg_cpu.selected_choices()
        self.assertEqual(choices["hotkey"], ["ctrl", "space"])
        self.assertEqual(choices["operating_mode"], "instant")
        dlg_cpu.close()

        dlg_gpu = FirstRunSetupDialog(initial_hotkey=["alt", "shift"], cuda_available=True)
        self.assertEqual(dlg_gpu.selected_choices()["model"], "large-v3-turbo")
        dlg_gpu.close()

    def test_sleep_state_syncs_tray_after_unload_and_smart_refinement(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path = root / "settings.json"
            bak_path = root / "settings.v1.backup.json"
            mgr = SettingsManager(config_path=cfg_path, backup_path=bak_path)
            mgr.update(onboarding_completed=True, paste=False, operating_mode="smart")

            fake_trans = FakeTranscriptionService()
            with (
                patch("rorishper.app.controller.TranscriptionService", return_value=fake_trans),
                patch("rorishper.app.controller.AutoUpdaterService.check_and_stage_async"),
            ):
                ctrl = AppController(app=self._app, instance_guard=None, settings_manager=mgr)
                win = ctrl.window

                # 1. Model loads on GPU -> ready
                fake_trans.loaded_model = "large-v3-turbo"
                fake_trans.device = "cuda"
                fake_trans.model_loaded.emit("large-v3-turbo", "cuda", "")
                self._app.processEvents()
                self.assertEqual(ctrl.state_mgr.state, "ready")
                self.assertEqual(ctrl.tray._state, "ready")
                self.assertIn("Ready", ctrl._tray_status_text())

                # 2. Simulate Smart Dictation refinement unloading Whisper for VRAM, then refinement finishing
                ctrl._pending_transcribe_meta = {"detected": "English", "device": "cuda", "remaining": 0, "mode": "smart"}
                ctrl.state_mgr.set_state("refining")
                fake_trans.request_unload()
                self._app.processEvents()
                self.assertEqual(ctrl.state_mgr.state, "sleeping")
                self.assertEqual(ctrl.tray._state, "sleeping")

                ctrl._on_refinement_ready("Refined hello", "hello", "general", True)
                self._app.processEvents()
                self.assertEqual(ctrl.state_mgr.state, "sleeping")
                self.assertEqual(ctrl.tray._state, "sleeping")
                self.assertIn("Sleeping", ctrl.tray._status_text)

                # 3. Audio too short after waking completed should not stick in loading
                fake_trans.loaded_model = "large-v3-turbo"
                fake_trans.device = "cuda"
                ctrl._handle_audio_too_short(was_waking=True)
                self._app.processEvents()
                self.assertEqual(ctrl.state_mgr.state, "ready")
                self.assertEqual(ctrl.tray._state, "ready")

                # 4. Stale model_unloaded while model is loaded must not clobber ready state
                fake_trans.model_unloaded.emit()
                self._app.processEvents()
                self.assertEqual(ctrl.state_mgr.state, "ready")

                # 5. Idle check reconciles stale ready state if model unloaded out-of-band
                fake_trans.loaded_model = None
                fake_trans.device = None
                ctrl._on_idle_check()
                self._app.processEvents()
                self.assertEqual(ctrl.state_mgr.state, "sleeping")
                self.assertEqual(ctrl.tray._state, "sleeping")

                ctrl.shutdown()
                win.prepare_force_quit()
                win.close()


if __name__ == "__main__":
    unittest.main()
