"""Home workspace page: recording centerpiece, live audio visualizer, shortcut trigger, latest transcript, telemetry."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from rorishper.app.state_manager import STATE_LABELS
from rorishper.constants import OPERATING_MODES
from rorishper.ui.styles.theme import Palette, svg_icon, ui_font
from rorishper.ui.widgets.animated_controls import (
    AnimatedButton,
    SegmentedStyleSelector,
    ShortcutKeycapButton,
    StatusDot,
)
from rorishper.ui.widgets.audio_visualizer import AudioVisualizerWidget


class _AmbientStageFrame(QFrame):
    """Recording centerpiece with smooth ambient tint transitions across runtime states."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("AudioStage")
        self._current_color = QColor(Palette.STATE_LOADING)
        self._target_color = QColor(Palette.STATE_LOADING)
        self._start_color = QColor(Palette.STATE_LOADING)
        self._glow_strength = 0.08
        self._target_strength = 0.08
        self._start_strength = 0.08

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(260)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.valueChanged.connect(self._on_step)

    def transition_state(self, state: str) -> None:
        color_hex = Palette.STATE_COLORS.get(state, Palette.ACCENT_PRIMARY)
        strength_map = {
            "listening": 0.22,
            "transcribing": 0.18,
            "loading": 0.14,
            "waking": 0.14,
            "ready": 0.09,
            "sleeping": 0.03,
            "error": 0.15,
        }
        self._start_color = QColor(self._current_color)
        self._target_color = QColor(color_hex)
        self._start_strength = self._glow_strength
        self._target_strength = strength_map.get(state, 0.08)

        self._anim.stop()
        self._anim.start()

    def _on_step(self, value) -> None:
        t = float(value)
        self._current_color = QColor(
            round(self._start_color.red() + (self._target_color.red() - self._start_color.red()) * t),
            round(self._start_color.green() + (self._target_color.green() - self._start_color.green()) * t),
            round(self._start_color.blue() + (self._target_color.blue() - self._start_color.blue()) * t),
        )
        self._glow_strength = self._start_strength + (self._target_strength - self._start_strength) * t
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.75, 0.75, self.width() - 1.5, self.height() - 1.5)

        is_light = Palette.is_light()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#FFFFFF" if is_light else "#11151F"))
        painter.drawRoundedRect(rect, 18.0, 18.0)

        # Subtle radial ambient illumination centered behind visualizer
        cx = self.width() / 2.0
        cy = min(self.height() * 0.40, 110.0)
        radius = max(self.width(), self.height()) * 0.56
        grad = QRadialGradient(QPointF(cx, cy), radius)
        glow_col = QColor(self._current_color)
        glow_col.setAlpha(int(round(255 * self._glow_strength * (0.65 if is_light else 1.0))))
        mid_col = QColor(self._current_color)
        mid_col.setAlpha(int(round(255 * self._glow_strength * (0.16 if is_light else 0.25))))
        grad.setColorAt(0.0, glow_col)
        grad.setColorAt(0.55, mid_col)
        grad.setColorAt(1.0, QColor(255, 255, 255, 0) if is_light else QColor(17, 21, 31, 0))
        painter.setBrush(grad)
        painter.drawRoundedRect(rect, 18.0, 18.0)

        # Restrained border blending subtly with state color
        base_r, base_g, base_b = (224, 228, 240) if is_light else (30, 36, 54)
        border_col = QColor(
            max(0, min(255, round(base_r + (self._current_color.red() - base_r) * self._glow_strength * 1.4))),
            max(0, min(255, round(base_g + (self._current_color.green() - base_g) * self._glow_strength * 1.4))),
            max(0, min(255, round(base_b + (self._current_color.blue() - base_b) * self._glow_strength * 1.4))),
        )
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(border_col, 1.0))
        painter.drawRoundedRect(rect, 18.0, 18.0)
        painter.end()


