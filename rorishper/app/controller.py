"""Central application controller coordinating services, runtime state, UI, overlay, tray, and updates."""

from __future__ import annotations

from datetime import datetime
import time

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication

from rorishper import __version__
from rorishper.app.state_manager import STATE_LABELS, RuntimeStateManager
from rorishper.config.settings import SettingsManager
from rorishper.constants import DEFAULT_HOTKEY, IDLE_UNLOAD_SECONDS
from rorishper.platform.win32 import SingleInstanceGuard
from rorishper.services.audio_service import AudioCaptureService
from rorishper.services.hotkey_service import HotkeyService
from rorishper.services.paste_service import PasteService
from rorishper.services.transcription_service import TranscriptionService
from rorishper.services.tray_service import TrayService
from rorishper.services.update_service import UpdateService
from rorishper.ui.main_window import MainWindow
from rorishper.ui.pages.history_page import TranscriptEntry
from rorishper.ui.widgets.animated_controls import ConfirmDialog
from rorishper.ui.widgets.floating_overlay import FloatingOverlay
import updater


class AppController(QObject):
    """Coordinates backend workers, audio capture, hotkey polling, overlay, tray, and PySide6 UI."""

    # Internal thread-safe marshalling signals from HotkeyPoller background thread
    _sig_recording_started = Signal(bool)  # is_waking
    _sig_mic_error = Signal(str)
    _sig_recording_stopped = Signal(int, int)  # sample_count, queued_ahead
    _sig_audio_too_short = Signal(bool)  # was_waking

    def __init__(
        self,
        app: QApplication,
        instance_guard: SingleInstanceGuard | None = None,
        settings_manager: SettingsManager | None = None,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self.app = app
        self._instance_guard = instance_guard
        self.settings = settings_manager or SettingsManager()

        self.state_mgr = RuntimeStateManager(self)
        self.audio = AudioCaptureService()
        self.transcription = TranscriptionService(
            initial_model_paths=self.settings.model_paths,
            parent=self,
        )
        self.transcription.set_desired_model(self.settings.model)
        self.transcription.set_language(self.settings.language)

        self.hotkey = HotkeyService(
            initial_hotkey=self.settings.hotkey,
            is_recording_fn=lambda: self.audio.is_recording,
            on_start=self._on_poller_start_recording,
            on_stop=self._on_poller_stop_recording,
            parent=self,
        )
        self.paste_service = PasteService(
            is_recording_fn=lambda: self.audio.is_recording,
            set_suppress_fn=self._set_hotkey_suppressed,
            parent=self,
        )
        self.update_service = UpdateService(self)
        self.tray = TrayService(self)
        self.overlay = FloatingOverlay()
        self.overlay.set_overlay_style(self.settings.get_overlay_style_key())
        self.overlay.set_overlay_position(self.settings.overlay_position)
        self._preview_timers: list[QTimer] = []

        self._version_info = self.update_service.get_local_version_info()
        self._cuda_available = self.transcription.is_cuda_available()
        self._last_activity = time.monotonic()
        self._was_sleeping = False
        self._last_transcript = ""
        self._shutting_down = False
        self._pending_update_info: dict | None = None
        self._staged_update: dict | None = None
        self._banner_mode = "none"  # "none" | "available" | "restart" | "error"

        models = self.settings.available_models(self.settings.model)
        self.window = MainWindow(
            models=models,
            settings_dict=self.settings.as_dict(),
            version_info=self._version_info,
            cache_root=self.transcription.get_cache_root(),
            cuda_available=self._cuda_available,
            can_minimize_to_tray_fn=self.tray.is_available,
        )

        self._connect_signals()
        self._sync_initial_ui()

        # Timers on Qt main thread
        self._rms_timer = QTimer(self)
        self._rms_timer.setInterval(16)
        self._rms_timer.timeout.connect(self._on_rms_tick)

        self._idle_timer = QTimer(self)
        self._idle_timer.setInterval(10_000)
        self._idle_timer.timeout.connect(self._on_idle_check)
        self._idle_timer.start()

        self._wake_timer = QTimer(self)
        self._wake_timer.setInterval(150)
        self._wake_timer.timeout.connect(self._on_wake_poll)
        if self._instance_guard is not None:
            self._wake_timer.start()

        # Verify launch health for staged updates and surface any post-update/rollback notice
        updater.confirm_launch_success()
        notice = updater.consume_post_update_notice()
        if notice:
            kind = notice.get("kind", "info")
            msg = notice.get("message", "")
            if kind == "rollback" or kind == "error":
                self._banner_mode = "error"
                self.window.update_banner.show_banner(
                    "Update rolled back safely",
                    msg,
                    action_text="Dismiss",
                    allow_dismiss=True,
                )
            elif msg:
                self.state_mgr.set_status(msg, "success")

        # Initial model load & optional background update check
        self.transcription.request_load(self.settings.model, force=True)
        if self.settings.auto_update:
            QTimer.singleShot(3500, lambda: self.update_service.check_updates_async(manual=False))

    def _set_hotkey_suppressed(self, suppressed: bool) -> None:
        self.hotkey.suppress_shortcut = suppressed

    def _connect_signals(self) -> None:
        # Internal poller -> UI thread signals
        self._sig_recording_started.connect(self._handle_recording_started)
        self._sig_mic_error.connect(self._handle_mic_error)
        self._sig_recording_stopped.connect(self._handle_recording_stopped)
        self._sig_audio_too_short.connect(self._handle_audio_too_short)

        # Runtime state -> UI & Tray
        self.state_mgr.state_changed.connect(self._on_state_changed)
        self.state_mgr.status_changed.connect(self._on_status_changed)

        # Hotkey capture
        self.hotkey.capture_completed.connect(self._on_hotkey_captured)
        self.hotkey.capture_cancelled.connect(self._on_hotkey_capture_cancelled)

        # Transcription service
        self.transcription.status_changed.connect(self.state_mgr.set_status)
        self.transcription.state_changed.connect(self.state_mgr.set_state)
        self.transcription.overlay_status.connect(self._show_overlay_if_enabled)
        self.transcription.download_progress.connect(self._on_model_download_progress)
        self.transcription.model_loaded.connect(self._on_model_loaded)
        self.transcription.model_error.connect(self._on_model_error)
        self.transcription.model_unloaded.connect(self._on_model_unloaded)
        self.transcription.transcription_ready.connect(self._on_transcription_ready)
        self.transcription.transcription_error.connect(self._on_transcription_error)

        # Paste service
        self.paste_service.paste_status.connect(self._on_paste_status)

        # Tray
        self.tray.show_requested.connect(self.window.restore_and_focus)
        self.tray.preview_overlay_requested.connect(self.preview_indicator_pill)
        self.tray.reload_model_requested.connect(self.reload_model)
        self.tray.quit_requested.connect(self.quit_application)

        # Home page
        hp = self.window.home_page
        hp.shortcut_capture_requested.connect(self.begin_shortcut_capture)
        hp.reload_model_requested.connect(self.reload_model)
        hp.preview_pill_requested.connect(self.preview_indicator_pill)
        hp.copy_transcript_requested.connect(self.copy_latest_transcript)

        # History page
        self.window.history_page.copy_text_requested.connect(self.paste_service.copy_to_clipboard)

        # Settings page
        sp = self.window.settings_page
        sp.model_changed.connect(self._on_model_selected)
        sp.reload_model_requested.connect(self.reload_model)
        sp.language_changed.connect(self._on_language_selected)
        sp.shortcut_capture_requested.connect(self.begin_shortcut_capture)
        sp.shortcut_reset_requested.connect(self._reset_shortcut_default)
        sp.paste_toggled.connect(self._on_paste_toggled)
        sp.animation_style_changed.connect(self._on_animation_style_changed)
        sp.overlay_style_changed.connect(self._on_overlay_style_changed)
        sp.overlay_position_changed.connect(self._on_overlay_position_changed)
        sp.overlay_toggled.connect(self._on_overlay_toggled)
        sp.preview_pill_requested.connect(self.preview_indicator_pill)
        sp.idle_unload_toggled.connect(self._on_idle_unload_toggled)
        sp.auto_update_toggled.connect(self._on_auto_update_toggled)
        sp.check_updates_requested.connect(self._on_manual_check_updates)
        sp.apply_update_requested.connect(self._on_apply_update_requested)
        sp.restart_app_requested.connect(self._on_restart_for_update)
        sp.rollback_requested.connect(self._on_rollback_requested)

        # Update banner & update service
        self.window.update_banner_action.connect(self._on_banner_action)
        self.update_service.check_finished.connect(self._on_update_check_finished)
        self.update_service.progress_changed.connect(self._on_update_progress)
        self.update_service.stage_finished.connect(self._on_update_stage_finished)
        self.update_service.rollback_finished.connect(self._on_rollback_finished)

        # Window quit & app exit
        self.window.closing_to_quit.connect(self.shutdown)
        self.app.aboutToQuit.connect(self.shutdown)

    def _sync_initial_ui(self) -> None:
        style_key = self.settings.get_animation_style_key()
        self.window.home_page.visualizer.set_style_key(style_key)
        self.window.home_page.shortcut_btn.set_hotkey(self.settings.hotkey)
        self.window.settings_page.shortcut_btn.set_hotkey(self.settings.hotkey)
        self.window.home_page.set_runtime_state(self.state_mgr.state)
        self.window.home_page.set_status_message(self.state_mgr.status_text, self.state_mgr.status_tone)
        self._refresh_telemetry()

        ver = self._version_info.get("version", __version__)
        commit = str(self._version_info.get("commit", ""))[:7]
        ver_text = f"Installed: v{ver} ({commit})" if commit else f"Installed: v{ver}"
        self.window.settings_page.set_update_state(
            ver_text,
            rollback_available=self.update_service.has_backup(),
        )

    def _tray_status_text(self) -> str:
        dev = self.transcription.get_device_used()
        dev_name = "CPU" if dev == "cpu" else "GPU"
        return {
            "ready": f"Ready · {dev_name} active",
            "listening": "Listening… (Recording)",
            "transcribing": f"Transcribing on {dev_name}…",
            "loading": "Loading speech model…",
            "sleeping": "Sleeping · model memory released",
            "error": "Model error",
        }.get(self.state_mgr.state, "Rorishper")

    def _sidebar_detail_text(self) -> str:
        model = self.settings.model
        dev = self.transcription.get_device_used()
        if self.state_mgr.state == "sleeping":
            return f"{model} · VRAM released"
        if dev == "cuda":
            return f"{model} · NVIDIA CUDA"
        if dev == "cpu":
            return f"{model} · CPU (int8)"
        return f"{model} · Initializing"

    def _refresh_telemetry(self) -> None:
        self.window.home_page.update_telemetry(
            model_name=self.settings.model,
            device=self.transcription.get_device_used(),
            cuda_available=self._cuda_available,
            paste_enabled=self.settings.paste,
            idle_unload=self.settings.idle_unload,
        )
        self.window.about_page.update_compute_status(
            self.transcription.get_device_used(),
            self._cuda_available,
        )
        self.window.sidebar.update_status(
            self.state_mgr.state,
            STATE_LABELS.get(self.state_mgr.state, "Ready"),
            self._sidebar_detail_text(),
        )

    def _on_state_changed(self, state: str) -> None:
        self.window.home_page.set_runtime_state(state)
        self.tray.set_state(state, self._tray_status_text())
        self._refresh_telemetry()

    def _on_status_changed(self, message: str, tone: str) -> None:
        self.window.home_page.set_status_message(message, tone)
        self.tray.set_state(self.state_mgr.state, self._tray_status_text())

    # ------------------------------------------------------------------
    # Audio Capture & Poller Thread Hooks
    # ------------------------------------------------------------------
    def _on_poller_start_recording(self) -> None:
        """Called directly on the HotkeyPoller thread for immediate audio capture."""
        if self._shutting_down or self.audio.is_recording:
            return
        self._last_activity = time.monotonic()
        is_waking = not self.transcription.is_ready()
        self._was_sleeping = is_waking

        if is_waking:
            self.transcription.request_load(self.settings.model, force=False, quiet_status=True)

        ok, err = self.audio.start()
        if ok:
            self._sig_recording_started.emit(is_waking)
        elif err:
            self._sig_mic_error.emit(err)

    def _on_poller_stop_recording(self) -> None:
        """Called directly on the HotkeyPoller thread when keys release."""
        if not self.audio.is_recording:
            return
        self._last_activity = time.monotonic()
        audio = self.audio.stop()
        was_waking = self._was_sleeping or not self.transcription.is_ready()

        if len(audio) < self.audio.sample_rate // 4:
            if was_waking:
                self.transcription.request_load(self.settings.model, force=False, quiet_status=True)
            self._sig_audio_too_short.emit(was_waking)
        else:
            queued_ahead = self.transcription.enqueue_transcription(audio, self.settings.model)
            self._sig_recording_stopped.emit(len(audio), queued_ahead)

    def _handle_recording_started(self, is_waking: bool) -> None:
        self._cancel_preview_sequence()
        if not self._rms_timer.isActive():
            self._rms_timer.start()
        if is_waking:
            self.state_mgr.set_status("Listening… (Waking model in background)", "active")
            self._show_overlay_if_enabled("Waking model — listening…", "waking")
        else:
            self.state_mgr.set_status("Listening… release to finish", "active")
            self._show_overlay_if_enabled("Listening — release to finish", "listening")
        self.state_mgr.set_state("listening")

    def _handle_mic_error(self, error_msg: str) -> None:
        self.state_mgr.set_status(f"Microphone unavailable: {error_msg}", "error")
        self.state_mgr.set_state("ready" if self.transcription.has_model() else "error")
        self.overlay.hide_animated()

    def _handle_audio_too_short(self, was_waking: bool) -> None:
        if was_waking:
            self.state_mgr.set_status("Waking speech model…", "warning")
            self._show_overlay_if_enabled("Waking model…", "waking")
            self.state_mgr.set_state("loading")
        else:
            self.state_mgr.set_status("That was too short — hold and speak", "warning")
            self.state_mgr.set_state("ready" if self.transcription.has_model() else "sleeping")
            self.overlay.hide_animated()

    def _handle_recording_stopped(self, _samples: int, queued_ahead: int) -> None:
        if not self.transcription.is_ready():
            self.state_mgr.set_status("Waking model · will transcribe when ready…", "transcribing")
            self._show_overlay_if_enabled("Waking — will transcribe…", "transcribing")
        elif queued_ahead > 0:
            self.state_mgr.set_status("Recording queued; finishing current phrase…", "transcribing")
            self._show_overlay_if_enabled("Transcribing…", "transcribing")
        else:
            self._show_overlay_if_enabled("Transcribing…", "transcribing")
        self.state_mgr.set_state("transcribing")

    def _on_rms_tick(self) -> None:
        rms = self.audio.latest_rms if self.audio.is_recording else 0.0
        self.window.home_page.visualizer.set_rms(rms)
        self.overlay.set_rms(rms)
        if not self.audio.is_recording and rms <= 0.001:
            self._rms_timer.stop()

    # ------------------------------------------------------------------
    # Overlay Control
    # ------------------------------------------------------------------
    def _show_overlay_if_enabled(self, text: str, mode: str = "listening", auto_hide_ms: int = 0) -> None:
        if not self.settings.show_overlay:
            return
        self.overlay.show_status(
            text=text,
            mode=mode,
            style_key=self.settings.get_animation_style_key(),
            auto_hide_ms=auto_hide_ms,
            overlay_style_key=self.settings.get_overlay_style_key(),
            overlay_position=self.settings.overlay_position,
            preview=False,
        )

    def _cancel_preview_sequence(self) -> None:
        for t in self._preview_timers:
            t.stop()
            t.deleteLater()
        self._preview_timers.clear()

    def preview_indicator_pill(self) -> None:
        self._cancel_preview_sequence()
        self.overlay.show_status(
            text="Listening — release to finish",
            mode="listening",
            style_key=self.settings.get_animation_style_key(),
            auto_hide_ms=3800,
            overlay_style_key=self.settings.get_overlay_style_key(),
            overlay_position=self.settings.overlay_position,
            preview=True,
        )
        t_trans = QTimer(self)
        t_trans.setSingleShot(True)
        t_trans.timeout.connect(
            lambda: self.overlay.show_status(
                text="Transcribing…",
                mode="transcribing",
                style_key=self.settings.get_animation_style_key(),
                auto_hide_ms=1600,
                overlay_style_key=self.settings.get_overlay_style_key(),
                overlay_position=self.settings.overlay_position,
                preview=True,
            )
            if not self.audio.is_recording
            else None
        )
        t_trans.start(2100)

        t_done = QTimer(self)
        t_done.setSingleShot(True)
        t_done.timeout.connect(
            lambda: self.overlay.show_status(
                text="Done",
                mode="done",
                style_key=self.settings.get_animation_style_key(),
                auto_hide_ms=700,
                overlay_style_key=self.settings.get_overlay_style_key(),
                overlay_position=self.settings.overlay_position,
                preview=True,
            )
            if not self.audio.is_recording
            else None
        )
        t_done.start(3050)
        self._preview_timers.extend([t_trans, t_done])

    # ------------------------------------------------------------------
    # Transcription & Model Events
    # ------------------------------------------------------------------
    def _on_model_download_progress(self, model_name: str, pct: int, _detail: str) -> None:
        self.window.settings_page.set_model_download_progress(True, pct)
        self.window.settings_page.set_model_status(f"Downloading {model_name}… {pct}%", "warning")

    def _on_model_loaded(self, model_name: str, device: str, fallback_reason: str) -> None:
        self._was_sleeping = False
        self._last_activity = time.monotonic()
        self.window.home_page.set_reload_enabled(True)
        self.window.settings_page.set_reload_enabled(True)
        self.window.settings_page.set_model_download_progress(False, 0)

        dev_label = "CPU (int8)" if device == "cpu" else "NVIDIA GPU"
        if fallback_reason:
            self.window.settings_page.set_model_status(
                f"Active: {model_name} on CPU (CUDA unavailable)", "warning"
            )
        else:
            self.window.settings_page.set_model_status(f"Loaded: {model_name} on {dev_label}", "success")

        if self.audio.is_recording:
            self.state_mgr.set_state("listening")
            self.state_mgr.set_status("Listening… release to finish", "active")
        elif not self.transcription.is_busy():
            self.state_mgr.set_state("ready")
            if fallback_reason:
                self.state_mgr.set_status(f"Ready · {model_name} on CPU (CUDA unavailable)", "success")
            else:
                self.state_mgr.set_status(f"Ready · {model_name} on {dev_label}", "success")
            if self.overlay.isVisible():
                self._show_overlay_if_enabled(f"Ready · {dev_label}", mode="done", auto_hide_ms=1400)
        self._refresh_telemetry()

    def _on_model_error(self, error_msg: str) -> None:
        self.window.home_page.set_reload_enabled(True)
        self.window.settings_page.set_reload_enabled(True)
        self.window.settings_page.set_model_download_progress(False, 0)
        self.window.settings_page.set_model_status(f"Model error: {error_msg}", "error")
        self.state_mgr.set_status(f"Model unavailable: {error_msg}", "error")
        self.state_mgr.set_state("error")
        self.overlay.hide_animated()

    def _on_model_unloaded(self) -> None:
        self._was_sleeping = False
        self.state_mgr.set_status("Sleeping · model memory released", "muted")
        self.state_mgr.set_state("sleeping")
        self.window.settings_page.set_model_status("Model sleeping (VRAM released)", "muted")
        self._refresh_telemetry()

    def _on_transcription_ready(self, result: str, detected: str, device: str, remaining: int) -> None:
        self._last_activity = time.monotonic()
        dev_name = "CPU" if device == "cpu" else "GPU"

        if result:
            self._last_transcript = result
            self.window.home_page.set_transcript(result, detected_language=detected)
            self.window.history_page.add_entry(
                TranscriptEntry(
                    timestamp=datetime.now().strftime("%H:%M:%S"),
                    text=result,
                    language=detected,
                    device=device,
                )
            )
            if self.audio.is_recording:
                self.state_mgr.set_status("Listening… release to finish", "active")
                self.state_mgr.set_state("listening")
            elif remaining > 0:
                self.state_mgr.set_status("Transcribing next phrase…", "transcribing")
                self.state_mgr.set_state("transcribing")
            else:
                self.state_mgr.set_status(f"{detected} detected · {dev_name} · Ready", "success")
                self.state_mgr.set_state("ready")
                self._show_overlay_if_enabled("Done", mode="done", auto_hide_ms=650)

            if self.settings.paste:
                QTimer.singleShot(120, lambda r=result: self.paste_service.paste_async(r))
        else:
            if not self.audio.is_recording and remaining == 0:
                self.state_mgr.set_status("No speech detected — try again", "warning")
                self.state_mgr.set_state("ready")
                self.overlay.hide_animated()

    def _on_transcription_error(self, err_msg: str, remaining: int) -> None:
        self.window.home_page.set_reload_enabled(True)
        self.window.settings_page.set_reload_enabled(True)
        self.state_mgr.set_status(f"Transcription error: {err_msg}", "error")
        if remaining == 0 and not self.audio.is_recording:
            self.state_mgr.set_state("error")
            self.overlay.hide_animated()

    def _on_paste_status(self, message: str, tone: str) -> None:
        if not self.audio.is_recording:
            self.state_mgr.set_status(message, tone)

    # ------------------------------------------------------------------
    # User Actions & Settings Changes
    # ------------------------------------------------------------------
    def copy_latest_transcript(self) -> None:
        if self._last_transcript and self.paste_service.copy_to_clipboard(self._last_transcript):
            self.window.home_page.show_copied_feedback()

    def begin_shortcut_capture(self) -> None:
        self.state_mgr.set_status("Press the shortcut keys together, then release · Esc cancels", "active")
        self.window.home_page.shortcut_btn.set_capturing(True)
        self.window.settings_page.shortcut_btn.set_capturing(True)
        self.hotkey.begin_capture()

    def _on_hotkey_captured(self, keys: set[str]) -> None:
        self.settings.update(hotkey=sorted(keys))
        self.hotkey.set_hotkey(self.settings.hotkey)
        self.window.home_page.shortcut_btn.set_capturing(False)
        self.window.settings_page.shortcut_btn.set_capturing(False)
        self.window.home_page.shortcut_btn.set_hotkey(self.settings.hotkey)
        self.window.settings_page.shortcut_btn.set_hotkey(self.settings.hotkey)
        self.state_mgr.set_status("Shortcut updated", "success")

    def _on_hotkey_capture_cancelled(self) -> None:
        self.window.home_page.shortcut_btn.set_capturing(False)
        self.window.settings_page.shortcut_btn.set_capturing(False)
        self.state_mgr.set_status("Shortcut change cancelled", "muted")

    def _reset_shortcut_default(self) -> None:
        self.settings.update(hotkey=list(DEFAULT_HOTKEY))
        self.hotkey.set_hotkey(self.settings.hotkey)
        self.window.home_page.shortcut_btn.set_hotkey(self.settings.hotkey)
        self.window.settings_page.shortcut_btn.set_hotkey(self.settings.hotkey)
        self.state_mgr.set_status("Shortcut reset to Alt + Shift", "success")

    def _on_model_selected(self, model_name: str) -> None:
        self.settings.update(model=model_name)
        self.transcription.set_desired_model(model_name)
        if self.transcription.has_model() and self.transcription.get_loaded_model_name() != model_name:
            self.window.settings_page.set_model_status(
                f"Selected {model_name} · click Reload to switch", "accent"
            )
            self.state_mgr.set_status(f"Selected {model_name} · click Reload Model to switch", "active")
        self._refresh_telemetry()

    def reload_model(self) -> None:
        self.window.home_page.set_reload_enabled(False)
        self.window.settings_page.set_reload_enabled(False)
        self.transcription.request_load(self.settings.model, force=True)

    def _on_language_selected(self, language_code: str) -> None:
        self.settings.update(language=language_code)
        self.transcription.set_language(language_code)
        self.state_mgr.set_status(f"Language mode saved ({language_code})", "success")

    def _on_paste_toggled(self, checked: bool) -> None:
        self.settings.update(paste=checked)
        self._refresh_telemetry()

    def _on_animation_style_changed(self, style_name: str) -> None:
        self.settings.update(animation_style=style_name)
        style_key = self.settings.get_animation_style_key()
        self.window.home_page.visualizer.set_style_key(style_key)
        self.overlay.set_style_key(style_key)

    def _on_overlay_style_changed(self, overlay_style_name: str) -> None:
        self.settings.update(overlay_style=overlay_style_name)
        self.overlay.set_overlay_style(self.settings.get_overlay_style_key())

    def _on_overlay_position_changed(self, position_code: str) -> None:
        self.settings.update(overlay_position=position_code)
        self.overlay.set_overlay_position(self.settings.overlay_position)

    def _on_overlay_toggled(self, checked: bool) -> None:
        self.settings.update(show_overlay=checked)
        if not checked:
            self._cancel_preview_sequence()
            self.overlay.hide_animated()

    def _on_idle_unload_toggled(self, checked: bool) -> None:
        self.settings.update(idle_unload=checked)
        self._refresh_telemetry()

    def _on_auto_update_toggled(self, checked: bool) -> None:
        self.settings.update(auto_update=checked)

    # ------------------------------------------------------------------
    # Updates & Rollback
    # ------------------------------------------------------------------
    def _on_manual_check_updates(self) -> None:
        self.window.settings_page.set_update_checking(True)
        self.update_service.check_updates_async(manual=True)

    def _on_update_check_finished(self, has_update: bool, info: object, msg: str, is_manual: bool) -> None:
        self.window.settings_page.set_update_checking(False)
        if has_update and isinstance(info, dict):
            self._pending_update_info = info
            ver = info.get("remote_version") or ""
            commit = info.get("remote_commit") or ""
            ver_tag = f"v{ver} ({commit})" if ver and commit else (f"v{ver}" if ver else commit)
            desc = info.get("remote_description") or ""
            self.window.settings_page.set_update_state(
                f"Update available: {ver_tag}" if ver_tag else "Update available",
                detail_text=desc,
                action_mode="install",
                tone="accent",
                rollback_available=self.update_service.has_backup(),
            )
            self._banner_mode = "available"
            self.window.update_banner.show_banner(
                f"New version available ({ver_tag})" if ver_tag else "New version available",
                desc,
                action_text="Update Now",
                allow_dismiss=True,
            )
        else:
            ver = self._version_info.get("version", __version__)
            commit = str(self._version_info.get("commit", ""))[:7]
            if is_manual:
                self.window.settings_page.set_update_state(
                    msg,
                    detail_text=f"Installed: v{ver}" + (f" ({commit})" if commit else ""),
                    action_mode="none",
                    tone="success" if "up to date" in msg.lower() else "muted",
                    rollback_available=self.update_service.has_backup(),
                )

    def _on_apply_update_requested(self) -> None:
        if not self._pending_update_info or self.update_service.is_busy():
            return
        self._banner_mode = "installing"
        self.window.update_banner.show_banner(
            "Downloading & verifying update…",
            "Preparing staged installation; your settings and models stay safe.",
            action_text=None,
            show_progress=True,
            progress_pct=0,
            allow_dismiss=False,
        )
        self.window.settings_page.set_update_state(
            "Downloading update…",
            progress_visible=True,
            progress_pct=0,
            tone="warning",
            rollback_available=self.update_service.has_backup(),
        )
        self.update_service.stage_update_async(self._pending_update_info)

    def _on_update_progress(self, _stage: str, pct: int, message: str) -> None:
        self.window.update_banner.show_banner(
            "Installing update…",
            message,
            action_text=None,
            show_progress=True,
            progress_pct=pct,
            allow_dismiss=False,
        )
        self.window.settings_page.set_update_state(
            message,
            progress_visible=True,
            progress_pct=pct,
            tone="warning",
            rollback_available=self.update_service.has_backup(),
        )

    def _on_update_stage_finished(self, success: bool, staged_data: object, msg: str) -> None:
        if success and isinstance(staged_data, dict):
            self._staged_update = staged_data
            self._banner_mode = "restart"
            self.window.update_banner.show_banner(
                "Update verified and ready to install",
                "Restart Rorishper to swap files cleanly and verify launch.",
                action_text="Restart Now",
                show_progress=False,
                allow_dismiss=True,
            )
            self.window.settings_page.set_update_state(
                "Update staged · restart required to apply",
                detail_text="Previous version will be backed up automatically before applying.",
                action_mode="restart",
                progress_visible=False,
                tone="success",
                rollback_available=self.update_service.has_backup(),
            )
        else:
            self._banner_mode = "error"
            self.window.update_banner.show_banner(
                "Update could not be prepared",
                msg,
                action_text="Retry",
                show_progress=False,
                allow_dismiss=True,
            )
            self.window.settings_page.set_update_state(
                f"Update failed: {msg}",
                action_mode="install" if self._pending_update_info else "none",
                progress_visible=False,
                tone="error",
                rollback_available=self.update_service.has_backup(),
            )

    def _on_banner_action(self) -> None:
        if self._banner_mode in ("available", "error") and self._pending_update_info:
            self._on_apply_update_requested()
        elif self._banner_mode == "restart":
            self._on_restart_for_update()
        else:
            self.window.update_banner.hide_banner()

    def _on_restart_for_update(self) -> None:
        if not self._staged_update:
            return
        ok, err = self.update_service.apply_staged_and_restart(
            self._staged_update,
            on_before_quit=self._prepare_for_restart_exit,
        )
        if not ok:
            self._banner_mode = "error"
            self.window.update_banner.show_banner(
                "Could not launch update installer",
                err,
                action_text="Dismiss",
                allow_dismiss=True,
            )

    def _on_rollback_requested(self) -> None:
        dlg = ConfirmDialog(
            "Restore Previous Version?",
            "Rorishper will restore the backed-up application files while keeping your settings.json and downloaded Whisper models intact, then restart.",
            confirm_text="Restore & Restart",
            cancel_text="Cancel",
            danger=True,
            parent=self.window,
        )
        if dlg.exec() == ConfirmDialog.DialogCode.Accepted:
            self.window.settings_page.set_update_state(
                "Restoring previous version…",
                progress_visible=True,
                progress_pct=-1,
                tone="warning",
            )
            self.update_service.rollback_async()

    def _on_rollback_finished(self, ok: bool, msg: str) -> None:
        if ok:
            updater.restart_application(on_before_quit=self._prepare_for_restart_exit)
        else:
            self.window.settings_page.set_update_state(
                f"Rollback error: {msg}",
                tone="error",
                rollback_available=self.update_service.has_backup(),
            )

    def _prepare_for_restart_exit(self) -> None:
        self.window.prepare_force_quit()
        self.shutdown()

    # ------------------------------------------------------------------
    # Idle / Wake / Shutdown
    # ------------------------------------------------------------------
    def _on_idle_check(self) -> None:
        if self._shutting_down:
            return
        if (
            self.settings.idle_unload
            and self.transcription.has_model()
            and not self.audio.is_recording
            and not self.transcription.is_busy()
            and (time.monotonic() - self._last_activity) >= IDLE_UNLOAD_SECONDS
        ):
            self.transcription.request_unload()

        self.hotkey.ensure_alive()
        self.transcription.ensure_alive()

    def _on_wake_poll(self) -> None:
        if self._instance_guard is not None and self._instance_guard.poll_wake_requested():
            self.window.restore_and_focus()

    def quit_application(self) -> None:
        self.window.prepare_force_quit()
        self.shutdown()
        self.window.close()
        self.app.quit()

    def shutdown(self) -> None:
        if self._shutting_down:
            return
        self._shutting_down = True
        self._cancel_preview_sequence()
        self._rms_timer.stop()
        self._idle_timer.stop()
        self._wake_timer.stop()
        self.settings.save()
        self.hotkey.stop()
        if self.audio.is_recording:
            self.audio.stop()
        self.transcription.stop()
        self.overlay.hide_immediate()
        self.overlay.close()
        self.tray.stop()
        if self._instance_guard is not None:
            self._instance_guard.release()
