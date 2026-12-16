"""Multi-step desktop onboarding wizard for Rorishper hardware, shortcuts, models, widgets, and theme."""

from __future__ import annotations

import logging

from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from rorishper.config.settings import nice_key, sort_hotkey_tokens
from rorishper.constants import (
    OPERATING_MODES,
    THEME_MODES,
    TRIGGER_MODES,
    WHISPER_MODELS,
)
from rorishper.platform.win32 import apply_dark_rounded_window
from rorishper.services.audio_service import AudioCaptureService
from rorishper.services.hotkey_service import HotkeyService
from rorishper.ui.styles.theme import Palette, load_brand_pixmap, ui_font
from rorishper.ui.widgets.animated_controls import (
    AnimatedButton,
    AnimatedToggleSwitch,
    FloatingWidgetStyleSelector,
    SegmentedStyleSelector,
    ShortcutKeycapButton,
    StyledComboBox,
)
from rorishper.ui.widgets.section_card import make_badge_label

_MODEL_DESCRIPTIONS: dict[str, tuple[str, str]] = {
    "tiny": (
        "tiny · Fastest (~75 MB)",
        "Ultra-lightweight for older CPUs; basic accuracy.",
    ),
    "base": (
        "base · Quick (~145 MB)",
        "Very fast on CPU; good for simple English dictation.",
    ),
    "small": (
        "small · Balanced CPU (~465 MB)",
        "Best lightweight choice when running on CPU only.",
    ),
    "medium": (
        "medium · High Accuracy (~1.5 GB)",
        "Strong English & Hindi accuracy; slower on CPU.",
    ),
    "large-v3-turbo": (
        "large-v3-turbo · Best Overall (~1.6 GB)",
        "Fastest high-accuracy multilingual model. Recommended for NVIDIA GPU.",
    ),
    "large-v3": (
        "large-v3 · Maximum Accuracy (~3.1 GB)",
        "Highest accuracy for complex speech; requires 4+ GB VRAM.",
    ),
}

_HOTKEY_PRESETS: tuple[tuple[str, list[str]], ...] = (
    ("Alt + Shift", ["alt", "shift"]),
    ("Ctrl + Space", ["ctrl", "space"]),
    ("Ctrl + Shift", ["ctrl", "shift"]),
)


