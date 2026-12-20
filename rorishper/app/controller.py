"""Central application controller coordinating services, runtime state, UI, widgets, and tray."""

from __future__ import annotations

import logging
import time
from datetime import datetime

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from rorishper.app.state_manager import STATE_LABELS, RuntimeStateManager
from rorishper.config.dictionary import DictionaryManager
from rorishper.config.settings import SettingsManager, nice_key
from rorishper.constants import (
    DEFAULT_HOTKEY,
    IDLE_UNLOAD_SECONDS,
    LLM_MODELS,
    WHISPER_MODELS,
)
from rorishper.platform.win32 import SingleInstanceGuard, get_foreground_app_info
from rorishper.services.audio_service import AudioCaptureService
from rorishper.services.auto_updater import AutoUpdaterService, launch_apply_and_restart
from rorishper.services.history_store import HistoryStore
from rorishper.services.hotkey_service import HotkeyService
from rorishper.services.llm_backends import (
    CloudOpenAICompatBackend,
    LlamaCppServerBackend,
    OllamaBackend,
)
from rorishper.services.paste_service import PasteService
from rorishper.services.refinement_service import RefinementService, detect_app_profile
from rorishper.services.resource_manager import ComputePolicy, ResourceManager
from rorishper.services.runtime_downloader import RuntimeDownloader
from rorishper.services.transcription_service import TranscriptionService
from rorishper.services.tray_service import TrayService
from rorishper.services.widget_manager import FloatingWidgetManager
from rorishper.ui.main_window import MainWindow
from rorishper.ui.styles.theme import ThemeManager, load_stylesheet
from rorishper.ui.widgets.animated_controls import ConfirmDialog
from rorishper.ui.widgets.command_palette import CommandItem, CommandPaletteDialog
from rorishper.ui.widgets.setup_dialog import FirstRunSetupDialog
from rorishper.version import load_version_info


