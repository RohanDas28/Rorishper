"""Categorized Settings page: Transcription, Recording, Appearance, Performance, Updates."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from rorishper import __version__
from rorishper.constants import ANIMATION_STYLES, LANGUAGE_OPTIONS, OVERLAY_POSITIONS, OVERLAY_STYLES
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
    """Subtle categorized settings container with header and horizontal hairline dividers."""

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
            s_lbl.setStyleSheet("color: #7D859C; font-size: 11.5px;")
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
            d_lbl.setStyleSheet("color: #7D859C; font-size: 11.5px;")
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


class SettingsPage(QWidget):
    """Structured preferences interface preserving all Rorishper settings and update controls."""

    model_changed = Signal(str)
    reload_model_requested = Signal()
    language_changed = Signal(str)
    shortcut_capture_requested = Signal()
    shortcut_reset_requested = Signal()
    paste_toggled = Signal(bool)
    animation_style_changed = Signal(str)
    overlay_style_changed = Signal(str)
    overlay_position_changed = Signal(str)
    overlay_toggled = Signal(bool)
    preview_pill_requested = Signal()
    idle_unload_toggled = Signal(bool)
    auto_update_toggled = Signal(bool)
    check_updates_requested = Signal()
    apply_update_requested = Signal()
    restart_app_requested = Signal()
    rollback_requested = Signal()

    def __init__(self, models: list[str], settings_dict: dict, version_info: dict, parent: QWidget | None = None):
        super().__init__(parent)
        self._update_action_mode = "none"  # "none" | "install" | "restart"

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 18, 16, 16)
        outer.setSpacing(12)

        hdr = QVBoxLayout()
        hdr.setSpacing(2)
        title = QLabel("Settings")
        title.setObjectName("PageTitle")
        sub = QLabel("Configure speech recognition, shortcuts, visual style, GPU memory, and updates")
        sub.setObjectName("PageSubtitle")
        hdr.addWidget(title)
        hdr.addWidget(sub)
        outer.addLayout(hdr)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 2, 10, 12)
        body_layout.setSpacing(14)

        # ------------------------------------------------------------------
        # 1. Transcription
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
        self.model_combo.setMinimumWidth(164)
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
            "Larger models improve accuracy (especially Hindi/English mix) at higher VRAM cost.",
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
        self.lang_combo.setMinimumWidth(196)
        for code, label in LANGUAGE_OPTIONS:
            self.lang_combo.addItem(label, userData=code)
        cur_lang = settings_dict.get("language", "auto")
        idx = self.lang_combo.findData(cur_lang)
        self.lang_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.lang_combo.currentIndexChanged.connect(self._on_language_changed)

        sec_trans.add_row(
            "Language Behavior",
            "Auto preserves simultaneous English & Hindi detection; or lock to a specific language.",
            self.lang_combo,
            add_divider=True,
        )
        body_layout.addWidget(sec_trans)

        # ------------------------------------------------------------------
        # 2. Recording
        # ------------------------------------------------------------------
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
            "Hold to capture audio from any app. Uses Windows hardware polling for zero-drop reliability.",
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
        body_layout.addWidget(sec_rec)

        # ------------------------------------------------------------------
        # 3. Appearance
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
        ov_style_sub.setStyleSheet("color: #7D859C; font-size: 11.5px;")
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
        body_layout.addWidget(sec_app)

        # ------------------------------------------------------------------
        # 4. Performance
        # ------------------------------------------------------------------
        sec_perf = _SettingsSection(
            "Performance",
            "Manage NVIDIA CUDA VRAM and compute lifecycle",
        )

        self.idle_switch = AnimatedToggleSwitch(checked=bool(settings_dict.get("idle_unload", True)))
        self.idle_switch.toggled.connect(self.idle_unload_toggled.emit)
        sec_perf.add_row(
            "Release GPU Memory After 5 Minutes Idle",
            "Frees VRAM automatically when inactive; wakes seamlessly on your next shortcut hold.",
            self.idle_switch,
            add_divider=True,
        )
        body_layout.addWidget(sec_perf)

        # ------------------------------------------------------------------
        # 5. Updates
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

        body_layout.addWidget(sec_upd)
        body_layout.addStretch()

        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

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

    def set_update_checking(self, checking: bool) -> None:
        self.check_update_btn.setEnabled(not checking)
        if checking:
            self._update_row_desc.setText("Checking GitHub for new releases…")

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