class FirstRunSetupDialog(QDialog):
    """5-step skippable onboarding wizard for hardware, shortcuts, models, widgets, and theme."""

    def __init__(
        self,
        initial_hotkey: list[str],
        cuda_available: bool,
        hotkey_service: HotkeyService | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._hotkey_service = hotkey_service
        self._cuda_available = cuda_available

        self._selected_hotkey: list[str] = list(initial_hotkey or ["alt", "shift"])
        self._selected_trigger: str = "push_to_talk"
        self._selected_mic: int | None = None
        self._selected_model: str = "large-v3-turbo" if cuda_available else "small"
        self._selected_mode: str = "smart"
        self._selected_overlay: bool = True
        self._selected_overlay_style: str = "Aurora Pill"
        self._selected_theme: str = "dark"

        self._devices: list[dict] = []
        try:
            self._devices = AudioCaptureService.list_input_devices()
        except Exception:
            self._devices = []

        self.setWindowTitle("Welcome to Rorishper")
        self.setModal(True)
        self.setFixedWidth(610)
        self.setMinimumHeight(460)
        self.setStyleSheet(
            f"background-color: {Palette.BG_BASE}; color: {Palette.TEXT_PRIMARY};"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(14)

        # Top Brand + Step Indicator
        hdr = QHBoxLayout()
        hdr.setSpacing(12)
        logo = QLabel()
        pix = load_brand_pixmap(42)
        if pix is not None:
            logo.setPixmap(pix)
        logo.setFixedSize(42, 42)
        hdr.addWidget(logo)

        hcol = QVBoxLayout()
        hcol.setSpacing(2)
        title = QLabel("Welcome to Rorishper")
        title.setFont(ui_font(14.5, title.font().Weight.DemiBold))
        self._step_sub = QLabel("Step 1 of 5 · Hardware & Audio Check")
        self._step_sub.setStyleSheet(
            f"color: {Palette.TEXT_SECONDARY}; font-size: 12px;"
        )
        hcol.addWidget(title)
        hcol.addWidget(self._step_sub)
        hdr.addLayout(hcol, 1)

        self._step_pills: list[QLabel] = []
        for idx in range(5):
            pill = QLabel()
            pill.setFixedSize(22, 5)
            hdr.addWidget(pill)
            self._step_pills.append(pill)
        root.addLayout(hdr)

        # Multi-step Stack
        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_step_welcome())
        self._stack.addWidget(self._build_step_input())
        self._stack.addWidget(self._build_step_models())
        self._stack.addWidget(self._build_step_widgets())
        self._stack.addWidget(self._build_step_summary())
        root.addWidget(self._stack, 1)

        # Footer Navigation
        footer = QHBoxLayout()
        footer.setSpacing(10)
        skip_btn = AnimatedButton("Skip Setup", variant="ghost")
        skip_btn.clicked.connect(self.reject)
        footer.addWidget(skip_btn)
        footer.addStretch()

        self._back_btn = AnimatedButton(
            "Back", variant="secondary", icon_name="chevron_left"
        )
        self._back_btn.clicked.connect(self._go_back)
        footer.addWidget(self._back_btn)

        self._next_btn = AnimatedButton(
            "Continue", variant="primary", icon_name="chevron_right"
        )
        self._next_btn.setMinimumHeight(35)
        self._next_btn.clicked.connect(self._go_next)
        footer.addWidget(self._next_btn)
        root.addLayout(footer)

        if self._hotkey_service is not None:
            self._hotkey_service.capture_completed.connect(self._on_capture_completed)
            self._hotkey_service.capture_cancelled.connect(self._on_capture_cancelled)

        self._update_step_chrome()

    @staticmethod
    def _make_card() -> QFrame:
        card = QFrame()
        card.setObjectName("SettingsSection")
        card.setStyleSheet(
            f"#SettingsSection {{ background-color: {Palette.BG_SURFACE}; "
            f"border: 1px solid {Palette.BORDER_SUBTLE}; border-radius: {Palette.RADIUS_MD}px; }}"
        )
        return card

    def _build_step_welcome(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 4, 0, 4)
        lay.setSpacing(12)

        intro = self._make_card()
        il = QVBoxLayout(intro)
        il.setContentsMargins(18, 16, 18, 16)
        il.setSpacing(8)
        h = QLabel("Private, local-first voice typing for Windows")
        h.setFont(ui_font(12.0, h.font().Weight.DemiBold))
        p = QLabel(
            "Rorishper runs Faster-Whisper speech recognition and local AI refinement directly on your PC. "
            "No audio leaves your machine, and no external Ollama server is required."
        )
        p.setStyleSheet(f"color: {Palette.TEXT_SECONDARY}; font-size: 12px;")
        p.setWordWrap(True)
        il.addWidget(h)
        il.addWidget(p)
        lay.addWidget(intro)

        hw = self._make_card()
        hl = QVBoxLayout(hw)
        hl.setContentsMargins(18, 14, 18, 14)
        hl.setSpacing(10)
        lbl = QLabel("DETECTED HARDWARE")
        lbl.setObjectName("SectionMicroLabel")
        hl.addWidget(lbl)

        gpu_row = QHBoxLayout()
        gpu_txt = QLabel(
            "NVIDIA CUDA GPU detected — FP16 acceleration enabled"
            if self._cuda_available
            else "No CUDA GPU detected — optimized CPU (INT8) fallback will be used"
        )
        gpu_txt.setWordWrap(True)
        gpu_badge = make_badge_label(
            "CUDA Ready" if self._cuda_available else "CPU Mode",
            color=Palette.STATE_READY
            if self._cuda_available
            else Palette.STATE_LOADING,
        )
        gpu_row.addWidget(gpu_txt, 1)
        gpu_row.addWidget(gpu_badge)
        hl.addLayout(gpu_row)

        mic_row = QHBoxLayout()
        mic_count = len(self._devices)
        mic_txt = QLabel(
            f"{mic_count} microphone input device{'s' if mic_count != 1 else ''} detected"
            if mic_count > 0
            else "No input microphone detected yet (check Windows privacy settings if needed)"
        )
        mic_txt.setWordWrap(True)
        mic_badge = make_badge_label(
            "Mic Ready" if mic_count > 0 else "Check Mic",
            color=Palette.STATE_READY if mic_count > 0 else Palette.STATE_LOADING,
        )
        mic_row.addWidget(mic_txt, 1)
        mic_row.addWidget(mic_badge)
        hl.addLayout(mic_row)
        lay.addWidget(hw)
        lay.addStretch()
        return page

    def _build_step_input(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 4, 0, 4)
        lay.setSpacing(12)

        sec_hk = self._make_card()
        hk_lay = QVBoxLayout(sec_hk)
        hk_lay.setContentsMargins(16, 14, 16, 14)
        hk_lay.setSpacing(10)

        lbl = QLabel("DICTATION SHORTCUT & TRIGGER")
        lbl.setObjectName("SectionMicroLabel")
        hk_lay.addWidget(lbl)

        self._trig_selector = SegmentedStyleSelector(
            list(TRIGGER_MODES), selected_value=self._selected_trigger
        )
        self._trig_selector.selection_changed.connect(self._on_trigger_changed)
        hk_lay.addWidget(self._trig_selector)

        hk_row = QHBoxLayout()
        hk_row.setSpacing(8)
        self._shortcut_btn = ShortcutKeycapButton(self._selected_hotkey)
        self._shortcut_btn.clicked.connect(self._begin_capture)
        hk_row.addWidget(self._shortcut_btn)
        hk_row.addStretch()
        for label, keys in _HOTKEY_PRESETS:
            btn = AnimatedButton(label, variant="secondary")
            btn.setFixedHeight(30)
            btn.clicked.connect(lambda _=False, k=keys: self._apply_hotkey_preset(k))
            hk_row.addWidget(btn)
        hk_lay.addLayout(hk_row)

        self._hk_hint = QLabel(
            "Click the keycaps to record your own shortcut, or pick a preset."
        )
        self._hk_hint.setStyleSheet(f"color: {Palette.TEXT_MUTED}; font-size: 11.5px;")
        hk_lay.addWidget(self._hk_hint)
        lay.addWidget(sec_hk)

        sec_mic = self._make_card()
        ml = QVBoxLayout(sec_mic)
        ml.setContentsMargins(16, 14, 16, 14)
        ml.setSpacing(8)
        m_lbl = QLabel("MICROPHONE INPUT")
        m_lbl.setObjectName("SectionMicroLabel")
        ml.addWidget(m_lbl)

        self._mic_combo = StyledComboBox()
        self._mic_combo.addItem("System Default Microphone", userData=None)
        for d in self._devices:
            self._mic_combo.addItem(
                str(d.get("name", "Microphone")), userData=d.get("index")
            )
        self._mic_combo.currentIndexChanged.connect(self._on_mic_changed)
        ml.addWidget(self._mic_combo)
        lay.addWidget(sec_mic)
        lay.addStretch()
        return page

    def _build_step_models(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 4, 0, 4)
        lay.setSpacing(12)

        sec_model = self._make_card()
        m_layout = QVBoxLayout(sec_model)
        m_layout.setContentsMargins(16, 14, 16, 14)
        m_layout.setSpacing(10)

        m_lbl = QLabel("SPEECH RECOGNITION MODEL (FASTER-WHISPER)")
        m_lbl.setObjectName("SectionMicroLabel")
        m_layout.addWidget(m_lbl)

        self._model_combo = StyledComboBox()
        for model_key in WHISPER_MODELS:
            label, _ = _MODEL_DESCRIPTIONS.get(model_key, (model_key, ""))
            self._model_combo.addItem(label, userData=model_key)
        idx = self._model_combo.findData(self._selected_model)
        if idx >= 0:
            self._model_combo.setCurrentIndex(idx)
        self._model_combo.currentIndexChanged.connect(self._on_model_changed)
        m_layout.addWidget(self._model_combo)

        self._model_desc = QLabel("")
        self._model_desc.setStyleSheet(
            f"color: {Palette.TEXT_SECONDARY}; font-size: 11.5px;"
        )
        self._model_desc.setWordWrap(True)
        m_layout.addWidget(self._model_desc)
        self._on_model_changed()
        lay.addWidget(sec_model)

        sec_mode = self._make_card()
        md_layout = QVBoxLayout(sec_mode)
        md_layout.setContentsMargins(16, 14, 16, 14)
        md_layout.setSpacing(10)

        md_lbl = QLabel("DICTATION MODE & LOCAL AI REFINEMENT")
        md_lbl.setObjectName("SectionMicroLabel")
        md_layout.addWidget(md_lbl)

        self._mode_selector = SegmentedStyleSelector(
            list(OPERATING_MODES), selected_value=self._selected_mode
        )
        self._mode_selector.selection_changed.connect(self._on_mode_changed)
        md_layout.addWidget(self._mode_selector)

        self._mode_desc = QLabel("")
        self._mode_desc.setStyleSheet(
            f"color: {Palette.TEXT_SECONDARY}; font-size: 11.5px;"
        )
        self._mode_desc.setWordWrap(True)
        md_layout.addWidget(self._mode_desc)
        self._on_mode_changed(self._selected_mode)
        lay.addWidget(sec_mode)
        lay.addStretch()
        return page

    def _build_step_widgets(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 4, 0, 4)
        lay.setSpacing(12)

        sec_w = self._make_card()
        wl = QVBoxLayout(sec_w)
        wl.setContentsMargins(16, 14, 16, 14)
        wl.setSpacing(10)

        top = QHBoxLayout()
        lbl = QLabel("FLOATING RECORDING WIDGET")
        lbl.setObjectName("SectionMicroLabel")
        top.addWidget(lbl)
        top.addStretch()
        self._ov_switch = AnimatedToggleSwitch(checked=True)
        self._ov_switch.toggled.connect(self._on_overlay_toggled)
        top.addWidget(self._ov_switch)
        wl.addLayout(top)

        self._style_selector = FloatingWidgetStyleSelector(
            selected_value=self._selected_overlay_style
        )
        self._style_selector.selection_changed.connect(self._on_overlay_style_changed)
        wl.addWidget(self._style_selector)
        lay.addWidget(sec_w)

        sec_t = self._make_card()
        tl = QVBoxLayout(sec_t)
        tl.setContentsMargins(16, 14, 16, 14)
        tl.setSpacing(10)
        t_lbl = QLabel("APPEARANCE THEME")
        t_lbl.setObjectName("SectionMicroLabel")
        tl.addWidget(t_lbl)
        self._theme_selector = SegmentedStyleSelector(
            list(THEME_MODES), selected_value=self._selected_theme
        )
        self._theme_selector.selection_changed.connect(self._on_theme_changed)
        tl.addWidget(self._theme_selector)
        lay.addWidget(sec_t)
        lay.addStretch()
        return page

    def _build_step_summary(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 4, 0, 4)
        lay.setSpacing(12)

        sec = self._make_card()
        sl = QVBoxLayout(sec)
        sl.setContentsMargins(18, 16, 18, 16)
        sl.setSpacing(10)

        hdr = QLabel("READY TO LAUNCH")
        hdr.setObjectName("SectionMicroLabel")
        sl.addWidget(hdr)

        self._summary_lbl = QLabel("")
        self._summary_lbl.setStyleSheet(
            f"color: {Palette.TEXT_PRIMARY}; font-size: 12.5px; line-height: 1.5;"
        )
        self._summary_lbl.setWordWrap(True)
        sl.addWidget(self._summary_lbl)

        note = QLabel(
            "You can adjust any of these settings or re-run this wizard anytime from About & Setup."
        )
        note.setStyleSheet(f"color: {Palette.TEXT_MUTED}; font-size: 11.5px;")
        note.setWordWrap(True)
        sl.addWidget(note)
        lay.addWidget(sec)
        lay.addStretch()
        return page

    def _refresh_summary(self) -> None:
        hk = " + ".join(nice_key(k) for k in self._selected_hotkey)
        trig = (
            "Toggle-to-Talk"
            if self._selected_trigger == "toggle_to_talk"
            else "Push-to-Talk"
        )
        mode = (
            "Smart Dictation (Local AI)"
            if self._selected_mode == "smart"
            else "Instant Dictation"
        )
        ov = self._selected_overlay_style if self._selected_overlay else "Disabled"
        self._summary_lbl.setText(
            f"• Shortcut:  {hk} ({trig})\n"
            f"• Speech Model:  {self._selected_model} ({'CUDA GPU' if self._cuda_available else 'CPU INT8'})\n"
            f"• Dictation Mode:  {mode}\n"
            f"• Floating Widget:  {ov}\n"
            f"• Theme:  {self._selected_theme.title()}"
        )

    def _update_step_chrome(self) -> None:
        idx = self._stack.currentIndex()
        titles = (
            "Step 1 of 5 · Hardware & Audio Check",
            "Step 2 of 5 · Shortcut & Microphone",
            "Step 3 of 5 · Speech & AI Models",
            "Step 4 of 5 · Floating Widget & Theme",
            "Step 5 of 5 · Configuration Summary",
        )
        self._step_sub.setText(titles[idx])
        for p_idx, pill in enumerate(self._step_pills):
            col = Palette.ACCENT_PRIMARY if p_idx <= idx else Palette.BORDER_CONTROL
            pill.setStyleSheet(f"background-color: {col}; border-radius: 2px;")

        self._back_btn.setVisible(idx > 0)
        if idx == 4:
            self._refresh_summary()
            self._next_btn.setText("Start Using Rorishper")
            self._next_btn.set_variant("primary", icon_name="check")
        else:
            self._next_btn.setText("Continue")
            self._next_btn.set_variant("primary", icon_name="chevron_right")

    def _go_back(self) -> None:
        idx = self._stack.currentIndex()
        if idx > 0:
            self._stack.setCurrentIndex(idx - 1)
            self._update_step_chrome()

    def _go_next(self) -> None:
        idx = self._stack.currentIndex()
        if idx < 4:
            self._stack.setCurrentIndex(idx + 1)
            self._update_step_chrome()
        else:
            self.accept()

    def _on_trigger_changed(self, trig: str) -> None:
        self._selected_trigger = trig

    def _on_mic_changed(self, _idx: int = 0) -> None:
        self._selected_mic = self._mic_combo.currentData()

    def _on_overlay_toggled(self, checked: bool) -> None:
        self._selected_overlay = checked
        self._style_selector.setEnabled(checked)

    def _on_overlay_style_changed(self, style: str) -> None:
        self._selected_overlay_style = style

    def _on_theme_changed(self, mode: str) -> None:
        self._selected_theme = mode

    def _apply_hotkey_preset(self, keys: list[str]) -> None:
        if self._hotkey_service is not None and self._hotkey_service.capturing:
            self._hotkey_service.cancel_capture()
        self._selected_hotkey = sort_hotkey_tokens(keys)
        self._shortcut_btn.set_capturing(False)
        self._shortcut_btn.set_hotkey(self._selected_hotkey)
        self._hk_hint.setText(
            "Shortcut updated · hold or toggle these keys to dictate."
        )

    def _begin_capture(self) -> None:
        if self._hotkey_service is None:
            return
        self._shortcut_btn.set_capturing(True)
        self._hk_hint.setText(
            "Press the shortcut keys together, then release · Esc cancels."
        )
        self._hotkey_service.begin_capture()

    def _on_capture_completed(self, keys: set[str]) -> None:
        self._selected_hotkey = sort_hotkey_tokens(keys)
        self._shortcut_btn.set_capturing(False)
        self._shortcut_btn.set_hotkey(self._selected_hotkey)
        self._hk_hint.setText("Custom shortcut saved.")

    def _on_capture_cancelled(self) -> None:
        self._shortcut_btn.set_capturing(False)
        self._hk_hint.setText(
            "Click the keycaps to record your own shortcut, or pick a preset."
        )

    def _on_model_changed(self, _idx: int = 0) -> None:
        model_key = str(self._model_combo.currentData() or "large-v3-turbo")
        self._selected_model = model_key
        _, desc = _MODEL_DESCRIPTIONS.get(model_key, ("", ""))
        self._model_desc.setText(desc)

    def _on_mode_changed(self, mode: str) -> None:
        self._selected_mode = mode
        if mode == "smart":
            self._mode_desc.setText(
                "Smart Dictation: cleans fillers, fixes self-corrections, and formats lists/emails locally."
            )
        else:
            self._mode_desc.setText(
                "Instant Dictation: fastest raw speech-to-text with zero AI post-processing."
            )

    def selected_choices(self) -> dict[str, object]:
        return {
            "hotkey": list(self._selected_hotkey),
            "trigger_mode": self._selected_trigger,
            "input_device_index": self._selected_mic,
            "model": self._selected_model,
            "operating_mode": self._selected_mode,
            "show_overlay": self._selected_overlay,
            "overlay_style": self._selected_overlay_style,
            "theme_mode": self._selected_theme,
        }

    def showEvent(self, event) -> None:
        super().showEvent(event)
        apply_dark_rounded_window(int(self.winId()), dark=(not Palette.is_light()))

    def done(self, result: int) -> None:
        if self._hotkey_service is not None:
            try:
                if self._hotkey_service.capturing:
                    self._hotkey_service.cancel_capture()
                self._hotkey_service.capture_completed.disconnect(
                    self._on_capture_completed
                )
                self._hotkey_service.capture_cancelled.disconnect(
                    self._on_capture_cancelled
                )
            except (RuntimeError, TypeError) as exc:
                logging.getLogger(__name__).debug(
                    "SetupDialog hotkey disconnect skipped: %s", exc
                )
        super().done(result)