class AppController(QObject):
    """Coordinates backend workers, audio capture, hotkey polling, floating widgets, tray, and UI."""

    _sig_recording_started = Signal(bool)  # is_waking
    _sig_mic_error = Signal(str)
    _sig_recording_stopped = Signal(int, int)  # sample_count, queued_ahead
    _sig_audio_too_short = Signal(bool)  # was_waking
    _sig_palette_requested = Signal()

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

        self.theme_manager = ThemeManager(self)
        self._apply_theme_from_settings(emit_refresh=False)

        self.state_mgr = RuntimeStateManager(self)
        self.audio = AudioCaptureService()
        self.audio.set_input_device(self.settings.input_device_index)
        self.transcription = TranscriptionService(
            initial_model_paths=self.settings.model_paths,
            parent=self,
        )
        self.transcription.set_desired_model(self.settings.model)
        self.transcription.set_language(self.settings.language)
        self.transcription.set_auto_punctuation(self.settings.auto_punctuation)

        self.dictionary = DictionaryManager()
        self.history_store = HistoryStore(retention=self.settings.history_retention)
        self.runtime_downloader = RuntimeDownloader(parent=self)
        self.llm_backends = {
            "llama_cpp": LlamaCppServerBackend(self.settings, self.runtime_downloader),
            "ollama": OllamaBackend(self.settings),
            "cloud": CloudOpenAICompatBackend(self.settings),
        }
        self.resource_manager = ResourceManager(
            settings=self.settings,
            transcription=self.transcription,
            parent=self,
        )
        self.refinement = RefinementService(
            settings=self.settings,
            dictionary=self.dictionary,
            resource_manager=self.resource_manager,
            backends=self.llm_backends,
            parent=self,
        )
        self._active_policy: ComputePolicy | None = None
        self._active_app_info: dict[str, str] = {}
        self._pending_transcribe_meta: dict[str, object] = {}
        self._rerefine_entry_id: str | None = None
        self._capture_target: str = "dictation"

        self.hotkey = HotkeyService(
            initial_hotkey=self.settings.hotkey,
            is_recording_fn=lambda: self.audio.is_recording,
            on_start=self._on_poller_start_recording,
            on_stop=self._on_poller_stop_recording,
            trigger_mode=self.settings.trigger_mode,
            hold_delay_ms=self.settings.hold_delay_ms,
            parent=self,
        )
        self.hotkey.set_palette_hotkey(
            self.settings.command_palette_hotkey,
            self.settings.command_palette_global_enabled,
        )

        self.paste_service = PasteService(
            is_recording_fn=lambda: self.audio.is_recording,
            set_suppress_fn=self._set_hotkey_suppressed,
            parent=self,
        )
        self.tray = TrayService(self)
        self.auto_updater = AutoUpdaterService(self)

        self.widget_manager = FloatingWidgetManager(
            settings=self.settings,
            gpu_status_fn=self.resource_manager.get_gpu_status,
            runtime_info_fn=self._runtime_info_snapshot,
            parent=self,
        )
        self.overlay = self.widget_manager.indicator
        self._preview_timers: list[QTimer] = []

        self._version_info = load_version_info()
        self._cuda_available = False
        self._last_activity = time.monotonic()
        self._recording_started_at = 0.0
        self._last_recording_duration = 0.0
        self._was_sleeping = False
        self._last_transcript = ""
        self._shutting_down = False
        self._staged_update: dict | None = None

        models = self.settings.available_models(self.settings.model)
        self.window = MainWindow(
            models=models,
            settings_dict=self.settings.as_dict(),
            version_info=self._version_info,
            cache_root=self.transcription.get_cache_root(),
            cuda_available=self._cuda_available,
            dictionary=self.dictionary,
            gpu_status_fn=self.resource_manager.get_gpu_status,
            runtime_info_fn=self._runtime_info_snapshot,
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

        # Follow Windows system theme changes when theme_mode == "system"
        try:
            hints = QGuiApplication.styleHints()
            if hasattr(hints, "colorSchemeChanged"):
                hints.colorSchemeChanged.connect(self._on_system_color_scheme_changed)
        except (AttributeError, RuntimeError) as exc:
            logging.getLogger(__name__).debug("Color scheme hook skipped: %s", exc)

        QTimer.singleShot(0, self._start_background_warmup)
        if not self.settings.offline_only:
            QTimer.singleShot(1500, self.auto_updater.check_and_stage_async)

    def _runtime_info_snapshot(self) -> dict[str, object]:
        return {
            "state": self.state_mgr.state,
            "device": self.transcription.get_device_used(),
            "model": self.settings.model,
        }

    def _start_background_warmup(self) -> None:
        if self._shutting_down:
            return
        self.audio.prewarm()
        self._cuda_available = self.transcription.is_cuda_available()
        self._refresh_audio_devices()
        self._refresh_telemetry()

        if not self.settings.onboarding_completed:
            self._run_first_run_setup()

        self.transcription.request_load(self.settings.model, force=True)
        QTimer.singleShot(400, self._ensure_smart_assets_if_needed)

    def _run_first_run_setup(self, force_show: bool = False) -> None:
        dlg = FirstRunSetupDialog(
            initial_hotkey=self.settings.hotkey,
            cuda_available=self._cuda_available,
            hotkey_service=self.hotkey,
            parent=self.window,
        )
        if dlg.exec() == FirstRunSetupDialog.DialogCode.Accepted:
            choices = dlg.selected_choices()
            self.settings.update(
                hotkey=choices["hotkey"],
                trigger_mode=choices["trigger_mode"],
                input_device_index=choices["input_device_index"],
                model=choices["model"],
                operating_mode=choices["operating_mode"],
                show_overlay=choices["show_overlay"],
                overlay_style=choices["overlay_style"],
                theme_mode=choices["theme_mode"],
                onboarding_completed=True,
            )
            self.hotkey.set_hotkey(self.settings.hotkey)
            self.hotkey.set_trigger_mode(self.settings.trigger_mode)
            self.audio.set_input_device(self.settings.input_device_index)
            self.transcription.set_desired_model(self.settings.model)
            self._apply_theme_from_settings(emit_refresh=True)

            self.window.overview_page.shortcut_btn.set_hotkey(self.settings.hotkey)
            self.window.voice_page.shortcut_btn.set_hotkey(self.settings.hotkey)
            self.window.voice_page.trigger_selector.set_selected(
                self.settings.trigger_mode, emit=False
            )
            self.window.voice_page.model_combo.blockSignals(True)
            self.window.voice_page.model_combo.setCurrentText(self.settings.model)
            self.window.voice_page.model_combo.blockSignals(False)
            self.window.overview_page.set_operating_mode(self.settings.operating_mode)
            self.window.ai_page.set_operating_mode(self.settings.operating_mode)
            self.window.widgets_page.sync_widgets_config(self.settings.floating_widgets)
            self.widget_manager.sync_all_from_settings()
            self._refresh_audio_devices()
            self._refresh_telemetry()
            if force_show:
                self.transcription.request_load(self.settings.model, force=True)
                self.window.show_toast(
                    "Setup complete", "Preferences applied.", "success"
                )
        else:
            self.settings.update(onboarding_completed=True)

    def _set_hotkey_suppressed(self, suppressed: bool) -> None:
        self.hotkey.suppress_shortcut = suppressed

    def _connect_signals(self) -> None:
        self._sig_recording_started.connect(self._handle_recording_started)
        self._sig_mic_error.connect(self._handle_mic_error)
        self._sig_recording_stopped.connect(self._handle_recording_stopped)
        self._sig_audio_too_short.connect(self._handle_audio_too_short)
        self._sig_palette_requested.connect(self.open_command_palette)

        self.state_mgr.state_changed.connect(self._on_state_changed)
        self.state_mgr.status_changed.connect(self._on_status_changed)

        self.hotkey.capture_completed.connect(self._on_hotkey_captured)
        self.hotkey.capture_cancelled.connect(self._on_hotkey_capture_cancelled)
        self.hotkey.palette_triggered.connect(self._sig_palette_requested.emit)

        self.transcription.status_changed.connect(self.state_mgr.set_status)
        self.transcription.state_changed.connect(self.state_mgr.set_state)
        self.transcription.overlay_status.connect(self._show_overlay_if_enabled)
        self.transcription.download_progress.connect(self._on_model_download_progress)
        self.transcription.model_loaded.connect(self._on_model_loaded)
        self.transcription.model_error.connect(self._on_model_error)
        self.transcription.model_unloaded.connect(self._on_model_unloaded)
        self.transcription.transcription_ready.connect(self._on_transcription_ready)
        self.transcription.transcription_error.connect(self._on_transcription_error)

        self.paste_service.paste_status.connect(self._on_paste_status)

        # Tray
        self.tray.show_requested.connect(self.window.restore_and_focus)
        self.tray.command_palette_requested.connect(self.open_command_palette)
        self.tray.preview_overlay_requested.connect(self.preview_indicator_pill)
        self.tray.reload_model_requested.connect(self.reload_model)
        self.tray.quit_requested.connect(self.quit_application)

        # Floating Widget Manager
        self.widget_manager.open_widget_settings_requested.connect(
            self._open_widget_settings
        )
        self.widget_manager.widget_config_changed.connect(
            lambda _wid: self.window.widgets_page.sync_widgets_config(
                self.settings.floating_widgets
            )
        )

        # Main Window & Sidebar
        self.window.command_palette_requested.connect(self.open_command_palette)
        self.window.sidebar.collapse_toggled.connect(self._on_sidebar_mode_changed)
        self.window.update_restart_requested.connect(self._on_restart_for_update)
        self.window.closing_to_quit.connect(self.shutdown)
        self.app.aboutToQuit.connect(self.shutdown)

        # Overview Page
        op = self.window.overview_page
        op.shortcut_capture_requested.connect(
            lambda: self.begin_shortcut_capture("dictation")
        )
        op.reload_model_requested.connect(self.reload_model)
        op.preview_pill_requested.connect(self.preview_indicator_pill)
        op.copy_transcript_requested.connect(self.copy_latest_transcript)
        op.copy_recent_requested.connect(self._copy_specific_text)
        op.rerefine_latest_requested.connect(self._rerefine_latest)
        op.toggle_dictation_requested.connect(self.toggle_dictation)
        op.operating_mode_changed.connect(self._on_operating_mode_changed)
        op.theme_toggle_requested.connect(self._toggle_theme_mode)
        op.command_palette_requested.connect(self.open_command_palette)
        op.paste_quick_toggled.connect(self._on_paste_toggled)
        op.overlay_quick_toggled.connect(self._on_overlay_toggled)
        op.refinement_quick_toggled.connect(self._on_refinement_enabled_toggled)
        op.open_history_requested.connect(lambda: self.window.navigate_to("history"))

        # History Page
        hp = self.window.history_page
        hp.copy_text_requested.connect(self._copy_specific_text)
        hp.delete_entry_requested.connect(self._on_delete_history_entry)
        hp.clear_history_requested.connect(self._on_clear_history)
        hp.rerefine_entry_requested.connect(self._rerefine_history_entry)
        hp.retention_changed.connect(self._on_history_retention_changed)
        hp.export_requested.connect(self._on_export_history)

        # Dictionary Page
        dp = self.window.dictionary_page
        dp.toast_requested.connect(self.window.show_toast)

        # Voice Page
        vp = self.window.voice_page
        vp.trigger_mode_changed.connect(self._on_trigger_mode_changed)
        vp.hold_delay_changed.connect(self._on_hold_delay_changed)
        vp.shortcut_capture_requested.connect(
            lambda: self.begin_shortcut_capture("dictation")
        )
        vp.shortcut_reset_requested.connect(self._reset_shortcut_default)
        vp.input_device_changed.connect(self._on_input_device_changed)
        vp.refresh_devices_requested.connect(self._refresh_audio_devices)
        vp.model_changed.connect(self._on_model_selected)
        vp.reload_model_requested.connect(self.reload_model)
        vp.language_changed.connect(self._on_language_selected)
        vp.auto_punctuation_toggled.connect(self._on_auto_punctuation_toggled)
        vp.live_preview_toggled.connect(
            lambda v: self.settings.update(live_preview_refine=v)
        )
        vp.paste_toggled.connect(self._on_paste_toggled)

        # AI Refinement Page
        ap = self.window.ai_page
        ap.refinement_enabled_toggled.connect(self._on_refinement_enabled_toggled)
        ap.operating_mode_changed.connect(self._on_operating_mode_changed)
        ap.llm_backend_changed.connect(self._on_llm_backend_changed)
        ap.llm_model_changed.connect(self._on_llm_model_changed)
        ap.llm_download_requested.connect(self._on_llm_download_requested)
        ap.llm_cancel_download_requested.connect(self.runtime_downloader.cancel)
        ap.llm_remove_requested.connect(self._on_llm_remove_requested)
        ap.llm_unload_policy_changed.connect(
            lambda v: self.settings.update(llm_unload_policy=v)
        )
        ap.custom_instructions_changed.connect(self._on_custom_instructions_changed)
        ap.system_prompt_override_changed.connect(
            self._on_system_prompt_override_changed
        )
        ap.remove_fillers_toggled.connect(
            lambda v: self.settings.update(refinement_remove_fillers=v)
        )
        ap.fix_backtracking_toggled.connect(
            lambda v: self.settings.update(refinement_fix_backtracking=v)
        )
        ap.auto_format_lists_toggled.connect(
            lambda v: self.settings.update(refinement_auto_format_lists=v)
        )
        ap.context_awareness_toggled.connect(
            lambda v: self.settings.update(context_awareness_enabled=v)
        )
        ap.offline_only_toggled.connect(self._on_offline_only_toggled)
        ap.temperature_changed.connect(
            lambda v: self.settings.update(refinement_temperature=v)
        )
        ap.max_tokens_changed.connect(
            lambda v: self.settings.update(refinement_max_tokens=v)
        )

        # Floating Widgets Page
        wp = self.window.widgets_page
        wp.widget_setting_changed.connect(self._on_widget_setting_changed)
        wp.reposition_unlocked_toggled.connect(
            self.widget_manager.set_reposition_unlocked
        )
        wp.preview_indicator_requested.connect(self.preview_indicator_pill)
        wp.reset_positions_requested.connect(self._on_reset_widget_positions)

        # Appearance Page
        app_p = self.window.appearance_page
        app_p.theme_mode_changed.connect(self._on_theme_mode_changed)
        app_p.accent_color_changed.connect(self._on_accent_color_changed)
        app_p.glass_style_changed.connect(self._on_glass_style_changed)
        app_p.glass_intensity_changed.connect(self._on_glass_intensity_changed)
        app_p.ambient_aurora_toggled.connect(self._on_ambient_aurora_toggled)
        app_p.specular_highlights_toggled.connect(
            self._on_specular_highlights_toggled
        )
        app_p.ui_density_changed.connect(self._on_ui_density_changed)
        app_p.corner_radius_changed.connect(self._on_corner_radius_changed)
        app_p.font_size_changed.connect(self._on_font_size_changed)
        app_p.font_family_changed.connect(self._on_font_family_changed)
        app_p.sidebar_mode_changed.connect(self._on_sidebar_mode_changed)
        app_p.reduced_motion_toggled.connect(self._on_reduced_motion_toggled)
        app_p.animation_style_changed.connect(self._on_animation_style_changed)
        app_p.command_palette_global_toggled.connect(self._on_palette_global_toggled)
        app_p.command_palette_capture_requested.connect(
            lambda: self.begin_shortcut_capture("palette")
        )

        # About Page
        self.window.about_page.rerun_setup_requested.connect(
            lambda: self._run_first_run_setup(force_show=True)
        )

        # Refinement & Downloader
        self.refinement.refinement_ready.connect(self._on_refinement_ready)
        self.refinement.refinement_status.connect(self.state_mgr.set_status)
        self.runtime_downloader.progress.connect(self._on_llm_download_progress)
        self.runtime_downloader.finished.connect(self._on_llm_download_finished)

    def _sync_initial_ui(self) -> None:
        style_key = self.settings.get_animation_style_key()
        self.window.overview_page.visualizer.set_style_key(style_key)
        self.window.overview_page.shortcut_btn.set_hotkey(self.settings.hotkey)
        self.window.voice_page.shortcut_btn.set_hotkey(self.settings.hotkey)
        self.window.overview_page.set_runtime_state(self.state_mgr.state)
        self.window.overview_page.set_status_message(
            self.state_mgr.status_text, self.state_mgr.status_tone
        )
        self.window.overview_page.set_operating_mode(self.settings.operating_mode)
        self.window.overview_page.sync_quick_toggles(
            paste=self.settings.paste,
            overlay=self.settings.show_overlay,
            refinement=self.settings.refinement_enabled,
            trigger_mode=self.settings.trigger_mode,
        )
        self.window.history_page.set_entries(self.history_store.list_entries())
        self.window.overview_page.refresh_theme(self.settings.theme_mode)
        self._refresh_llm_status()
        self._refresh_telemetry()

    def _idle_state_for_transcription(self) -> str:
        if self.transcription.is_ready():
            return "ready"
        if self.transcription.is_busy():
            return "loading"
        return "sleeping"

    def _tray_status_text(self) -> str:
        state = self.state_mgr.state
        dev = self.transcription.get_device_used()
        dev_name = "CPU" if dev == "cpu" else ("GPU" if dev == "cuda" else "Model")
        if state == "ready" and not self.transcription.is_ready():
            state = self._idle_state_for_transcription()
        return {
            "initializing": "Initializing speech engine…",
            "downloading": "Downloading speech model…",
            "loading": "Loading speech model…",
            "ready": f"Ready · {dev_name} active",
            "listening": "Listening… (Recording)",
            "transcribing": f"Transcribing on {dev_name}…",
            "refining": "Refining speech with AI…",
            "pasting": "Pasting transcript…",
            "resource_constrained": "GPU busy · using CPU fallback",
            "cpu_fallback": "Ready · CPU fallback active",
            "unloading": "Releasing model memory…",
            "sleeping": "Sleeping · model memory released",
            "error": "Model error",
        }.get(state, "Rorishper")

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

    def _llm_summary_pair(self) -> tuple[str, str]:
        if (
            not self.settings.refinement_enabled
            or self.settings.llm_backend == "disabled"
        ):
            return "Disabled", "Instant mode only"
        backend = self.settings.llm_backend
        if backend == "llama_cpp":
            meta = LLM_MODELS.get(self.settings.llm_model, {})
            label = (
                str(meta.get("label", self.settings.llm_model)).split("(")[0].strip()
            )
            if self.runtime_downloader.is_ready_for(self.settings.llm_model):
                return label, "llama.cpp ready"
            if self.runtime_downloader.is_busy():
                return label, "Downloading GGUF…"
            return label, "Not downloaded"
        if backend == "ollama":
            return str(self.settings.get("ollama_model", "qwen3:4b")), "Ollama backend"
        return str(
            self.settings.get("cloud_model", "gpt-4o-mini")
        ), "Blocked offline" if self.settings.offline_only else "Cloud API"

    def _refresh_telemetry(self) -> None:
        self.window.overview_page.update_telemetry(
            model_name=self.settings.model,
            device=self.transcription.get_device_used(),
            cuda_available=self._cuda_available,
            paste_enabled=self.settings.paste,
            idle_unload=self.settings.idle_unload,
        )
        llm_lbl, llm_hint = self._llm_summary_pair()
        self.window.overview_page.update_pipeline_and_stats(
            whisper_model=self.settings.model,
            device=self.transcription.get_device_used(),
            state=self.state_mgr.state,
            llm_label=llm_lbl,
            llm_hint=llm_hint,
            stats=self.history_store.today_stats(),
            recent=self.history_store.list_entries(),
            mic_label=self.window.voice_page.current_mic_label(),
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
        self.window.overview_page.set_runtime_state(state)
        self.tray.set_state(state, self._tray_status_text())
        self._refresh_telemetry()

    def _on_status_changed(self, message: str, tone: str) -> None:
        self.window.overview_page.set_status_message(message, tone)
        self.tray.set_state(self.state_mgr.state, self._tray_status_text())

    def toggle_dictation(self) -> None:
        if self.audio.is_recording:
            self._on_poller_stop_recording()
        else:
            self._on_poller_start_recording()

    def _on_poller_start_recording(self) -> None:
        if self._shutting_down or self.audio.is_recording:
            return
        self._last_activity = time.monotonic()
        self._recording_started_at = self._last_activity
        self.resource_manager.clear_cancel()

        mode = self.settings.operating_mode
        wants_llm = mode == "smart" and self.settings.refinement_enabled
        self._active_app_info = (
            get_foreground_app_info() if self.settings.context_awareness_enabled else {}
        )
        policy = self.resource_manager.prepare_for_whisper(wants_llm=wants_llm)
        self._active_policy = policy

        is_waking = not self.transcription.is_ready()
        self._was_sleeping = is_waking

        if is_waking:
            self.transcription.request_load(
                self.settings.model, force=False, quiet_status=True
            )

        self.audio.set_chunk_callback(None)
        ok, err = self.audio.start()
        if ok:
            if wants_llm:
                self.resource_manager.prewarm_llm_if_safe(policy, self.llm_backends)
            self._sig_recording_started.emit(is_waking)
        elif err:
            self._sig_mic_error.emit(err)

    def _on_poller_stop_recording(self) -> None:
        if not self.audio.is_recording:
            return
        now = time.monotonic()
        self._last_activity = now
        self._last_recording_duration = (
            max(0.0, now - self._recording_started_at)
            if self._recording_started_at
            else 0.0
        )
        audio = self.audio.stop()
        was_waking = self._was_sleeping or not self.transcription.is_ready()

        if len(audio) < self.audio.sample_rate // 4:
            if was_waking:
                self.transcription.request_load(
                    self.settings.model, force=False, quiet_status=True
                )
            self._sig_audio_too_short.emit(was_waking)
        else:
            initial_prompt, hotwords = self.dictionary.build_whisper_hints()
            queued_ahead = self.transcription.enqueue_transcription(
                audio,
                self.settings.model,
                initial_prompt=initial_prompt,
                hotwords=hotwords,
            )
            self._sig_recording_stopped.emit(len(audio), queued_ahead)

    def _handle_recording_started(self, is_waking: bool) -> None:
        self._cancel_preview_sequence()
        if not self._rms_timer.isActive():
            self._rms_timer.start()
        if is_waking:
            self.state_mgr.set_status(
                "Listening… (Waking model in background)", "active"
            )
            self._show_overlay_if_enabled("Waking model · listening…", "waking")
        else:
            self.state_mgr.set_status("Listening… release to finish", "active")
            self._show_overlay_if_enabled("Listening · release to finish", "listening")
        self.state_mgr.set_state("listening")

    def _handle_mic_error(self, error_msg: str) -> None:
        idle_state = self._idle_state_for_transcription()
        self.state_mgr.set_state(
            "ready"
            if idle_state == "ready"
            else ("loading" if idle_state == "loading" else "error")
        )
        self.state_mgr.set_status(f"Microphone unavailable: {error_msg}", "error")
        self.window.show_toast("Microphone unavailable", error_msg, "error")
        self._hide_or_idle_overlay()

    def _handle_audio_too_short(self, was_waking: bool) -> None:
        if was_waking and not self.transcription.is_ready():
            self.state_mgr.set_state("loading")
            self.state_mgr.set_status("Waking speech model…", "warning")
            self._show_overlay_if_enabled("Waking model…", "waking")
        else:
            self.state_mgr.set_state(self._idle_state_for_transcription())
            self.state_mgr.set_status("That was too short · hold and speak", "warning")
            self._hide_or_idle_overlay()

    def _handle_recording_stopped(self, _samples: int, queued_ahead: int) -> None:
        if not self.transcription.is_ready():
            self.state_mgr.set_status(
                "Waking model · will transcribe when ready…", "transcribing"
            )
            self._show_overlay_if_enabled("Waking · will transcribe…", "transcribing")
        elif queued_ahead > 0:
            self.state_mgr.set_status(
                "Recording queued; finishing current phrase…", "transcribing"
            )
            self._show_overlay_if_enabled("Transcribing…", "transcribing")
        else:
            self._show_overlay_if_enabled("Transcribing…", "transcribing")
        self.state_mgr.set_state("transcribing")

    def _on_rms_tick(self) -> None:
        rms = self.audio.latest_rms if self.audio.is_recording else 0.0
        self.window.overview_page.visualizer.set_rms(rms)
        self.overlay.set_rms(rms)
        if not self.audio.is_recording and rms <= 0.001:
            self._rms_timer.stop()

    def _indicator_enabled(self) -> bool:
        cfg = self.settings.get_widget_config("dictation_indicator")
        return (
            bool(cfg.get("enabled", self.settings.show_overlay))
            and cfg.get("visibility_mode", "active_only") != "hidden"
        )

    def _hide_or_idle_overlay(self) -> None:
        cfg = self.settings.get_widget_config("dictation_indicator")
        if bool(cfg.get("enabled", True)) and cfg.get("visibility_mode") == "always":
            self.overlay.show_status(
                text="Ready" if self.transcription.is_ready() else "Sleeping",
                mode=self._idle_state_for_transcription(),
                style_key=self.settings.get_animation_style_key(),
                auto_hide_ms=0,
            )
        else:
            self.overlay.hide_animated()

    def _show_overlay_if_enabled(
        self, text: str, mode: str = "listening", auto_hide_ms: int = 0
    ) -> None:
        if not self._indicator_enabled():
            return
        cfg = self.settings.get_widget_config("dictation_indicator")
        if auto_hide_ms > 0 and cfg.get("visibility_mode") == "always":
            auto_hide_ms = 0
        self.overlay.show_status(
            text=text,
            mode=mode,
            style_key=self.settings.get_animation_style_key(),
            auto_hide_ms=auto_hide_ms,
            overlay_style_key=self.settings.get_overlay_style_key(),
            overlay_position=str(
                cfg.get("position_anchor", self.settings.overlay_position)
            ),
            preview=False,
        )

    def _cancel_preview_sequence(self) -> None:
        for t in self._preview_timers:
            t.stop()
            t.deleteLater()
        self._preview_timers.clear()

    def preview_indicator_pill(self) -> None:
        self._cancel_preview_sequence()
        cfg = self.settings.get_widget_config("dictation_indicator")
        anchor = str(cfg.get("position_anchor", self.settings.overlay_position))
        self.overlay.show_status(
            text="Listening · release to finish",
            mode="listening",
            style_key=self.settings.get_animation_style_key(),
            auto_hide_ms=3800,
            overlay_style_key=self.settings.get_overlay_style_key(),
            overlay_position=anchor,
            preview=True,
        )
        t_trans = QTimer(self)
        t_trans.setSingleShot(True)
        t_trans.timeout.connect(
            lambda: (
                self.overlay.show_status(
                    text="Transcribing…",
                    mode="transcribing",
                    style_key=self.settings.get_animation_style_key(),
                    auto_hide_ms=1600,
                    overlay_style_key=self.settings.get_overlay_style_key(),
                    overlay_position=anchor,
                    preview=True,
                )
                if not self.audio.is_recording
                else None
            )
        )
        t_trans.start(2100)

        t_done = QTimer(self)
        t_done.setSingleShot(True)
        t_done.timeout.connect(
            lambda: (
                self.overlay.show_status(
                    text="Done",
                    mode="done",
                    style_key=self.settings.get_animation_style_key(),
                    auto_hide_ms=700,
                    overlay_style_key=self.settings.get_overlay_style_key(),
                    overlay_position=anchor,
                    preview=True,
                )
                if not self.audio.is_recording
                else None
            )
        )
        t_done.start(3050)
        self._preview_timers.extend([t_trans, t_done])

    def _on_model_download_progress(
        self, model_name: str, pct: int, _detail: str
    ) -> None:
        self.window.overview_page.set_download_progress(True, pct)
        self.window.voice_page.set_model_download_progress(True, pct)
        self.window.voice_page.set_model_status(
            f"Downloading {model_name}… {pct}%", "warning"
        )

    def _on_model_loaded(
        self, model_name: str, device: str, fallback_reason: str
    ) -> None:
        self._was_sleeping = False
        self._last_activity = time.monotonic()
        self.window.overview_page.set_download_progress(False, 0)
        self.window.overview_page.set_reload_enabled(True)
        self.window.voice_page.set_reload_enabled(True)
        self.window.voice_page.set_model_download_progress(False, 0)

        dev_label = "CPU (int8)" if device == "cpu" else "NVIDIA GPU"
        if fallback_reason:
            self.window.voice_page.set_model_status(
                f"Active: {model_name} on CPU (CUDA unavailable)", "warning"
            )
            self.window.show_toast(
                "CPU fallback active", f"{model_name} loaded on CPU.", "warning"
            )
        else:
            self.window.voice_page.set_model_status(
                f"Loaded: {model_name} on {dev_label}", "success"
            )

        if self.audio.is_recording:
            self.state_mgr.set_state("listening")
            self.state_mgr.set_status("Listening… release to finish", "active")
            if self.overlay.isVisible():
                self._show_overlay_if_enabled(
                    "Listening · release to finish", "listening"
                )
        elif not self.transcription.is_busy():
            self.state_mgr.set_state("ready")
            if fallback_reason:
                self.state_mgr.set_status(
                    f"Ready · {model_name} on CPU (CUDA unavailable)", "success"
                )
            else:
                self.state_mgr.set_status(
                    f"Ready · {model_name} on {dev_label}", "success"
                )
            if self.overlay.isVisible():
                self._show_overlay_if_enabled(
                    f"Ready · {dev_label}", mode="done", auto_hide_ms=1400
                )
        self._refresh_telemetry()

    def _on_model_error(self, error_msg: str) -> None:
        self.window.overview_page.set_download_progress(False, 0)
        self.window.overview_page.set_reload_enabled(True)
        self.window.voice_page.set_reload_enabled(True)
        self.window.voice_page.set_model_download_progress(False, 0)
        self.window.voice_page.set_model_status(f"Model error: {error_msg}", "error")
        self.state_mgr.set_status(f"Model unavailable: {error_msg}", "error")
        self.state_mgr.set_state("error")
        self.window.show_toast("Model error", error_msg, "error")
        self._hide_or_idle_overlay()

    def _on_model_unloaded(self) -> None:
        self._was_sleeping = False
        if (
            self.audio.is_recording
            or self.transcription.is_busy()
            or self.transcription.has_model()
        ):
            self._refresh_telemetry()
            return
        self.state_mgr.set_state("sleeping")
        self.state_mgr.set_status("Sleeping · model memory released", "muted")
        self.window.voice_page.set_model_status(
            "Model sleeping (VRAM released)", "muted"
        )
        self._refresh_telemetry()

    def _on_transcription_ready(
        self, result: str, detected: str, device: str, remaining: int
    ) -> None:
        self._last_activity = time.monotonic()
        if not result:
            if not self.audio.is_recording and remaining == 0:
                self.state_mgr.set_state(self._idle_state_for_transcription())
                self.state_mgr.set_status("No speech detected · try again", "warning")
                self._hide_or_idle_overlay()
            return

        mode = self.settings.operating_mode
        wants_llm = mode == "smart" and self.settings.refinement_enabled
        policy = self._active_policy or self.resource_manager.evaluate_policy(
            wants_llm=wants_llm
        )
        app_info = dict(self._active_app_info)

        if (
            policy.llm_allowed
            and self.settings.refinement_enabled
            and not self.audio.is_recording
        ):
            self._rerefine_entry_id = None
            self._pending_transcribe_meta = {
                "detected": detected,
                "device": device,
                "remaining": remaining,
                "mode": mode,
                "duration_sec": self._last_recording_duration,
            }
            self.state_mgr.set_state("refining")
            self.state_mgr.set_status("Refining speech with local AI…", "transcribing")
            self._show_overlay_if_enabled("Refining…", "refining")
            self.refinement.refine_async(result, detected, policy, app_info)
            return

        self._pending_transcribe_meta.clear()
        app_profile = (
            detect_app_profile(
                app_info.get("process_name", ""), app_info.get("window_title", "")
            )
            if self.settings.context_awareness_enabled and app_info
            else "general"
        )
        self._finalize_transcript_output(
            final_text=result,
            raw_text=result,
            detected=detected,
            device=device,
            mode="instant" if mode == "instant" else mode,
            app_profile=app_profile,
            was_refined=False,
            remaining=remaining,
            duration_sec=self._last_recording_duration,
        )

    def _on_refinement_ready(
        self, final_text: str, raw_text: str, app_profile: str, was_refined: bool
    ) -> None:
        if self._rerefine_entry_id:
            entry_id = self._rerefine_entry_id
            self._rerefine_entry_id = None
            updated = self.history_store.update_entry_text(
                entry_id, final_text, was_refined=was_refined
            )
            self.window.history_page.set_entries(self.history_store.list_entries())
            if updated is not None and (
                not self._last_transcript or self._last_transcript == raw_text
            ):
                self._last_transcript = final_text
                self.window.overview_page.set_transcript(
                    final_text, detected_language=updated.language
                )
            self.state_mgr.set_state(self._idle_state_for_transcription())
            self.state_mgr.set_status("Re-refinement complete", "success")
            self.window.show_toast(
                "Transcript re-refined", "Updated in history.", "success"
            )
            self._refresh_telemetry()
            return

        meta = dict(self._pending_transcribe_meta)
        self._pending_transcribe_meta.clear()
        self._finalize_transcript_output(
            final_text=final_text,
            raw_text=raw_text,
            detected=str(meta.get("detected", "")),
            device=str(meta.get("device", "cpu")),
            mode=self.settings.operating_mode,
            app_profile=app_profile,
            was_refined=was_refined,
            remaining=int(meta.get("remaining", 0)),
            duration_sec=float(meta.get("duration_sec", 0.0)),
        )

    def _finalize_transcript_output(
        self,
        final_text: str,
        raw_text: str,
        detected: str,
        device: str,
        mode: str,
        app_profile: str,
        was_refined: bool,
        remaining: int,
        duration_sec: float = 0.0,
    ) -> None:
        dev_name = "CPU" if device == "cpu" else "GPU"
        self._last_transcript = final_text
        self.window.overview_page.set_transcript(final_text, detected_language=detected)

        rec = self.history_store.add_entry(
            text=final_text,
            language=detected,
            device=device,
            raw_text=raw_text if was_refined else "",
            mode=mode,
            app_context=app_profile,
            duration_sec=duration_sec,
            was_refined=was_refined,
            timestamp=datetime.now().strftime("%H:%M:%S"),
        )
        self.window.history_page.add_entry(rec)

        if self.audio.is_recording:
            self.state_mgr.set_status("Listening… release to finish", "active")
            self.state_mgr.set_state("listening")
        elif remaining > 0:
            self.state_mgr.set_status("Transcribing next phrase…", "transcribing")
            self.state_mgr.set_state("transcribing")
        else:
            suffix = " · AI Refined" if was_refined else ""
            lang_part = f"{detected} detected · " if detected else ""
            idle_state = self._idle_state_for_transcription()
            if idle_state == "ready":
                self.state_mgr.set_state("ready")
                self.state_mgr.set_status(
                    f"{lang_part}{dev_name}{suffix} · Ready", "success"
                )
            elif idle_state == "loading":
                self.state_mgr.set_state("loading")
                self.state_mgr.set_status(
                    f"{lang_part}{dev_name}{suffix} · Loading model…", "warning"
                )
            else:
                self.state_mgr.set_state("sleeping")
                self.state_mgr.set_status(
                    f"{lang_part}{dev_name}{suffix} · Sleeping (VRAM released)", "muted"
                )
                self.window.voice_page.set_model_status(
                    "Model sleeping (VRAM released)", "muted"
                )
            self._show_overlay_if_enabled("Done", mode="done", auto_hide_ms=650)

        self._refresh_telemetry()

        if self.settings.paste:
            QTimer.singleShot(
                120, lambda r=final_text: self.paste_service.paste_async(r)
            )

    def _on_transcription_error(self, err_msg: str, remaining: int) -> None:
        self.window.overview_page.set_reload_enabled(True)
        self.window.voice_page.set_reload_enabled(True)
        self.state_mgr.set_status(f"Transcription error: {err_msg}", "error")
        if remaining == 0 and not self.audio.is_recording:
            self.state_mgr.set_state("error")
            self._hide_or_idle_overlay()

    def _on_paste_status(self, message: str, tone: str) -> None:
        if not self.audio.is_recording:
            self.state_mgr.set_status(message, tone)
            if tone in ("warning", "error"):
                self.window.show_toast("Paste notice", message, tone)

    def _copy_specific_text(self, text: str) -> None:
        if self.paste_service.copy_to_clipboard(text):
            self.window.show_toast(
                "Copied to clipboard",
                f"{len(text.split())} words copied.",
                "success",
                2000,
            )

    def copy_latest_transcript(self) -> None:
        if self._last_transcript and self.paste_service.copy_to_clipboard(
            self._last_transcript
        ):
            self.window.overview_page.show_copied_feedback()

    def _rerefine_latest(self) -> None:
        entries = self.history_store.list_entries()
        if entries:
            self._rerefine_history_entry(entries[0].id)
        elif self._last_transcript:
            policy = self.resource_manager.evaluate_policy(wants_llm=True)
            if not policy.llm_allowed:
                self.window.show_toast(
                    "AI refinement unavailable", policy.reason, "warning"
                )
                return
            self.state_mgr.set_state("refining")
            self.refinement.refine_async(
                self._last_transcript, self.settings.language, policy, {}
            )

    def _rerefine_history_entry(self, entry_id: str) -> None:
        entry = self.history_store.get_entry(entry_id)
        if entry is None:
            return
        policy = self.resource_manager.evaluate_policy(wants_llm=True)
        if not policy.llm_allowed:
            self.window.show_toast(
                "AI refinement unavailable", policy.reason, "warning"
            )
            return
        self._rerefine_entry_id = entry_id
        self.state_mgr.set_state("refining")
        self.state_mgr.set_status(
            "Re-refining transcript with local AI…", "transcribing"
        )
        self.refinement.refine_async(
            entry.raw_text or entry.text,
            entry.language or self.settings.language,
            policy,
            {},
        )

    def _on_delete_history_entry(self, entry_id: str) -> None:
        if self.history_store.delete_entry(entry_id):
            self.window.history_page.set_entries(self.history_store.list_entries())
            self._refresh_telemetry()

    def _on_clear_history(self) -> None:
        self.history_store.clear()
        self._refresh_telemetry()
        self.window.show_toast("History cleared", "", "info", 2200)

    def _on_history_retention_changed(self, retention: str) -> None:
        self.settings.update(history_retention=retention)
        self.history_store.set_retention(retention)
        self.window.history_page.set_entries(self.history_store.list_entries())
        self.window.show_toast(
            "History retention updated", retention.upper(), "info", 2400
        )

    def _on_export_history(self, fmt: str, dest_path) -> None:
        try:
            content = self.history_store.export_content(fmt)
            dest_path.write_text(content, encoding="utf-8")
            self.window.show_toast("History exported", dest_path.name, "success")
        except OSError as exc:
            self.window.show_toast("Export failed", str(exc), "error")

    def begin_shortcut_capture(self, target: str = "dictation") -> None:
        self._capture_target = target
        self.state_mgr.set_status(
            "Press the shortcut keys together, then release · Esc cancels", "active"
        )
        if target == "palette":
            self.window.appearance_page.palette_hotkey_btn.set_capturing(True)
        else:
            self.window.overview_page.shortcut_btn.set_capturing(True)
            self.window.voice_page.shortcut_btn.set_capturing(True)
        self.hotkey.begin_capture()

    def _on_hotkey_captured(self, keys: set[str]) -> None:
        sorted_keys = sorted(keys)
        self.window.overview_page.shortcut_btn.set_capturing(False)
        self.window.voice_page.shortcut_btn.set_capturing(False)
        self.window.appearance_page.palette_hotkey_btn.set_capturing(False)

        if self._capture_target == "palette":
            if HotkeyService.has_hotkey_conflict(sorted_keys, self.settings.hotkey):
                self.window.show_toast(
                    "Shortcut conflict",
                    "Command Palette shortcut matches your dictation shortcut. Choose a different combination.",
                    "warning",
                )
                return
            self.settings.update(command_palette_hotkey=sorted_keys)
            self.hotkey.set_palette_hotkey(
                self.settings.command_palette_hotkey,
                self.settings.command_palette_global_enabled,
            )
            self.window.appearance_page.palette_hotkey_btn.set_hotkey(
                self.settings.command_palette_hotkey
            )
            self.window.show_toast(
                "Palette shortcut updated",
                " + ".join(nice_key(k) for k in self.settings.command_palette_hotkey),
                "success",
            )
            return

        if (
            self.settings.command_palette_global_enabled
            and HotkeyService.has_hotkey_conflict(
                sorted_keys, self.settings.command_palette_hotkey
            )
        ):
            self.window.show_toast(
                "Shortcut conflict",
                "Dictation shortcut matches global Command Palette shortcut. Palette global hook disabled.",
                "warning",
            )
            self.settings.update(command_palette_global_enabled=False)
            self.window.appearance_page.palette_global_switch.sync_checked(False)
            self.hotkey.set_palette_hotkey(self.settings.command_palette_hotkey, False)

        self.settings.update(hotkey=sorted_keys)
        self.hotkey.set_hotkey(self.settings.hotkey)
        self.window.overview_page.shortcut_btn.set_hotkey(self.settings.hotkey)
        self.window.voice_page.shortcut_btn.set_hotkey(self.settings.hotkey)
        self.state_mgr.set_status("Shortcut updated", "success")

    def _on_hotkey_capture_cancelled(self) -> None:
        self.window.overview_page.shortcut_btn.set_capturing(False)
        self.window.voice_page.shortcut_btn.set_capturing(False)
        self.window.appearance_page.palette_hotkey_btn.set_capturing(False)
        self.state_mgr.set_status("Shortcut change cancelled", "muted")

    def _reset_shortcut_default(self) -> None:
        self.settings.update(hotkey=list(DEFAULT_HOTKEY))
        self.hotkey.set_hotkey(self.settings.hotkey)
        self.window.overview_page.shortcut_btn.set_hotkey(self.settings.hotkey)
        self.window.voice_page.shortcut_btn.set_hotkey(self.settings.hotkey)
        self.state_mgr.set_status("Shortcut reset to Alt + Shift", "success")

    def _on_trigger_mode_changed(self, mode: str) -> None:
        self.settings.update(trigger_mode=mode)
        self.hotkey.set_trigger_mode(mode)
        self.window.overview_page.sync_quick_toggles(
            paste=self.settings.paste,
            overlay=self.settings.show_overlay,
            refinement=self.settings.refinement_enabled,
            trigger_mode=mode,
        )

    def _on_hold_delay_changed(self, delay_ms: int) -> None:
        self.settings.update(hold_delay_ms=delay_ms)
        self.hotkey.set_hold_delay_ms(delay_ms)

    def _refresh_audio_devices(self) -> None:
        devices = AudioCaptureService.list_input_devices()
        self.window.voice_page.set_input_devices(
            devices, self.settings.input_device_index
        )
        self._refresh_telemetry()

    def _on_input_device_changed(self, device_index: object) -> None:
        idx = int(device_index) if device_index is not None else None
        self.settings.update(input_device_index=idx)
        self.audio.set_input_device(idx)
        self._refresh_telemetry()

    def _on_model_selected(self, model_name: str) -> None:
        self.settings.update(model=model_name)
        self.transcription.set_desired_model(model_name)
        if (
            self.transcription.has_model()
            and self.transcription.get_loaded_model_name() != model_name
        ):
            self.window.voice_page.set_model_status(
                f"Selected {model_name} · click Reload to switch", "accent"
            )
            self.state_mgr.set_status(
                f"Selected {model_name} · click Reload Model to switch", "active"
            )
        self._refresh_telemetry()

    def reload_model(self) -> None:
        self.window.overview_page.set_reload_enabled(False)
        self.window.voice_page.set_reload_enabled(False)
        self.transcription.request_load(self.settings.model, force=True)

    def _on_language_selected(self, language_code: str) -> None:
        self.settings.update(language=language_code)
        self.transcription.set_language(language_code)
        self.state_mgr.set_status(f"Language mode saved ({language_code})", "success")

    def _on_auto_punctuation_toggled(self, enabled: bool) -> None:
        self.settings.update(auto_punctuation=enabled)
        self.transcription.set_auto_punctuation(enabled)

    def _on_paste_toggled(self, checked: bool) -> None:
        self.settings.update(paste=checked)
        self.window.voice_page.paste_switch.sync_checked(checked)
        self.window.overview_page.sync_quick_toggles(
            paste=checked,
            overlay=self.settings.show_overlay,
            refinement=self.settings.refinement_enabled,
            trigger_mode=self.settings.trigger_mode,
        )
        self._refresh_telemetry()

    def _apply_theme_from_settings(self, emit_refresh: bool = True) -> None:
        tokens = self.theme_manager.apply_from_settings(self.settings)
        qss = load_stylesheet(tokens.mode, tokens=tokens)
        if qss:
            self.app.setStyleSheet(qss)
        if emit_refresh and hasattr(self, "window"):
            self.window.refresh_theme(tokens.mode)
            self.tray.refresh_theme()
            self.widget_manager.refresh_theme()

    def _on_system_color_scheme_changed(self, _scheme) -> None:
        if self.settings.theme_mode == "system":
            self._apply_theme_from_settings(emit_refresh=True)

    def _toggle_theme_mode(self) -> None:
        next_mode = "light" if self.theme_manager.tokens.mode == "dark" else "dark"
        self._on_theme_mode_changed(next_mode)

    def _on_theme_mode_changed(self, theme_mode: str) -> None:
        self.settings.update(theme_mode=theme_mode)
        self.window.appearance_page.set_theme_mode(self.settings.theme_mode)
        self._apply_theme_from_settings(emit_refresh=True)
        self.window.overview_page.set_runtime_state(self.state_mgr.state)
        self.window.overview_page.set_status_message(
            self.state_mgr.status_text, self.state_mgr.status_tone
        )
        self.state_mgr.set_status(
            f"Theme: {self.settings.theme_mode.title()}", "success"
        )

    def _on_accent_color_changed(self, hex_col: str) -> None:
        self.settings.update(accent_color=hex_col)
        self._apply_theme_from_settings(emit_refresh=True)

    def _on_glass_style_changed(self, style: str) -> None:
        self.settings.update(glass_style=style)
        self._apply_theme_from_settings(emit_refresh=True)

    def _on_glass_intensity_changed(self, val: int) -> None:
        self.settings.update(glass_intensity=int(val))
        self._apply_theme_from_settings(emit_refresh=True)

    def _on_ambient_aurora_toggled(self, enabled: bool) -> None:
        self.settings.update(ambient_aurora=bool(enabled))
        self._apply_theme_from_settings(emit_refresh=True)

    def _on_specular_highlights_toggled(self, enabled: bool) -> None:
        self.settings.update(specular_highlights=bool(enabled))
        self._apply_theme_from_settings(emit_refresh=True)

    def _on_ui_density_changed(self, density: str) -> None:
        self.settings.update(ui_density=density)
        self._apply_theme_from_settings(emit_refresh=True)

    def _on_corner_radius_changed(self, radius: str) -> None:
        self.settings.update(corner_radius=radius)
        self._apply_theme_from_settings(emit_refresh=True)

    def _on_font_size_changed(self, size_pt: float) -> None:
        self.settings.update(font_size_pt=size_pt)
        self._apply_theme_from_settings(emit_refresh=True)

    def _on_font_family_changed(self, family: str) -> None:
        self.settings.update(font_family=family)
        self._apply_theme_from_settings(emit_refresh=True)

    def _on_sidebar_mode_changed(self, mode: str) -> None:
        self.settings.update(sidebar_mode=mode)
        self.window.set_sidebar_mode(mode)

    def _on_reduced_motion_toggled(self, enabled: bool) -> None:
        self.settings.update(reduced_motion=enabled)
        self._apply_theme_from_settings(emit_refresh=True)

    def _on_animation_style_changed(self, style_name: str) -> None:
        self.settings.update(animation_style=style_name)
        style_key = self.settings.get_animation_style_key()
        self.window.overview_page.visualizer.set_style_key(style_key)
        self.widget_manager.sync_widget("dictation_indicator")

    def _on_palette_global_toggled(self, enabled: bool) -> None:
        if enabled and HotkeyService.has_hotkey_conflict(
            self.settings.command_palette_hotkey, self.settings.hotkey
        ):
            self.window.show_toast(
                "Shortcut conflict",
                "Change Command Palette shortcut first so it differs from your dictation hotkey.",
                "warning",
            )
            self.window.appearance_page.palette_global_switch.sync_checked(False)
            return
        self.settings.update(command_palette_global_enabled=enabled)
        self.hotkey.set_palette_hotkey(self.settings.command_palette_hotkey, enabled)

    def _on_overlay_toggled(self, checked: bool) -> None:
        self.settings.update(show_overlay=checked)
        self.window.overview_page.sync_quick_toggles(
            paste=self.settings.paste,
            overlay=checked,
            refinement=self.settings.refinement_enabled,
            trigger_mode=self.settings.trigger_mode,
        )
        self.window.widgets_page.sync_widgets_config(self.settings.floating_widgets)
        if not checked:
            self._cancel_preview_sequence()
        self.widget_manager.sync_widget("dictation_indicator")

    def _on_widget_setting_changed(self, widget_id: str, updates: dict) -> None:
        self.settings.update_widget_config(widget_id, **updates)
        self.widget_manager.sync_widget(widget_id)
        if widget_id == "dictation_indicator":
            self.window.overview_page.sync_quick_toggles(
                paste=self.settings.paste,
                overlay=self.settings.show_overlay,
                refinement=self.settings.refinement_enabled,
                trigger_mode=self.settings.trigger_mode,
            )

    def _on_reset_widget_positions(self) -> None:
        self.widget_manager.reset_all_positions()
        self.window.widgets_page.sync_widgets_config(self.settings.floating_widgets)
        self.window.show_toast(
            "Widget positions reset", "Restored default screen anchors.", "info", 2200
        )

    def _open_widget_settings(self, widget_id: str) -> None:
        self.window.restore_and_focus()
        self.window.navigate_to("widgets")
        self.window.widgets_page.select_widget(widget_id)

    def _on_idle_unload_toggled(self, checked: bool) -> None:
        self.settings.update(idle_unload=checked)
        self._refresh_telemetry()

    def _apply_recommended_performance(self) -> None:
        self.settings.update(
            gpu_vram_budget_mb=3584,
            gpu_util_threshold_pct=75,
            max_cpu_threads=4,
            idle_unload=True,
            allow_ai_on_battery=False,
            battery_threshold_pct=25,
            disable_llm_on_battery_saver=True,
            cpu_only_on_battery=False,
        )
        self._refresh_telemetry()
        self.state_mgr.set_status(
            "Applied recommended performance and power settings", "success"
        )
        self.window.show_toast(
            "Preset applied", "Recommended GPU/CPU & battery limits saved.", "success"
        )

    def _refresh_llm_status(self) -> None:
        backend = self.settings.llm_backend
        model_key = self.settings.llm_model
        meta = LLM_MODELS.get(model_key, {})
        if backend == "disabled" or not self.settings.refinement_enabled:
            self.window.ai_page.set_llm_status("Local AI refinement disabled", "muted")
        elif backend == "llama_cpp":
            if self.runtime_downloader.is_ready_for(model_key):
                self.window.ai_page.set_llm_status(
                    f"Ready: {meta.get('label', model_key)} (built-in llama.cpp)",
                    "success",
                )
            else:
                self.window.ai_page.set_llm_status(
                    f"Not downloaded: {meta.get('label', model_key)} (~{meta.get('size_mb', 0)} MB)",
                    "warning",
                )
        elif backend == "ollama":
            ok = self.llm_backends["ollama"].is_available()
            self.window.ai_page.set_llm_status(
                "Ollama server detected"
                if ok
                else "Ollama server not running (optional)",
                "success" if ok else "warning",
            )
        elif backend == "cloud":
            self.window.ai_page.set_llm_status(
                "Offline-Only Mode blocks Cloud API"
                if self.settings.offline_only
                else "Cloud OpenAI-compatible API selected",
                "warning" if self.settings.offline_only else "muted",
            )
        self._refresh_telemetry()

    def _ensure_smart_assets_if_needed(self) -> None:
        if (
            self._shutting_down
            or self.settings.offline_only
            or not self.settings.refinement_enabled
        ):
            return
        mode = self.settings.operating_mode
        wants_llm = mode == "smart"
        if not wants_llm or self.settings.llm_backend != "llama_cpp":
            return
        if (
            self.runtime_downloader.is_ready_for(self.settings.llm_model)
            or self.runtime_downloader.is_busy()
        ):
            return
        self.window.ai_page.set_llm_download_progress(True, 0)
        self.window.overview_page.set_download_progress(True, 0)
        self.state_mgr.set_status(
            "Downloading refinement model · Instant Dictation is ready in the meantime.",
            "warning",
        )
        self.runtime_downloader.ensure_assets_async(
            self.settings.llm_model,
            prefer_cuda=self._cuda_available,
        )

    def _toggle_operating_mode(self) -> None:
        next_mode = "instant" if self.settings.operating_mode == "smart" else "smart"
        self._on_operating_mode_changed(next_mode)

    def _on_operating_mode_changed(self, mode: str) -> None:
        self.settings.update(operating_mode=mode)
        self.window.overview_page.set_operating_mode(mode)
        self.window.ai_page.set_operating_mode(mode)
        if (
            mode == "smart"
            and self.settings.refinement_enabled
            and self.settings.llm_backend == "llama_cpp"
        ):
            if not self.runtime_downloader.is_ready_for(self.settings.llm_model):
                if self.settings.offline_only:
                    self.state_mgr.set_status(
                        "Offline-Only Mode is active · Instant Dictation will be used.",
                        "warning",
                    )
                else:
                    self._ensure_smart_assets_if_needed()
                return
        self.state_mgr.set_status(
            f"Mode switched to {mode.replace('_', ' ').title()}", "success"
        )

    def _on_refinement_enabled_toggled(self, enabled: bool) -> None:
        self.settings.update(refinement_enabled=enabled)
        self.window.ai_page.refinement_switch.sync_checked(enabled)
        self.window.overview_page.sync_quick_toggles(
            paste=self.settings.paste,
            overlay=self.settings.show_overlay,
            refinement=enabled,
            trigger_mode=self.settings.trigger_mode,
        )
        self._refresh_llm_status()

    def _on_custom_instructions_changed(self, text: str) -> None:
        self.settings.update(refinement_custom_instructions=text)
        self.window.show_toast(
            "Prompt saved", "Custom refinement instructions updated.", "success", 2200
        )

    def _on_system_prompt_override_changed(self, text: str) -> None:
        self.settings.update(refinement_system_prompt_override=text)

    def _on_offline_only_toggled(self, enabled: bool) -> None:
        self.settings.update(offline_only=enabled)
        self._refresh_llm_status()

    def _on_llm_backend_changed(self, backend: str) -> None:
        if self.runtime_downloader.is_busy():
            return
        self.settings.update(llm_backend=backend)
        self.resource_manager.unload_llm()
        self._refresh_llm_status()

    def _on_llm_model_changed(self, model_key: str) -> None:
        if self.runtime_downloader.is_busy():
            return
        self.settings.update(llm_model=model_key)
        self.resource_manager.unload_llm()
        self._refresh_llm_status()

    def _on_llm_download_requested(self) -> None:
        if self.settings.offline_only:
            self.window.ai_page.set_llm_status(
                "Disable Offline-Only Mode to download assets", "error"
            )
            return
        self.window.ai_page.set_llm_download_progress(True, 0)
        self.window.overview_page.set_download_progress(True, 0)
        self.runtime_downloader.ensure_assets_async(
            self.settings.llm_model,
            prefer_cuda=self._cuda_available,
        )

    def _on_llm_remove_requested(self) -> None:
        if self.runtime_downloader.is_busy():
            return
        self.resource_manager.unload_llm()
        self.runtime_downloader.remove_model(self.settings.llm_model)
        self._refresh_llm_status()

    def _on_llm_download_progress(self, label: str, pct: int, detail: str) -> None:
        self.window.ai_page.set_llm_download_progress(True, pct)
        self.window.ai_page.set_llm_status(f"{label}: {detail}", "warning")
        self.window.overview_page.set_download_progress(True, pct)
        if not self.audio.is_recording and not self.transcription.is_busy():
            self.state_mgr.set_status(
                f"Downloading refinement model ({detail}) · Instant Dictation is ready in the meantime.",
                "warning",
            )

    def _on_llm_download_finished(self, ok: bool, msg: str) -> None:
        self.window.ai_page.set_llm_download_progress(False, 0)
        self.window.overview_page.set_download_progress(False, 0)
        if ok:
            self._refresh_llm_status()
            if self.settings.operating_mode == "smart":
                self.state_mgr.set_status(
                    "Refinement model ready · Smart Dictation is now active.", "success"
                )
            else:
                self.state_mgr.set_status(msg, "success")
            self.window.show_toast("Local AI ready", msg, "success")
        else:
            self.window.ai_page.set_llm_status(f"Download failed: {msg}", "error")
            if "cancelled" in msg.lower():
                self.state_mgr.set_status(
                    "Refinement download cancelled · Instant Dictation remains active.",
                    "muted",
                )

    def _build_command_items(self) -> list[CommandItem]:
        def _nav(key: str):
            self.window.restore_and_focus()
            self.window.navigate_to(key)

        cmds = [
            CommandItem(
                "toggle_dictation",
                "Stop Dictation" if self.audio.is_recording else "Start Dictation",
                "Dictation",
                "mic",
                self.toggle_dictation,
            ),
            CommandItem(
                "toggle_mode",
                f"Switch to {'Instant' if self.settings.operating_mode == 'smart' else 'Smart'} Dictation",
                "Dictation",
                "sparkles",
                self._toggle_operating_mode,
            ),
            CommandItem(
                "toggle_refinement",
                f"{'Disable' if self.settings.refinement_enabled else 'Enable'} AI Refinement",
                "AI",
                "sparkles",
                lambda: self._on_refinement_enabled_toggled(
                    not self.settings.refinement_enabled
                ),
            ),
            CommandItem(
                "toggle_theme",
                f"Switch to {'Light' if self.theme_manager.tokens.mode == 'dark' else 'Dark'} Theme",
                "Appearance",
                "sun",
                self._toggle_theme_mode,
            ),
            CommandItem(
                "toggle_indicator",
                f"{'Hide' if self._indicator_enabled() else 'Show'} Floating Dictation Indicator",
                "Widgets",
                "widgets",
                lambda: self._on_overlay_toggled(not self._indicator_enabled()),
            ),
            CommandItem(
                "reload_model",
                "Reload Whisper Model",
                "Models",
                "reload",
                self.reload_model,
            ),
            CommandItem(
                "show_sidebar",
                "Expand Navigation Sidebar",
                "Appearance",
                "chevron_right",
                lambda: self._on_sidebar_mode_changed("expanded"),
            ),
            CommandItem(
                "run_wizard",
                "Run First-Run Setup Wizard",
                "Navigation",
                "sparkles",
                lambda: (_nav("about"), self._run_first_run_setup(force_show=True)),
            ),
        ]
        nav_pages = (
            ("overview", "Go to Overview", "home"),
            ("history", "Go to Dictation History", "history"),
            ("dictionary", "Open Personal Dictionary", "dictionary"),
            ("voice", "Go to Voice & Dictation", "mic"),
            ("ai", "Go to AI Refinement", "sparkles"),
            ("widgets", "Go to Floating Indicator", "widgets"),
            ("appearance", "Go to Appearance & Personalization", "palette"),
            ("about", "Go to About & Diagnostics", "about"),
        )
        for key, label, ic in nav_pages:
            cmds.append(
                CommandItem(
                    f"nav_{key}", label, "Navigation", ic, lambda k=key: _nav(k)
                )
            )

        for m in WHISPER_MODELS:
            cmds.append(
                CommandItem(
                    f"model_{m}",
                    f"Select Whisper Model: {m}",
                    "Models",
                    "cpu",
                    lambda mod=m: (self._on_model_selected(mod), self.reload_model()),
                )
            )
        return cmds

    def open_command_palette(self) -> None:
        if self._shutting_down:
            return
        dlg = CommandPaletteDialog(
            self._build_command_items(),
            parent=self.window if self.window.isVisible() else None,
        )
        dlg.exec()

    def _on_auto_update_ready(self, staged_info: object) -> None:
        if self._shutting_down or not isinstance(staged_info, dict):
            return
        self._staged_update = staged_info
        ver = str(staged_info.get("version") or "").strip()
        commit = str(staged_info.get("commit") or "").strip()
        ver_tag = (
            f"v{ver} ({commit})" if ver and commit else (f"v{ver}" if ver else commit)
        )
        desc = str(staged_info.get("description") or "").strip()

        title = f"Update ready ({ver_tag})" if ver_tag else "Update ready"
        subtitle = desc or "Restart Rorishper to apply the latest version."
        self.window.update_banner.show_ready(title, subtitle)

        if not self.audio.is_recording and not self.transcription.is_busy():
            dlg = ConfirmDialog(
                f"Update Available ({ver_tag})" if ver_tag else "Update Available",
                "A new version of Rorishper has been downloaded from GitHub and is ready to install.\n\n"
                "Restart now to apply the update? Your settings and downloaded models will be preserved.",
                confirm_text="Restart Now",
                cancel_text="Later",
                danger=False,
                parent=self.window,
            )
            if dlg.exec() == ConfirmDialog.DialogCode.Accepted:
                self._on_restart_for_update()

    def _on_restart_for_update(self) -> None:
        if not self._staged_update:
            return
        ok, err = launch_apply_and_restart(
            self._staged_update,
            on_before_quit=self._prepare_for_restart_exit,
        )
        if not ok:
            self.state_mgr.set_status(f"Could not restart for update: {err}", "error")

    def _prepare_for_restart_exit(self) -> None:
        self.window.prepare_force_quit()
        self.shutdown()
        self.app.quit()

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
        elif (
            not self.transcription.has_model()
            and not self.transcription.is_busy()
            and not self.audio.is_recording
            and self.state_mgr.state == "ready"
        ):
            self._on_model_unloaded()

        self.hotkey.ensure_alive()
        self.transcription.ensure_alive()

    def _on_wake_poll(self) -> None:
        if (
            self._instance_guard is not None
            and self._instance_guard.poll_wake_requested()
        ):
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
        self.history_store.save()
        self.runtime_downloader.cancel()
        self.hotkey.stop()
        if self.audio.is_recording:
            self.audio.stop()
        self.resource_manager.shutdown()
        self.transcription.stop()
        self.widget_manager.shutdown()
        self.tray.stop()
        if self._instance_guard is not None:
            self._instance_guard.release()