class HomePage(QWidget):
    """Primary Rorishper studio workspace."""

    shortcut_capture_requested = Signal()
    reload_model_requested = Signal()
    preview_pill_requested = Signal()
    copy_transcript_requested = Signal()
    operating_mode_changed = Signal(str)
    theme_toggle_requested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._has_transcript = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 16)
        layout.setSpacing(14)

        # 1. Workspace Header & Live Status Strip
        hdr_row = QHBoxLayout()
        hdr_row.setSpacing(10)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_lbl = QLabel("Rorishper")
        title_lbl.setObjectName("PageTitle")
        title_col.addWidget(title_lbl)

        status_line = QHBoxLayout()
        status_line.setSpacing(7)
        self._status_dot = StatusDot()
        self._state_badge = QLabel("Loading Model")
        self._state_badge.setStyleSheet(
            "background-color: #181D2B; border: 1px solid #262E44; border-radius: 6px; "
            "padding: 2px 8px; font-size: 11px; font-weight: 600; color: #F0A842;"
        )
        self._status_msg = QLabel("Starting up…")
        self._status_msg.setStyleSheet("color: #9AA2B8; font-size: 12px;")
        self._status_msg.setWordWrap(True)
        status_line.addWidget(self._status_dot)
        status_line.addWidget(self._state_badge)
        status_line.addWidget(self._status_msg, 1)
        title_col.addLayout(status_line)
        hdr_row.addLayout(title_col, 1)

        self._theme_btn = AnimatedButton("", variant="secondary", icon_name="sun")
        self._theme_btn.setToolTip("Switch to Light Mode")
        self._theme_btn.setFixedSize(36, 36)
        self._theme_btn.clicked.connect(self.theme_toggle_requested.emit)
        hdr_row.addWidget(self._theme_btn, 0, Qt.AlignmentFlag.AlignTop)

        self._preview_btn = AnimatedButton("", variant="secondary", icon_name="eye")
        self._preview_btn.setToolTip("Preview floating recording widget")
        self._preview_btn.setFixedSize(36, 36)
        self._preview_btn.clicked.connect(self.preview_pill_requested.emit)
        hdr_row.addWidget(self._preview_btn, 0, Qt.AlignmentFlag.AlignTop)

        self._reload_btn = AnimatedButton("", variant="secondary", icon_name="reload")
        self._reload_btn.setToolTip("Reload active Whisper model")
        self._reload_btn.setFixedSize(36, 36)
        self._reload_btn.clicked.connect(self.reload_model_requested.emit)
        hdr_row.addWidget(self._reload_btn, 0, Qt.AlignmentFlag.AlignTop)

        layout.addLayout(hdr_row)

        self._download_progress = QProgressBar()
        self._download_progress.setRange(0, 100)
        self._download_progress.setVisible(False)
        layout.addWidget(self._download_progress)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(10)
        mode_lbl = QLabel("MODE")
        mode_lbl.setObjectName("SectionMicroLabel")
        mode_row.addWidget(mode_lbl)
        self.mode_selector = SegmentedStyleSelector(list(OPERATING_MODES), selected_value="instant")
        self.mode_selector.selection_changed.connect(self.operating_mode_changed.emit)
        mode_row.addWidget(self.mode_selector)
        mode_row.addStretch()
        layout.addLayout(mode_row)

        # 2. Recording Centerpiece Stage
        self._stage = _AmbientStageFrame()
        stage_layout = QVBoxLayout(self._stage)
        stage_layout.setContentsMargins(24, 20, 24, 20)
        stage_layout.setSpacing(10)

        self.visualizer = AudioVisualizerWidget(num_bars=19)
        self.visualizer.setMinimumHeight(112)
        self.visualizer.setMaximumHeight(140)
        stage_layout.addWidget(self.visualizer)

        self._headline = QLabel("Preparing Whisper engine…")
        self._headline.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._headline.setFont(ui_font(13.5, self._headline.font().Weight.DemiBold))
        stage_layout.addWidget(self._headline)

        self._subheadline = QLabel("Hold your push-to-talk shortcut, speak naturally, and release to transcribe.")
        self._subheadline.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._subheadline.setStyleSheet("color: #8E96AD; font-size: 12px;")
        self._subheadline.setWordWrap(True)
        stage_layout.addWidget(self._subheadline)

        shortcut_wrap = QHBoxLayout()
        shortcut_wrap.addStretch()
        self.shortcut_btn = ShortcutKeycapButton()
        self.shortcut_btn.setToolTip("Click to capture a new push-to-talk shortcut")
        self.shortcut_btn.clicked.connect(self.shortcut_capture_requested.emit)
        shortcut_wrap.addWidget(self.shortcut_btn)
        shortcut_wrap.addStretch()
        stage_layout.addSpacing(2)
        stage_layout.addLayout(shortcut_wrap)

        self._hint_lbl = QLabel("Click shortcut to rebind")
        self._hint_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._hint_lbl.setStyleSheet(f"color: {Palette.TEXT_MUTED}; font-size: 11px;")
        stage_layout.addWidget(self._hint_lbl)

        layout.addWidget(self._stage)

        # 3. Latest Transcript Surface
        transcript_box = QFrame()
        transcript_box.setObjectName("TranscriptSurface")
        transcript_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        tb_layout = QVBoxLayout(transcript_box)
        tb_layout.setContentsMargins(16, 12, 16, 14)
        tb_layout.setSpacing(8)

        tb_hdr = QHBoxLayout()
        tb_hdr.setSpacing(8)
        micro = QLabel("LATEST TRANSCRIPT")
        micro.setObjectName("SectionMicroLabel")
        tb_hdr.addWidget(micro)

        self._lang_pill = QLabel("")
        self._lang_pill.setStyleSheet(
            "background-color: #1B2032; color: #B48EF4; border: 1px solid #2A324D; "
            "border-radius: 5px; padding: 1px 7px; font-size: 10.5px; font-weight: 600;"
        )
        self._lang_pill.setVisible(False)
        tb_hdr.addWidget(self._lang_pill)

        self._count_lbl = QLabel("")
        self._count_lbl.setStyleSheet("color: #666E85; font-size: 11px;")
        tb_hdr.addWidget(self._count_lbl)
        tb_hdr.addStretch()

        self._copy_btn = AnimatedButton("Copy", variant="secondary", icon_name="copy")
        self._copy_btn.setFixedHeight(28)
        self._copy_btn.setEnabled(False)
        self._copy_btn.clicked.connect(self.copy_transcript_requested.emit)
        tb_hdr.addWidget(self._copy_btn)
        tb_layout.addLayout(tb_hdr)

        self._transcript_edit = QPlainTextEdit()
        self._transcript_edit.setObjectName("TranscriptEditor")
        self._transcript_edit.setReadOnly(True)
        self._transcript_edit.setPlaceholderText("Your transcription will appear here…")
        self._transcript_edit.setMinimumHeight(105)
        self._transcript_edit.setFont(ui_font(10.2))
        tb_layout.addWidget(self._transcript_edit, 1)

        layout.addWidget(transcript_box, 1)

        # 4. System Telemetry Strip
        telemetry = QFrame()
        telemetry.setObjectName("TelemetryBar")
        tel_layout = QHBoxLayout(telemetry)
        tel_layout.setContentsMargins(2, 10, 2, 0)
        tel_layout.setSpacing(18)

        self._chip_backend = self._make_telemetry_chip("cpu", "Model: loading…")
        self._chip_paste = self._make_telemetry_chip("keyboard", "Auto-paste: On")
        self._chip_vram = self._make_telemetry_chip("shield", "Idle unload: 5m")
        tel_layout.addWidget(self._chip_backend)
        tel_layout.addWidget(self._chip_paste)
        tel_layout.addWidget(self._chip_vram)
        tel_layout.addStretch()

        layout.addWidget(telemetry)

        self._copy_reset_timer = QTimer(self)
        self._copy_reset_timer.setSingleShot(True)
        self._copy_reset_timer.timeout.connect(self._reset_copy_button)

    @staticmethod
    def _make_telemetry_chip(icon_name: str, text: str) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        ic = QLabel()
        ic.setPixmap(svg_icon(icon_name, Palette.TEXT_MUTED, 14).pixmap(14, 14))
        lbl = QLabel(text)
        lbl.setStyleSheet("color: #7D859C; font-size: 11.5px;")
        h.addWidget(ic)
        h.addWidget(lbl)
        w._text_label = lbl  # type: ignore[attr-defined]
        return w

    def set_runtime_state(self, state: str) -> None:
        self.visualizer.set_state(state)
        self._stage.transition_state(state)

        color = Palette.STATE_COLORS.get(state, Palette.STATE_READY)
        pulse = state in ("listening", "transcribing", "loading", "waking")
        self._status_dot.set_state_color(color, pulse=pulse)

        label = STATE_LABELS.get(state, "Ready")
        self._state_badge.setText(label)
        self._state_badge.setStyleSheet(
            f"background-color: {Palette.BG_CONTROL}; border: 1px solid {Palette.BORDER_CONTROL}; border-radius: 6px; "
            f"padding: 2px 8px; font-size: 11px; font-weight: 600; color: {color};"
        )

        headlines = {
            "ready": ("Hold to speak, release to transcribe", "Voice typing is ready across any focused Windows application."),
            "initializing": ("Initializing AI engine…", "Preparing speech and refinement runtime."),
            "downloading": ("Downloading AI assets…", "Fetching verified model files in the background."),
            "listening": ("Listening to microphone…", "Release your shortcut keys when you finish speaking."),
            "transcribing": ("Transcribing speech locally…", "Running Faster-Whisper inference on your machine."),
            "refining": ("Refining speech with local AI…", "Cleaning fillers, self-corrections, and formatting."),
            "pasting": ("Inserting text…", "Pasting polished transcript into the active application."),
            "resource_constrained": ("GPU busy, protecting active apps", "Using low-impact CPU fallback so background GPU workloads stay smooth."),
            "cpu_fallback": ("Running on CPU fallback", "Operating with capped CPU threads."),
            "unloading": ("Releasing model memory...", "Freeing GPU VRAM cleanly."),
            "loading": ("Loading Whisper model...", "Preparing weights and compute backend."),
            "sleeping": ("Model sleeping to free memory", "Hold your shortcut anytime, and Rorishper wakes automatically."),
            "error": ("Engine attention required", "Check status message or reload the Whisper model."),
        }
        hl, sub = headlines.get(state, headlines["ready"])
        self._headline.setText(hl)
        self._subheadline.setText(sub)

    def set_status_message(self, message: str, tone: str = "muted") -> None:
        self._status_msg.setText(message)
        tone_colors = {
            "success": Palette.STATE_READY,
            "active": Palette.ACCENT_PRIMARY,
            "transcribing": Palette.ACCENT_LAVENDER,
            "warning": Palette.STATE_LOADING,
            "error": Palette.STATE_ERROR,
            "muted": Palette.TEXT_SECONDARY,
        }
        self._status_msg.setStyleSheet(f"color: {tone_colors.get(tone, Palette.TEXT_SECONDARY)}; font-size: 12px;")

    def set_operating_mode(self, mode: str) -> None:
        self.mode_selector.set_selected(mode)

    def refresh_theme(self, theme_mode: str) -> None:
        is_light = str(theme_mode).strip().lower() == "light"
        self._theme_btn.set_variant("secondary", icon_name="moon" if is_light else "sun")
        self._theme_btn.setToolTip("Switch to Dark Mode" if is_light else "Switch to Light Mode")
        self._preview_btn.set_variant("secondary", icon_name="eye")
        self._reload_btn.set_variant("secondary", icon_name="reload")
        self._subheadline.setStyleSheet(f"color: {Palette.TEXT_SECONDARY}; font-size: 12px;")
        self._hint_lbl.setStyleSheet(f"color: {Palette.TEXT_MUTED}; font-size: 11px;")
        self._count_lbl.setStyleSheet(f"color: {Palette.TEXT_MUTED}; font-size: 11px;")
        self._lang_pill.setStyleSheet(
            f"background-color: {Palette.BG_CONTROL}; color: {Palette.ACCENT_PRIMARY}; "
            f"border: 1px solid {Palette.BORDER_CONTROL}; border-radius: 5px; padding: 1px 7px; font-size: 10.5px; font-weight: 600;"
        )
        for chip in (self._chip_backend, self._chip_paste, self._chip_vram):
            chip._text_label.setStyleSheet(f"color: {Palette.TEXT_SECONDARY}; font-size: 11.5px;")  # type: ignore[attr-defined]
        self.update()

    def set_download_progress(self, visible: bool, pct: int = 0) -> None:
        self._download_progress.setVisible(visible)
        if visible:
            self._download_progress.setValue(max(0, min(100, pct)))

    def set_live_preview(self, committed: str, provisional: str) -> None:
        combined = " ".join(part for part in (committed.strip(), provisional.strip()) if part)
        if combined:
            self._transcript_edit.setPlainText(combined)
            self._lang_pill.setText("Live Preview")
            self._lang_pill.setVisible(True)
            words = len(combined.split())
            self._count_lbl.setText(f"{words} word{'s' if words != 1 else ''} · provisional")

    def set_transcript(self, text: str, detected_language: str = "") -> None:
        self._transcript_edit.setPlainText(text)
        self._has_transcript = bool(text.strip())
        self._copy_btn.setEnabled(self._has_transcript)
        if detected_language:
            self._lang_pill.setText(detected_language)
            self._lang_pill.setVisible(True)
        else:
            self._lang_pill.setVisible(False)
        if self._has_transcript:
            words = len(text.split())
            self._count_lbl.setText(f"{words} word{'s' if words != 1 else ''} · {len(text)} chars")
        else:
            self._count_lbl.setText("")

    def show_copied_feedback(self) -> None:
        self._copy_btn.setText("Copied")
        self._copy_btn.set_variant("secondary", icon_name="check")
        self._copy_btn.setIcon(svg_icon("check", Palette.STATE_READY, 14))
        self._copy_reset_timer.start(1300)

    def _reset_copy_button(self) -> None:
        self._copy_btn.setText("Copy")
        self._copy_btn.set_variant("secondary", icon_name="copy")

    def set_reload_enabled(self, enabled: bool) -> None:
        self._reload_btn.setEnabled(enabled)

    def update_telemetry(
        self,
        model_name: str,
        device: str | None,
        cuda_available: bool,
        paste_enabled: bool,
        idle_unload: bool,
    ) -> None:
        if device == "cuda":
            dev_txt = "NVIDIA CUDA (FP16)"
        elif device == "cpu":
            dev_txt = "CPU (INT8)"
        else:
            dev_txt = "GPU available" if cuda_available else "CPU fallback"
        self._chip_backend._text_label.setText(f"{model_name} · {dev_txt}")  # type: ignore[attr-defined]
        self._chip_paste._text_label.setText(
            "Auto-paste: Active" if paste_enabled else "Auto-paste: Clipboard only"
        )  # type: ignore[attr-defined]
        self._chip_vram._text_label.setText(
            "Idle VRAM sleep: 5m" if idle_unload else "Idle VRAM sleep: Off"
        )  # type: ignore[attr-defined]
