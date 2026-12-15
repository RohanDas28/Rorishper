"""Polished first-run setup wizard for choosing hotkey, Whisper model, and dictation mode."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from rorishper.config.settings import sort_hotkey_tokens
from rorishper.constants import OPERATING_MODES, WHISPER_MODELS
from rorishper.platform.win32 import apply_dark_rounded_window
from rorishper.services.hotkey_service import HotkeyService
from rorishper.ui.styles.theme import Palette, load_brand_pixmap, ui_font
from rorishper.ui.widgets.animated_controls import (
    AnimatedButton,
    SegmentedStyleSelector,
    ShortcutKeycapButton,
    StyledComboBox,
)

_MODEL_DESCRIPTIONS: dict[str, tuple[str, str]] = {
    "tiny": ("tiny · Fastest (~75 MB)", "Ultra-lightweight for older CPUs; basic accuracy."),
    "base": ("base · Quick (~145 MB)", "Very fast on CPU; good for simple English dictation."),
    "small": ("small · Balanced CPU (~465 MB)", "Best lightweight choice when running on CPU only."),
    "medium": ("medium · High Accuracy (~1.5 GB)", "Strong English & Hindi accuracy; slower on CPU."),
    "large-v3-turbo": ("large-v3-turbo · Best Overall (~1.6 GB)", "Fastest high-accuracy multilingual model. Recommended for NVIDIA GPU."),
    "large-v3": ("large-v3 · Maximum Accuracy (~3.1 GB)", "Highest accuracy for complex speech; requires 4+ GB VRAM."),
}

_HOTKEY_PRESETS: tuple[tuple[str, list[str]], ...] = (
    ("Alt + Shift", ["alt", "shift"]),
    ("Ctrl + Space", ["ctrl", "space"]),
    ("Ctrl + Shift", ["ctrl", "shift"]),
)


class FirstRunSetupDialog(QDialog):
    """Minimal, friendly first-run setup dialog for push-to-talk hotkey, model, and mode."""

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
        self._selected_model: str = "large-v3-turbo" if cuda_available else "small"
        self._selected_mode: str = "smart"

        self.setWindowTitle("Welcome to Rorishper")
        self.setModal(True)
        self.setFixedWidth(560)
        self.setStyleSheet(f"background-color: {Palette.BG_BASE}; color: {Palette.TEXT_PRIMARY};")

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(16)

        # Header
        hdr = QHBoxLayout()
        hdr.setSpacing(14)
        logo = QLabel()
        pix = load_brand_pixmap(46)
        if pix is not None:
            logo.setPixmap(pix)
        logo.setFixedSize(46, 46)
        hdr.addWidget(logo, 0, Qt.AlignmentFlag.AlignTop)

        hdr_text = QVBoxLayout()
        hdr_text.setSpacing(3)
        title = QLabel("Welcome to Rorishper")
        title.setFont(ui_font(15.0, title.font().Weight.DemiBold))
        sub = QLabel("Quick 10-second setup: pick your push-to-talk key and speech model.")
        sub.setStyleSheet(f"color: {Palette.TEXT_SECONDARY}; font-size: 12px;")
        sub.setWordWrap(True)
        hdr_text.addWidget(title)
        hdr_text.addWidget(sub)
        hdr.addLayout(hdr_text, 1)
        root.addLayout(hdr)

        # Card 1: Push-to-Talk Hotkey
        sec_hk = self._make_card()
        hk_layout = QVBoxLayout(sec_hk)
        hk_layout.setContentsMargins(16, 14, 16, 14)
        hk_layout.setSpacing(10)

        hk_hdr = QHBoxLayout()
        hk_lbl = QLabel("1. PUSH-TO-TALK SHORTCUT")
        hk_lbl.setObjectName("SectionMicroLabel")
        hk_hdr.addWidget(hk_lbl)
        hk_hdr.addStretch()
        hk_layout.addLayout(hk_hdr)

        hk_row = QHBoxLayout()
        hk_row.setSpacing(10)
        self._shortcut_btn = ShortcutKeycapButton()
        self._shortcut_btn.set_hotkey(self._selected_hotkey)
        self._shortcut_btn.setToolTip("Click to record any custom key combination")
        self._shortcut_btn.clicked.connect(self._begin_capture)
        hk_row.addWidget(self._shortcut_btn)
        hk_row.addStretch()

        for label, keys in _HOTKEY_PRESETS:
            btn = AnimatedButton(label, variant="secondary")
            btn.setFixedHeight(30)
            btn.clicked.connect(lambda _=False, k=keys: self._apply_hotkey_preset(k))
            hk_row.addWidget(btn)
        hk_layout.addLayout(hk_row)

        self._hk_hint = QLabel("Hold these keys to speak, release to transcribe · or click the keycaps to record your own.")
        self._hk_hint.setStyleSheet(f"color: {Palette.TEXT_MUTED}; font-size: 11.5px;")
        self._hk_hint.setWordWrap(True)
        hk_layout.addWidget(self._hk_hint)
        root.addWidget(sec_hk)

        # Card 2: Whisper Model
        sec_model = self._make_card()
        m_layout = QVBoxLayout(sec_model)
        m_layout.setContentsMargins(16, 14, 16, 14)
        m_layout.setSpacing(10)

        m_hdr = QHBoxLayout()
        m_lbl = QLabel("2. SPEECH RECOGNITION MODEL")
        m_lbl.setObjectName("SectionMicroLabel")
        m_hdr.addWidget(m_lbl)
        m_hdr.addStretch()

        hw_badge = QLabel("NVIDIA CUDA Detected" if cuda_available else "CPU Mode")
        badge_col = Palette.STATE_READY if cuda_available else Palette.STATE_LOADING
        hw_badge.setStyleSheet(
            f"background-color: {Palette.BG_CONTROL}; color: {badge_col}; "
            f"border: 1px solid {Palette.BORDER_CONTROL}; border-radius: 6px; "
            "padding: 2px 8px; font-size: 10.5px; font-weight: 600;"
        )
        m_hdr.addWidget(hw_badge)
        m_layout.addLayout(m_hdr)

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
        self._model_desc.setStyleSheet(f"color: {Palette.TEXT_SECONDARY}; font-size: 11.5px;")
        self._model_desc.setWordWrap(True)
        m_layout.addWidget(self._model_desc)
        self._on_model_changed()
        root.addWidget(sec_model)

        # Card 3: Dictation Mode
        sec_mode = self._make_card()
        md_layout = QVBoxLayout(sec_mode)
        md_layout.setContentsMargins(16, 14, 16, 14)
        md_layout.setSpacing(10)

        md_lbl = QLabel("3. DICTATION MODE")
        md_lbl.setObjectName("SectionMicroLabel")
        md_layout.addWidget(md_lbl)

        self._mode_selector = SegmentedStyleSelector(list(OPERATING_MODES), selected_value=self._selected_mode)
        self._mode_selector.selection_changed.connect(self._on_mode_changed)
        md_layout.addWidget(self._mode_selector)

        self._mode_desc = QLabel("")
        self._mode_desc.setStyleSheet(f"color: {Palette.TEXT_SECONDARY}; font-size: 11.5px;")
        self._mode_desc.setWordWrap(True)
        md_layout.addWidget(self._mode_desc)
        self._on_mode_changed(self._selected_mode)
        root.addWidget(sec_mode)

        # Footer
        footer = QHBoxLayout()
        footer.setSpacing(10)
        skip_btn = AnimatedButton("Skip (Use Defaults)", variant="ghost")
        skip_btn.clicked.connect(self.reject)
        footer.addWidget(skip_btn)
        footer.addStretch()

        start_btn = AnimatedButton("Start Using Rorishper", variant="primary", icon_name="check")
        start_btn.setMinimumHeight(36)
        start_btn.clicked.connect(self.accept)
        footer.addWidget(start_btn)
        root.addLayout(footer)

        if self._hotkey_service is not None:
            self._hotkey_service.capture_completed.connect(self._on_capture_completed)
            self._hotkey_service.capture_cancelled.connect(self._on_capture_cancelled)

    @staticmethod
    def _make_card() -> QFrame:
        card = QFrame()
        card.setObjectName("SettingsSection")
        card.setStyleSheet(
            f"#SettingsSection {{ background-color: {Palette.BG_SURFACE}; "
            f"border: 1px solid {Palette.BORDER_SUBTLE}; border-radius: 12px; }}"
        )
        return card

    def _apply_hotkey_preset(self, keys: list[str]) -> None:
        if self._hotkey_service is not None and self._hotkey_service.capturing:
            self._hotkey_service.cancel_capture()
        self._selected_hotkey = sort_hotkey_tokens(keys)
        self._shortcut_btn.set_capturing(False)
        self._shortcut_btn.set_hotkey(self._selected_hotkey)
        self._hk_hint.setText("Hold these keys to speak, release to transcribe · or click the keycaps to record your own.")

    def _begin_capture(self) -> None:
        if self._hotkey_service is None:
            return
        self._shortcut_btn.set_capturing(True)
        self._hk_hint.setText("Press the shortcut keys together, then release · Esc cancels.")
        self._hotkey_service.begin_capture()

    def _on_capture_completed(self, keys: set[str]) -> None:
        self._selected_hotkey = sort_hotkey_tokens(keys)
        self._shortcut_btn.set_capturing(False)
        self._shortcut_btn.set_hotkey(self._selected_hotkey)
        self._hk_hint.setText("Custom shortcut saved · hold these keys to speak.")

    def _on_capture_cancelled(self) -> None:
        self._shortcut_btn.set_capturing(False)
        self._hk_hint.setText("Hold these keys to speak, release to transcribe · or click the keycaps to record your own.")

    def _on_model_changed(self, _idx: int = 0) -> None:
        model_key = str(self._model_combo.currentData() or "large-v3-turbo")
        self._selected_model = model_key
        _, desc = _MODEL_DESCRIPTIONS.get(model_key, ("", ""))
        self._model_desc.setText(desc)

    def _on_mode_changed(self, mode: str) -> None:
        self._selected_mode = mode
        if mode == "smart":
            self._mode_desc.setText("Smart Dictation: cleans fillers, fixes self-corrections, and formats lists/emails locally.")
        else:
            self._mode_desc.setText("Instant Dictation: fastest raw speech-to-text with zero AI post-processing.")

    def selected_choices(self) -> dict[str, object]:
        return {
            "hotkey": list(self._selected_hotkey),
            "model": self._selected_model,
            "operating_mode": self._selected_mode,
        }

    def showEvent(self, event) -> None:
        super().showEvent(event)
        apply_dark_rounded_window(int(self.winId()), dark=(not Palette.is_light()))

    def done(self, result: int) -> None:
        if self._hotkey_service is not None:
            try:
                if self._hotkey_service.capturing:
                    self._hotkey_service.cancel_capture()
                self._hotkey_service.capture_completed.disconnect(self._on_capture_completed)
                self._hotkey_service.capture_cancelled.disconnect(self._on_capture_cancelled)
            except Exception:
                pass
        super().done(result)
