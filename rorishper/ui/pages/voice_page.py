"""Voice & Dictation configuration page: streamlined shortcut, mic, speech model, and collapsible advanced options."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from rorishper.constants import LANGUAGE_OPTIONS, TRIGGER_MODES
from rorishper.ui.styles.theme import Palette
from rorishper.ui.widgets.animated_controls import (
    AnimatedButton,
    AnimatedToggleSwitch,
    SegmentedStyleSelector,
    ShortcutKeycapButton,
    StyledComboBox,
)
from rorishper.ui.widgets.section_card import (
    CollapsibleSection,
    SectionCard,
    wrap_scroll_page,
)


class VoicePage(QWidget):
    """Dedicated settings page for triggers, shortcuts, microphone input, Whisper, and pasting."""

    trigger_mode_changed = Signal(str)
    hold_delay_changed = Signal(int)
    shortcut_capture_requested = Signal()
    shortcut_reset_requested = Signal()
    input_device_changed = Signal(object)  # int | None
    refresh_devices_requested = Signal()
    model_changed = Signal(str)
    reload_model_requested = Signal()
    language_changed = Signal(str)
    auto_punctuation_toggled = Signal(bool)
    live_preview_toggled = Signal(bool)
    paste_toggled = Signal(bool)

    def __init__(
        self, models: list[str], settings_dict: dict, parent: QWidget | None = None
    ):
        super().__init__(parent)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 18, 12, 16)
        outer.setSpacing(12)

        hdr = QVBoxLayout()
        hdr.setSpacing(2)
        title = QLabel("Voice & Dictation")
        title.setObjectName("PageTitle")
        sub = QLabel(
            "Set your dictation shortcut, microphone, speech model, and auto-paste"
        )
        sub.setObjectName("PageSubtitle")
        hdr.addWidget(title)
        hdr.addWidget(sub)
        outer.addLayout(hdr)

        sec_trig = self._build_activation_section(settings_dict)
        sec_whisper = self._build_speech_section(models, settings_dict)
        self._sec_advanced = self._build_advanced_section(settings_dict)

        outer.addWidget(
            wrap_scroll_page([sec_trig, sec_whisper, self._sec_advanced]), 1
        )

    def _build_activation_section(self, settings_dict: dict) -> SectionCard:
        sec = SectionCard(
            "Activation & Shortcut", "Choose how you start and stop voice dictation"
        )
        self.trigger_selector = SegmentedStyleSelector(
            list(TRIGGER_MODES),
            selected_value=str(settings_dict.get("trigger_mode", "push_to_talk")),
        )
        self.trigger_selector.selection_changed.connect(self.trigger_mode_changed.emit)
        sec.add_row(
            "Trigger Behavior",
            "Push-to-Talk records while keys are held; Toggle-to-Talk starts and stops on press.",
            self.trigger_selector,
            add_divider=True,
        )

        hotkey_ctrl = QWidget()
        hk_lay = QHBoxLayout(hotkey_ctrl)
        hk_lay.setContentsMargins(0, 0, 0, 0)
        hk_lay.setSpacing(8)
        self.shortcut_btn = ShortcutKeycapButton(settings_dict.get("hotkey"))
        self.shortcut_btn.clicked.connect(self.shortcut_capture_requested.emit)
        hk_lay.addWidget(self.shortcut_btn)
        self.reset_hotkey_btn = AnimatedButton("Reset", variant="ghost")
        self.reset_hotkey_btn.clicked.connect(self.shortcut_reset_requested.emit)
        hk_lay.addWidget(self.reset_hotkey_btn)
        sec.add_row(
            "Global Dictation Shortcut",
            "Click the keycaps to record a new shortcut. Works across all desktop apps.",
            hotkey_ctrl,
            add_divider=True,
        )
        return sec

    def _build_speech_section(
        self, models: list[str], settings_dict: dict
    ) -> SectionCard:
        sec = SectionCard(
            "Microphone & Speech Model",
            "Audio input device, local Whisper model, language, and pasting",
        )
        mic_ctrl = QWidget()
        mic_lay = QHBoxLayout(mic_ctrl)
        mic_lay.setContentsMargins(0, 0, 0, 0)
        mic_lay.setSpacing(8)
        self.mic_combo = StyledComboBox()
        self.mic_combo.setMinimumWidth(220)
        self.mic_combo.addItem("System Default Microphone", userData=None)
        self.mic_combo.currentIndexChanged.connect(self._on_mic_changed)
        mic_lay.addWidget(self.mic_combo)
        self.refresh_mic_btn = AnimatedButton(
            "", variant="secondary", icon_name="reload"
        )
        self.refresh_mic_btn.setFixedSize(32, 32)
        self.refresh_mic_btn.setToolTip("Refresh audio devices")
        self.refresh_mic_btn.clicked.connect(self.refresh_devices_requested.emit)
        mic_lay.addWidget(self.refresh_mic_btn)
        sec.add_row(
            "Input Device",
            "Falls back to System Default automatically if a headset is unplugged.",
            mic_ctrl,
            add_divider=True,
        )

        model_ctrl = QWidget()
        mc_lay = QHBoxLayout(model_ctrl)
        mc_lay.setContentsMargins(0, 0, 0, 0)
        mc_lay.setSpacing(8)
        self.model_combo = StyledComboBox()
        self.model_combo.setMinimumWidth(180)
        self.model_combo.addItems(models)
        cur_model = settings_dict.get("model", "large-v3-turbo")
        if cur_model not in models:
            self.model_combo.addItem(cur_model)
        self.model_combo.setCurrentText(cur_model)
        self.model_combo.currentTextChanged.connect(self.model_changed.emit)
        mc_lay.addWidget(self.model_combo)

        self.reload_btn = AnimatedButton(
            "Reload", variant="secondary", icon_name="reload"
        )
        self.reload_btn.clicked.connect(self.reload_model_requested.emit)
        mc_lay.addWidget(self.reload_btn)
        sec.add_row(
            "Whisper Model",
            "Larger models improve accuracy at higher GPU memory cost.",
            model_ctrl,
            add_divider=True,
        )

        self._model_status_lbl = QLabel("Active model status will appear here")
        self._model_status_lbl.setStyleSheet(
            f"color: {Palette.TEXT_SECONDARY}; font-size: 11.5px;"
        )
        sec.add_widget(self._model_status_lbl)

        self._model_progress = QProgressBar()
        self._model_progress.setRange(0, 100)
        self._model_progress.setVisible(False)
        sec.add_widget(self._model_progress)

        self.lang_combo = StyledComboBox()
        self.lang_combo.setMinimumWidth(200)
        for code, label in LANGUAGE_OPTIONS:
            self.lang_combo.addItem(label, userData=code)
        idx = self.lang_combo.findData(settings_dict.get("language", "auto"))
        self.lang_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.lang_combo.currentIndexChanged.connect(
            lambda: self.language_changed.emit(str(self.lang_combo.currentData()))
        )
        sec.add_row(
            "Language",
            "Auto detects English & Hindi together, or lock to a single language.",
            self.lang_combo,
            add_divider=True,
        )

        self.paste_switch = AnimatedToggleSwitch(
            checked=bool(settings_dict.get("paste", True))
        )
        self.paste_switch.toggled.connect(self.paste_toggled.emit)
        sec.add_row(
            "Auto-Paste Into Active App",
            "Pastes transcribed text into the focused window and restores your clipboard.",
            self.paste_switch,
            add_divider=True,
        )
        return sec

    def _build_advanced_section(self, settings_dict: dict) -> CollapsibleSection:
        sec = CollapsibleSection(
            "Advanced",
            "Hold delay, instant punctuation, and live interim preview",
            expanded=False,
        )
        self.hold_delay_spin = QSpinBox()
        self.hold_delay_spin.setRange(30, 600)
        self.hold_delay_spin.setSingleStep(15)
        self.hold_delay_spin.setSuffix(" ms")
        self.hold_delay_spin.setValue(int(settings_dict.get("hold_delay_ms", 150)))
        self.hold_delay_spin.valueChanged.connect(self.hold_delay_changed.emit)
        sec.add_row(
            "Push-to-Talk Hold Delay",
            "Minimum hold time before recording starts to avoid accidental taps.",
            self.hold_delay_spin,
            add_divider=False,
        )

        self.auto_punct_switch = AnimatedToggleSwitch(
            checked=bool(settings_dict.get("auto_punctuation", True))
        )
        self.auto_punct_switch.toggled.connect(self.auto_punctuation_toggled.emit)
        sec.add_row(
            "Automatic Punctuation",
            "Include Whisper punctuation in instant transcripts.",
            self.auto_punct_switch,
            add_divider=True,
        )

        self.live_preview_switch = AnimatedToggleSwitch(
            checked=bool(settings_dict.get("live_preview_refine", True))
        )
        self.live_preview_switch.toggled.connect(self.live_preview_toggled.emit)
        sec.add_row(
            "Live Interim Preview",
            "Shows provisional words during long dictations while the model is warm.",
            self.live_preview_switch,
            add_divider=True,
        )
        return sec

    def _on_mic_changed(self, _idx: int) -> None:
        self.input_device_changed.emit(self.mic_combo.currentData())

    def set_input_devices(
        self, devices: list[dict], selected_index: int | None
    ) -> None:
        self.mic_combo.blockSignals(True)
        try:
            self.mic_combo.clear()
            self.mic_combo.addItem("System Default Microphone", userData=None)
            for dev in devices:
                idx = dev.get("index")
                name = str(dev.get("name", f"Device {idx}"))
                self.mic_combo.addItem(name, userData=idx)
            target = self.mic_combo.findData(selected_index)
            self.mic_combo.setCurrentIndex(target if target >= 0 else 0)
        finally:
            self.mic_combo.blockSignals(False)

    def current_mic_label(self) -> str:
        txt = self.mic_combo.currentText().strip()
        return txt or "System Default Microphone"

    def set_model_status(self, text: str, tone: str = "muted") -> None:
        cols = {
            "success": Palette.STATE_READY,
            "warning": Palette.STATE_LOADING,
            "error": Palette.STATE_ERROR,
            "muted": Palette.TEXT_SECONDARY,
            "accent": Palette.ACCENT_PRIMARY,
        }
        self._model_status_lbl.setText(text)
        self._model_status_lbl.setStyleSheet(
            f"color: {cols.get(tone, Palette.TEXT_SECONDARY)}; font-size: 11.5px;"
        )

    def set_reload_enabled(self, enabled: bool) -> None:
        self.reload_btn.setEnabled(bool(enabled))
        self.model_combo.setEnabled(bool(enabled))

    def set_model_download_progress(self, visible: bool, pct: int = 0) -> None:
        self._model_progress.setVisible(visible)
        if visible:
            self._model_progress.setValue(max(0, min(100, pct)))
        self.reload_btn.setEnabled(not visible)
        self.model_combo.setEnabled(not visible)

    def refresh_theme(self) -> None:
        self.refresh_mic_btn.set_variant("secondary", icon_name="reload")
        self.reload_btn.set_variant("secondary", icon_name="reload")
        self._sec_advanced.refresh_theme()
        self.update()
