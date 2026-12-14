"""Categorized tabbed Settings page: General, AI & Dictionary, Performance & Power, Appearance, Updates."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from rorishper import __version__
from rorishper.constants import (
    ANIMATION_STYLES,
    LANGUAGE_OPTIONS,
    LLM_BACKENDS,
    LLM_MODELS,
    LLM_UNLOAD_POLICIES,
    OPERATING_MODES,
    OVERLAY_POSITIONS,
    OVERLAY_STYLES,
    THEME_MODES,
)
from rorishper.ui.styles.theme import Palette, ui_font
from rorishper.ui.widgets.animated_controls import (
    AnimatedButton,
    AnimatedToggleSwitch,
    FloatingWidgetStyleSelector,
    SegmentedStyleSelector,
    ShortcutKeycapButton,
    StyledComboBox,
)


class _SettingsSection(QFrame):
    """Categorized settings container with header and horizontal hairline dividers."""

    def __init__(self, title: str, subtitle: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("SettingsSection")
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(18, 15, 18, 15)
        self._layout.setSpacing(12)

        hdr = QVBoxLayout()
        hdr.setSpacing(2)
        t_lbl = QLabel(title.upper())
        t_lbl.setObjectName("SectionMicroLabel")
        hdr.addWidget(t_lbl)
        if subtitle:
            s_lbl = QLabel(subtitle)
            s_lbl.setObjectName("MutedText")
            s_lbl.setStyleSheet("font-size: 11.5px;")
            hdr.addWidget(s_lbl)
        self._layout.addLayout(hdr)

    def add_row(
        self,
        title: str,
        description: str,
        control: QWidget,
        add_divider: bool = True,
    ) -> QHBoxLayout:
        if add_divider:
            line = QFrame()
            line.setObjectName("Hairline")
            self._layout.addWidget(line)

        row = QHBoxLayout()
        row.setSpacing(16)
        text_col = QVBoxLayout()
        text_col.setSpacing(2)

        t_lbl = QLabel(title)
        t_lbl.setFont(ui_font(9.8, t_lbl.font().Weight.Medium))
        text_col.addWidget(t_lbl)

        if description:
            d_lbl = QLabel(description)
            d_lbl.setObjectName("MutedText")
            d_lbl.setStyleSheet("font-size: 11.5px;")
            d_lbl.setWordWrap(True)
            text_col.addWidget(d_lbl)

        row.addLayout(text_col, 1)
        row.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
        self._layout.addLayout(row)
        return row

    def add_widget(self, widget: QWidget, add_divider: bool = False) -> None:
        if add_divider:
            line = QFrame()
            line.setObjectName("Hairline")
            self._layout.addWidget(line)
        self._layout.addWidget(widget)


def _wrap_tab_page(sections: list[QWidget]) -> QScrollArea:
    """Wrap one or more settings sections inside a clean vertical scroll area."""
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    body = QWidget()
    body_layout = QVBoxLayout(body)
    body_layout.setContentsMargins(0, 4, 16, 12)
    body_layout.setSpacing(14)
    for sec in sections:
        body_layout.addWidget(sec)
    body_layout.addStretch()
    scroll.setWidget(body)
    return scroll


class SettingsPage(QWidget):
    """Structured, tabbed preferences interface for Rorishper."""

    model_changed = Signal(str)
    reload_model_requested = Signal()
    language_changed = Signal(str)
    shortcut_capture_requested = Signal()
    shortcut_reset_requested = Signal()
    paste_toggled = Signal(bool)
    animation_style_changed = Signal(str)
    overlay_style_changed = Signal(str)
    overlay_position_changed = Signal(str)
    theme_mode_changed = Signal(str)
    overlay_toggled = Signal(bool)
    preview_pill_requested = Signal()
    idle_unload_toggled = Signal(bool)
    auto_update_toggled = Signal(bool)
    check_updates_requested = Signal()
    apply_update_requested = Signal()
    restart_app_requested = Signal()
    rollback_requested = Signal()

    operating_mode_changed = Signal(str)
    live_preview_refine_toggled = Signal(bool)
    llm_backend_changed = Signal(str)
    llm_model_changed = Signal(str)
    llm_download_requested = Signal()
    llm_cancel_download_requested = Signal()
    llm_remove_requested = Signal()
    llm_unload_policy_changed = Signal(str)
    gpu_vram_budget_changed = Signal(int)
    gpu_util_threshold_changed = Signal(int)
    max_cpu_threads_changed = Signal(int)
    allow_ai_on_battery_toggled = Signal(bool)
    battery_threshold_changed = Signal(int)
    disable_llm_on_battery_saver_toggled = Signal(bool)
    cpu_only_on_battery_toggled = Signal(bool)
    context_awareness_toggled = Signal(bool)
    offline_only_toggled = Signal(bool)
    open_dictionary_requested = Signal()
    recommended_performance_requested = Signal()

    def __init__(self, models: list[str], settings_dict: dict, version_info: dict, parent: QWidget | None = None):
        super().__init__(parent)
        self._update_action_mode = "none"

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 18, 16, 16)
        outer.setSpacing(12)

        hdr = QVBoxLayout()
        hdr.setSpacing(2)
        title = QLabel("Settings")
        title.setObjectName("PageTitle")
        sub = QLabel("Configure speech recognition, AI refinement, power limits, appearance, and updates")
        sub.setObjectName("PageSubtitle")
        hdr.addWidget(title)
        hdr.addWidget(sub)
        outer.addLayout(hdr)

        tab_items = [
            ("general", "General"),
            ("ai", "AI & Dictionary"),
            ("performance", "Performance & Power"),
            ("appearance", "Appearance"),
            ("updates", "Updates"),
        ]
        self._tab_selector = SegmentedStyleSelector(tab_items, selected_value="general")
        self._tab_selector.selection_changed.connect(self._on_tab_selected)
        outer.addWidget(self._tab_selector)

        self._tabs = QStackedWidget()
        self._tab_indices: dict[str, int] = {}

        # ------------------------------------------------------------------
        # Tab 1: General (Transcription & Recording)
        # ------------------------------------------------------------------
        sec_trans = _SettingsSection(
            "Transcription",
            "Select the local Faster-Whisper model and language behavior",
        )
        model_ctrl = QWidget()
        mc_layout = QHBoxLayout(model_ctrl)
        mc_layout.setContentsMargins(0, 0, 0, 0)
        mc_layout.setSpacing(8)

        self.model_combo = StyledComboBox()
        self.model_combo.setMinimumWidth(170)
        self.model_combo.addItems(models)
        cur_model = settings_dict.get("model", "large-v3-turbo")
        if cur_model not in models:
            self.model_combo.addItem(cur_model)
        self.model_combo.setCurrentText(cur_model)
        self.model_combo.currentTextChanged.connect(self.model_changed.emit)
        mc_layout.addWidget(self.model_combo)

        self.reload_btn = AnimatedButton("Reload", variant="secondary", icon_name="reload")
        self.reload_btn.setToolTip("Load or switch to the selected Whisper model")
        self.reload_btn.clicked.connect(self.reload_model_requested.emit)
        mc_layout.addWidget(self.reload_btn)

        sec_trans.add_row(
            "Whisper Model",
            "Larger models improve accuracy (especially English and Hindi mix) at higher VRAM cost.",
            model_ctrl,
            add_divider=True,
        )

        self._model_status_lbl = QLabel("Active model status will appear here")
        self._model_status_lbl.setStyleSheet("color: #8E96AD; font-size: 11.5px;")
        sec_trans.add_widget(self._model_status_lbl)

        self._model_progress = QProgressBar()
        self._model_progress.setRange(0, 100)
        self._model_progress.setVisible(False)
        sec_trans.add_widget(self._model_progress)

        self.lang_combo = StyledComboBox()
        self.lang_combo.setMinimumWidth(200)
        for code, label in LANGUAGE_OPTIONS:
            self.lang_combo.addItem(label, userData=code)
        cur_lang = settings_dict.get("language", "auto")
        idx = self.lang_combo.findData(cur_lang)
        self.lang_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.lang_combo.currentIndexChanged.connect(self._on_language_changed)

        sec_trans.add_row(
            "Language Behavior",
            "Auto preserves simultaneous English and Hindi detection, or lock to a specific language.",
            self.lang_combo,
            add_divider=True,
        )

        sec_rec = _SettingsSection(
            "Recording",
            "Push-to-talk hardware polling and text insertion behavior",
        )
        hotkey_ctrl = QWidget()
        hk_layout = QHBoxLayout(hotkey_ctrl)
        hk_layout.setContentsMargins(0, 0, 0, 0)
        hk_layout.setSpacing(8)
        self.shortcut_btn = ShortcutKeycapButton(settings_dict.get("hotkey"))
        self.shortcut_btn.clicked.connect(self.shortcut_capture_requested.emit)
        hk_layout.addWidget(self.shortcut_btn)

        self.reset_hotkey_btn = AnimatedButton("Reset", variant="ghost")
        self.reset_hotkey_btn.setToolTip("Reset shortcut to Alt + Shift")
        self.reset_hotkey_btn.clicked.connect(self.shortcut_reset_requested.emit)
        hk_layout.addWidget(self.reset_hotkey_btn)

        sec_rec.add_row(
            "Global Push-to-Talk Shortcut",
            "Hold to capture audio from any app using reliable Windows hardware polling.",
            hotkey_ctrl,
            add_divider=True,
        )

        self.paste_switch = AnimatedToggleSwitch(checked=bool(settings_dict.get("paste", True)))
        self.paste_switch.toggled.connect(self.paste_toggled.emit)
        sec_rec.add_row(
            "Paste Transcription Into Active App",
            "Automatically triggers Ctrl+V via SendInput while preserving your previous clipboard.",
            self.paste_switch,
            add_divider=True,
        )
        self._tab_indices["general"] = self._tabs.addWidget(_wrap_tab_page([sec_trans, sec_rec]))

        # ------------------------------------------------------------------
        # Tab 2: AI & Dictionary
        # ------------------------------------------------------------------
        sec_ai = _SettingsSection(
            "AI & Intelligence",
            "Smart Dictation downloads and configures the local refinement model automatically",
        )
        self.mode_combo = StyledComboBox()
        self.mode_combo.setMinimumWidth(210)
        for code, label in OPERATING_MODES:
            self.mode_combo.addItem(label, userData=code)
        m_idx = self.mode_combo.findData(settings_dict.get("operating_mode", "smart"))
        self.mode_combo.setCurrentIndex(m_idx if m_idx >= 0 else 0)
        self.mode_combo.currentIndexChanged.connect(
            lambda: self.operating_mode_changed.emit(str(self.mode_combo.currentData()))
        )
        sec_ai.add_row(
            "Operating Mode",
            "Smart refines speech automatically with local AI; Instant uses Faster-Whisper only.",
            self.mode_combo,
            add_divider=True,
        )

        self.backend_combo = StyledComboBox()
        self.backend_combo.setMinimumWidth(220)
        for code, label in LLM_BACKENDS:
            self.backend_combo.addItem(label, userData=code)
        b_idx = self.backend_combo.findData(settings_dict.get("llm_backend", "llama_cpp"))
        self.backend_combo.setCurrentIndex(b_idx if b_idx >= 0 else 0)
        self.backend_combo.currentIndexChanged.connect(
            lambda: self.llm_backend_changed.emit(str(self.backend_combo.currentData()))
        )
        sec_ai.add_row(
            "Local Inference Backend",
            "Built-in llama.cpp runs locally with no external dependencies required.",
            self.backend_combo,
            add_divider=True,
        )

        llm_ctrl = QWidget()
        lc_layout = QHBoxLayout(llm_ctrl)
        lc_layout.setContentsMargins(0, 0, 0, 0)
        lc_layout.setSpacing(8)
        self.llm_model_combo = StyledComboBox()
        self.llm_model_combo.setMinimumWidth(230)
        for key, meta in LLM_MODELS.items():
            self.llm_model_combo.addItem(meta["label"], userData=key)
        lm_idx = self.llm_model_combo.findData(settings_dict.get("llm_model", "qwen3-4b-q4_k_m"))
        self.llm_model_combo.setCurrentIndex(lm_idx if lm_idx >= 0 else 0)
        self.llm_model_combo.currentIndexChanged.connect(
            lambda: self.llm_model_changed.emit(str(self.llm_model_combo.currentData()))
        )
        lc_layout.addWidget(self.llm_model_combo)

        self.llm_download_btn = AnimatedButton("Download", variant="secondary", icon_name="download")
        self.llm_download_btn.clicked.connect(self.llm_download_requested.emit)
        lc_layout.addWidget(self.llm_download_btn)

        self.llm_cancel_btn = AnimatedButton("Cancel", variant="danger")
        self.llm_cancel_btn.setVisible(False)
        self.llm_cancel_btn.clicked.connect(self.llm_cancel_download_requested.emit)
        lc_layout.addWidget(self.llm_cancel_btn)

        self.llm_remove_btn = AnimatedButton("Remove", variant="ghost")
        self.llm_remove_btn.clicked.connect(self.llm_remove_requested.emit)
        lc_layout.addWidget(self.llm_remove_btn)

        sec_ai.add_row(
            "Refinement Model (GGUF)",
            "Automatically downloaded and verified in AppData when Smart Dictation is active.",
            llm_ctrl,
            add_divider=True,
        )

        self._llm_status_lbl = QLabel("Local AI assets status will appear here")
        self._llm_status_lbl.setStyleSheet("color: #8E96AD; font-size: 11.5px;")
        sec_ai.add_widget(self._llm_status_lbl)

        self._llm_progress = QProgressBar()
        self._llm_progress.setRange(0, 100)
        self._llm_progress.setVisible(False)
        sec_ai.add_widget(self._llm_progress)

        self.unload_policy_combo = StyledComboBox()
        self.unload_policy_combo.setMinimumWidth(220)
        for code, label in LLM_UNLOAD_POLICIES:
            self.unload_policy_combo.addItem(label, userData=code)
        up_idx = self.unload_policy_combo.findData(settings_dict.get("llm_unload_policy", "immediate"))
        self.unload_policy_combo.setCurrentIndex(up_idx if up_idx >= 0 else 0)
        self.unload_policy_combo.currentIndexChanged.connect(
            lambda: self.llm_unload_policy_changed.emit(str(self.unload_policy_combo.currentData()))
        )
        sec_ai.add_row(
            "LLM Memory Unload Policy",
            "Immediate unloading guarantees zero idle VRAM usage while other GPU apps run.",
            self.unload_policy_combo,
            add_divider=True,
        )

        sec_ctx = _SettingsSection(
            "Context & Dictionary",
            "Improve accuracy for personal names, technical vocabulary, and active app formatting",
        )
        self.dict_btn = AnimatedButton("Manage Dictionary", variant="secondary")
        self.dict_btn.clicked.connect(self.open_dictionary_requested.emit)
        sec_ctx.add_row(
            "Personal Dictionary",
            "Add names, acronyms, and technical terms to guide Faster-Whisper and Smart Dictation.",
            self.dict_btn,
            add_divider=True,
        )

        self.context_switch = AnimatedToggleSwitch(checked=bool(settings_dict.get("context_awareness_enabled", True)))
        self.context_switch.toggled.connect(self.context_awareness_toggled.emit)
        sec_ctx.add_row(
            "Application Context Detection",
            "Adapts formatting for email and chat while preserving code and commands in terminals or IDEs.",
            self.context_switch,
            add_divider=True,
        )

        self.offline_switch = AnimatedToggleSwitch(checked=bool(settings_dict.get("offline_only", False)))
        self.offline_switch.toggled.connect(self.offline_only_toggled.emit)
        sec_ctx.add_row(
            "Offline-Only Mode",
            "Blocks cloud backends and external network downloads.",
            self.offline_switch,
            add_divider=True,
        )
        self._tab_indices["ai"] = self._tabs.addWidget(_wrap_tab_page([sec_ai, sec_ctx]))

        # ------------------------------------------------------------------
        # Tab 3: Performance & Power
        # ------------------------------------------------------------------
        sec_perf = _SettingsSection(
            "GPU & CPU Resource Limits",
            "Keep Rorishper lightweight alongside GPU-intensive creative or encoding workloads",
        )
        self.recommended_perf_btn = AnimatedButton("Apply Recommended", variant="secondary")
        self.recommended_perf_btn.clicked.connect(self._on_apply_recommended_clicked)
        sec_perf.add_row(
            "Recommended Preset",
            "Balanced defaults: 3584 MB VRAM cap, 75% GPU threshold, 4 CPU threads, and battery protection.",
            self.recommended_perf_btn,
            add_divider=True,
        )

        self.idle_switch = AnimatedToggleSwitch(checked=bool(settings_dict.get("idle_unload", True)))
        self.idle_switch.toggled.connect(self.idle_unload_toggled.emit)
        sec_perf.add_row(
            "Release Whisper GPU Memory After 5 Minutes Idle",
            "Frees VRAM automatically when inactive and wakes seamlessly on your next shortcut hold.",
            self.idle_switch,
            add_divider=True,
        )

        self.vram_budget_spin = QSpinBox()
        self.vram_budget_spin.setRange(512, 16384)
        self.vram_budget_spin.setSingleStep(256)
        self.vram_budget_spin.setSuffix(" MB")
        self.vram_budget_spin.setValue(int(settings_dict.get("gpu_vram_budget_mb", 3584)))
        self.vram_budget_spin.valueChanged.connect(self.gpu_vram_budget_changed.emit)
        sec_perf.add_row(
            "GPU VRAM Budget",
            "Maximum VRAM Rorishper may allocate before switching automatically to CPU fallback.",
            self.vram_budget_spin,
            add_divider=True,
        )

        self.gpu_util_spin = QSpinBox()
        self.gpu_util_spin.setRange(25, 98)
        self.gpu_util_spin.setSingleStep(5)
        self.gpu_util_spin.setSuffix(" %")
        self.gpu_util_spin.setValue(int(settings_dict.get("gpu_util_threshold_pct", 75)))
        self.gpu_util_spin.valueChanged.connect(self.gpu_util_threshold_changed.emit)
        sec_perf.add_row(
            "GPU Utilization Threshold",
            "Automatically switches to CPU fallback when system GPU load exceeds this threshold.",
            self.gpu_util_spin,
            add_divider=True,
        )

        self.cpu_threads_spin = QSpinBox()
        self.cpu_threads_spin.setRange(1, 32)
        self.cpu_threads_spin.setValue(int(settings_dict.get("max_cpu_threads", 4)))
        self.cpu_threads_spin.valueChanged.connect(self.max_cpu_threads_changed.emit)
        sec_perf.add_row(
            "CPU Thread Limit",
            "Caps Whisper and local LLM CPU threads so foreground applications stay responsive.",
            self.cpu_threads_spin,
            add_divider=True,
        )

        sec_pwr = _SettingsSection(
            "Battery & Power",
            "Preserve laptop battery life automatically when unplugged",
        )
        self.ai_battery_switch = AnimatedToggleSwitch(checked=bool(settings_dict.get("allow_ai_on_battery", False)))
        self.ai_battery_switch.toggled.connect(self.allow_ai_on_battery_toggled.emit)
        sec_pwr.add_row(
            "Allow AI Refinement on Battery",
            "Off by default to preserve battery life; falls back to Instant Dictation when unplugged.",
            self.ai_battery_switch,
            add_divider=True,
        )

        self.battery_thresh_spin = QSpinBox()
        self.battery_thresh_spin.setRange(5, 90)
        self.battery_thresh_spin.setSingleStep(5)
        self.battery_thresh_spin.setSuffix(" %")
        self.battery_thresh_spin.setValue(int(settings_dict.get("battery_threshold_pct", 25)))
        self.battery_thresh_spin.valueChanged.connect(self.battery_threshold_changed.emit)
        sec_pwr.add_row(
            "Low Battery AI Cutoff",
            "Automatically uses Instant Dictation at or below this battery percentage.",
            self.battery_thresh_spin,
            add_divider=True,
        )

        self.battery_saver_switch = AnimatedToggleSwitch(
            checked=bool(settings_dict.get("disable_llm_on_battery_saver", True))
        )
        self.battery_saver_switch.toggled.connect(self.disable_llm_on_battery_saver_toggled.emit)
        sec_pwr.add_row(
            "Disable Local LLM in Windows Battery Saver",
            "Skips local LLM refinement whenever Windows Battery Saver is active.",
            self.battery_saver_switch,
            add_divider=True,
        )

        self.cpu_battery_switch = AnimatedToggleSwitch(checked=bool(settings_dict.get("cpu_only_on_battery", False)))
        self.cpu_battery_switch.toggled.connect(self.cpu_only_on_battery_toggled.emit)
        sec_pwr.add_row(
            "CPU-Only Inference on Battery",
            "Keeps the dedicated NVIDIA GPU asleep while running on battery power.",
            self.cpu_battery_switch,
            add_divider=True,
        )
        self._tab_indices["performance"] = self._tabs.addWidget(_wrap_tab_page([sec_perf, sec_pwr]))

        # ------------------------------------------------------------------
        # Tab 4: Appearance
        # ------------------------------------------------------------------
        sec_app = _SettingsSection(
            "Appearance",
            "Visualizer animation style and floating desktop indicator",
        )
        style_items = [
            ("Waveform (Audio-style)", "Waveform"),
            ("Glowing Bars (Capsule)", "Glowing Bars"),
            ("Fluid Ribbon (Neon Wave)", "Fluid Ribbon"),
        ]
        self.style_selector = SegmentedStyleSelector(
            style_items,
            selected_value=settings_dict.get("animation_style", ANIMATION_STYLES[0]),
        )
        self.style_selector.selection_changed.connect(self.animation_style_changed.emit)
        sec_app.add_row(
            "Visualizer Animation Style",
            "Applies live to both the Voice Studio canvas and the floating indicator.",
            self.style_selector,
            add_divider=True,
        )

        overlay_ctrl = QWidget()
        ov_layout = QHBoxLayout(overlay_ctrl)
        ov_layout.setContentsMargins(0, 0, 0, 0)
        ov_layout.setSpacing(10)
        self.preview_btn = AnimatedButton("Preview Widget", variant="secondary", icon_name="eye")
        self.preview_btn.clicked.connect(self.preview_pill_requested.emit)
        self.overlay_switch = AnimatedToggleSwitch(checked=bool(settings_dict.get("show_overlay", True)))
        self.overlay_switch.toggled.connect(self.overlay_toggled.emit)
        ov_layout.addWidget(self.preview_btn)
        ov_layout.addWidget(self.overlay_switch)

        sec_app.add_row(
            "Floating Recording Widget",
            "Non-focus-stealing desktop indicator shown while speaking or transcribing.",
            overlay_ctrl,
            add_divider=True,
        )

        ov_style_line = QFrame()
        ov_style_line.setObjectName("Hairline")
        sec_app.add_widget(ov_style_line)

        ov_style_lbl = QLabel("Floating Widget Style")
        ov_style_lbl.setFont(ui_font(9.8, ov_style_lbl.font().Weight.Medium))
        sec_app.add_widget(ov_style_lbl)

        ov_style_sub = QLabel("Choose the floating widget layout and motion profile shown during voice input.")
        ov_style_sub.setObjectName("MutedText")
        ov_style_sub.setStyleSheet("font-size: 11.5px;")
        sec_app.add_widget(ov_style_sub)

        self.overlay_style_selector = FloatingWidgetStyleSelector(
            selected_value=settings_dict.get("overlay_style", OVERLAY_STYLES[0]),
        )
        self.overlay_style_selector.selection_changed.connect(self.overlay_style_changed.emit)
        sec_app.add_widget(self.overlay_style_selector)

        self.overlay_position_selector = SegmentedStyleSelector(
            list(OVERLAY_POSITIONS),
            selected_value=settings_dict.get("overlay_position", "bottom_center"),
        )
        self.overlay_position_selector.selection_changed.connect(self.overlay_position_changed.emit)
        sec_app.add_row(
            "Floating Widget Position",
            "Screen anchor used when displaying the active floating widget.",
            self.overlay_position_selector,
            add_divider=True,
        )

        self.theme_mode_selector = SegmentedStyleSelector(
            list(THEME_MODES),
            selected_value=settings_dict.get("theme_mode", "dark"),
        )
        self.theme_mode_selector.selection_changed.connect(self.theme_mode_changed.emit)
        sec_app.add_row(
            "Theme Mode",
            "Switch between Dark Mode and Light (White) Mode across windows, visualizers, and floating widgets.",
            self.theme_mode_selector,
            add_divider=True,
        )
        self._tab_indices["appearance"] = self._tabs.addWidget(_wrap_tab_page([sec_app]))

        # ------------------------------------------------------------------
        # Tab 5: Updates
        # ------------------------------------------------------------------
        sec_upd = _SettingsSection(
            "Updates",
            "Automatic release checks, staged installation, and rollback recovery",
        )
        self.auto_update_switch = AnimatedToggleSwitch(checked=bool(settings_dict.get("auto_update", True)))
        self.auto_update_switch.toggled.connect(self.auto_update_toggled.emit)
        sec_upd.add_row(
            "Automatically Check for Updates",
            "Checks GitHub silently on startup without interrupting active dictation.",
            self.auto_update_switch,
            add_divider=True,
        )

        upd_ctrl = QWidget()
        uc_layout = QHBoxLayout(upd_ctrl)
        uc_layout.setContentsMargins(0, 0, 0, 0)
        uc_layout.setSpacing(8)

        self.rollback_btn = AnimatedButton("Restore Previous", variant="danger")
        self.rollback_btn.setVisible(False)
        self.rollback_btn.setToolTip("Restore the previous application version backup")
        self.rollback_btn.clicked.connect(self.rollback_requested.emit)
        uc_layout.addWidget(self.rollback_btn)

        self.check_update_btn = AnimatedButton("Check for Updates", variant="secondary", icon_name="download")
        self.check_update_btn.clicked.connect(self.check_updates_requested.emit)
        uc_layout.addWidget(self.check_update_btn)

        self.update_action_btn = AnimatedButton("Update Now", variant="primary")
        self.update_action_btn.setVisible(False)
        self.update_action_btn.clicked.connect(self._on_update_action_clicked)
        uc_layout.addWidget(self.update_action_btn)

        ver_str = version_info.get("version", __version__)
        commit_str = str(version_info.get("commit", ""))[:7]
        ver_label = f"Installed: v{ver_str} ({commit_str})" if commit_str else f"Installed: v{ver_str}"
        self._update_row_desc = QLabel(ver_label)
        self._update_row_desc.setStyleSheet("color: #8E96AD; font-size: 11.5px;")

        line = QFrame()
        line.setObjectName("Hairline")
        sec_upd.add_widget(line)

        upd_row = QHBoxLayout()
        upd_row.setSpacing(16)
        upd_text = QVBoxLayout()
        upd_text.setSpacing(2)
        upd_title = QLabel("Application Version & Release Status")
        upd_title.setFont(ui_font(9.8, upd_title.font().Weight.Medium))
        upd_text.addWidget(upd_title)
        upd_text.addWidget(self._update_row_desc)
        self._update_detail_lbl = QLabel("")
        self._update_detail_lbl.setStyleSheet("color: #7D859C; font-size: 11.5px;")
        self._update_detail_lbl.setWordWrap(True)
        self._update_detail_lbl.setVisible(False)
        upd_text.addWidget(self._update_detail_lbl)
        upd_row.addLayout(upd_text, 1)
        upd_row.addWidget(upd_ctrl, 0, Qt.AlignmentFlag.AlignVCenter)
        sec_upd._layout.addLayout(upd_row)

        self._update_progress = QProgressBar()
        self._update_progress.setRange(0, 100)
        self._update_progress.setVisible(False)
        sec_upd.add_widget(self._update_progress)
        self._tab_indices["updates"] = self._tabs.addWidget(_wrap_tab_page([sec_upd]))

        outer.addWidget(self._tabs, 1)

    def _on_tab_selected(self, key: str) -> None:
        idx = self._tab_indices.get(key)
        if idx is not None:
            self._tabs.setCurrentIndex(idx)

    def _on_apply_recommended_clicked(self) -> None:
        self.vram_budget_spin.setValue(3584)
        self.gpu_util_spin.setValue(75)
        self.cpu_threads_spin.setValue(4)
        self.idle_switch.setChecked(True)
        self.ai_battery_switch.setChecked(False)
        self.battery_thresh_spin.setValue(25)
        self.battery_saver_switch.setChecked(True)
        self.cpu_battery_switch.setChecked(False)
        self.recommended_performance_requested.emit()

    def _on_language_changed(self, _idx: int) -> None:
        code = self.lang_combo.currentData()
        if code:
            self.language_changed.emit(str(code))

    def _on_update_action_clicked(self) -> None:
        if self._update_action_mode == "install":
            self.apply_update_requested.emit()
        elif self._update_action_mode == "restart":
            self.restart_app_requested.emit()

    def set_model_status(self, text: str, tone: str = "muted") -> None:
        cols = {
            "success": Palette.STATE_READY,
            "warning": Palette.STATE_LOADING,
            "error": Palette.STATE_ERROR,
            "muted": Palette.TEXT_SECONDARY,
        }
        self._model_status_lbl.setText(text)
        self._model_status_lbl.setStyleSheet(f"color: {cols.get(tone, Palette.TEXT_SECONDARY)}; font-size: 11.5px;")

    def set_model_download_progress(self, visible: bool, pct: int = 0) -> None:
        self._model_progress.setVisible(visible)
        if visible:
            self._model_progress.setValue(max(0, min(100, pct)))

    def set_reload_enabled(self, enabled: bool) -> None:
        self.reload_btn.setEnabled(enabled)

    def set_operating_mode(self, mode: str) -> None:
        idx = self.mode_combo.findData(mode)
        if idx >= 0:
            self.mode_combo.blockSignals(True)
            self.mode_combo.setCurrentIndex(idx)
            self.mode_combo.blockSignals(False)

    def set_theme_mode(self, theme_mode: str) -> None:
        self.theme_mode_selector.set_selected(theme_mode, emit=False)
        self._update_row_desc.setStyleSheet(f"color: {Palette.TEXT_SECONDARY}; font-size: 11.5px;")
        self._update_detail_lbl.setStyleSheet(f"color: {Palette.TEXT_MUTED}; font-size: 11.5px;")
        self.update()

    def set_llm_status(self, text: str, tone: str = "muted") -> None:
        cols = {
            "success": Palette.STATE_READY,
            "warning": Palette.STATE_LOADING,
            "error": Palette.STATE_ERROR,
            "muted": Palette.TEXT_SECONDARY,
        }
        self._llm_status_lbl.setText(text)
        self._llm_status_lbl.setStyleSheet(f"color: {cols.get(tone, Palette.TEXT_SECONDARY)}; font-size: 11.5px;")

    def set_llm_download_progress(self, visible: bool, pct: int = 0) -> None:
        self._llm_progress.setVisible(visible)
        if visible:
            self._llm_progress.setValue(max(0, min(100, pct)))
        self.llm_download_btn.setVisible(not visible)
        self.llm_cancel_btn.setVisible(visible)
        self.llm_remove_btn.setEnabled(not visible)
        self.llm_model_combo.setEnabled(not visible)
        self.backend_combo.setEnabled(not visible)

    def set_update_checking(self, checking: bool) -> None:
        self.check_update_btn.setEnabled(not checking)
        if checking:
            self._update_row_desc.setText("Checking GitHub for new releases...")

    def set_update_state(
        self,
        status_text: str,
        detail_text: str = "",
        action_mode: str = "none",
        progress_visible: bool = False,
        progress_pct: int = 0,
        tone: str = "muted",
        rollback_available: bool = False,
    ) -> None:
        cols = {
            "success": Palette.STATE_READY,
            "accent": Palette.ACCENT_LAVENDER,
            "warning": Palette.STATE_LOADING,
            "error": Palette.STATE_ERROR,
            "muted": Palette.TEXT_SECONDARY,
        }
        self._update_row_desc.setText(status_text)
        self._update_row_desc.setStyleSheet(f"color: {cols.get(tone, Palette.TEXT_SECONDARY)}; font-size: 11.5px;")

        self._update_detail_lbl.setText(detail_text)
        self._update_detail_lbl.setVisible(bool(detail_text))

        self._update_action_mode = action_mode
        if action_mode == "install":
            self.update_action_btn.setText("Update Now")
            self.update_action_btn.setVisible(True)
            self.update_action_btn.setEnabled(True)
            self.check_update_btn.setEnabled(True)
        elif action_mode == "restart":
            self.update_action_btn.setText("Restart Now")
            self.update_action_btn.setVisible(True)
            self.update_action_btn.setEnabled(True)
            self.check_update_btn.setEnabled(True)
        else:
            self.update_action_btn.setVisible(False)
            self.check_update_btn.setEnabled(not progress_visible)

        self._update_progress.setVisible(progress_visible)
        if progress_visible:
            if progress_pct < 0:
                self._update_progress.setRange(0, 0)
            else:
                self._update_progress.setRange(0, 100)
                self._update_progress.setValue(progress_pct)

        self.rollback_btn.setVisible(rollback_available and not progress_visible)
