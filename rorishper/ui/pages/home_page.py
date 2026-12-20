"""Overview dashboard page: live dictation centerpiece, active pipeline, today stats, and recent activity."""

from __future__ import annotations

from PySide6.QtCore import (
    QEasingCurve,
    QPointF,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from rorishper.app.state_manager import STATE_LABELS
from rorishper.constants import OPERATING_MODES
from rorishper.services.history_store import HistoryRecord
from rorishper.ui.styles.theme import Palette, display_font, svg_icon, ui_font
from rorishper.ui.widgets.animated_controls import (
    AnimatedButton,
    AnimatedToggleSwitch,
    SegmentedStyleSelector,
    ShortcutKeycapButton,
    StatusDot,
)
from rorishper.ui.widgets.audio_visualizer import AudioVisualizerWidget
from rorishper.ui.widgets.section_card import MetricTile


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
        self._anim.setDuration(240)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.valueChanged.connect(self._on_step)

    def transition_state(self, state: str) -> None:
        color_hex = Palette.STATE_COLORS.get(state, Palette.ACCENT_PRIMARY)
        strength_map = {
            "listening": 0.22,
            "transcribing": 0.17,
            "refining": 0.16,
            "loading": 0.13,
            "waking": 0.13,
            "ready": 0.08,
            "sleeping": 0.03,
            "error": 0.15,
        }
        self._start_color = QColor(self._current_color)
        self._target_color = QColor(color_hex)
        self._start_strength = self._glow_strength
        self._target_strength = strength_map.get(state, 0.07)

        self._anim.stop()
        if Palette.REDUCED_MOTION:
            self._current_color = QColor(self._target_color)
            self._glow_strength = self._target_strength
            self.update()
            return
        self._anim.start()

    def _on_step(self, value) -> None:
        t = float(value)
        self._current_color = QColor(
            round(
                self._start_color.red()
                + (self._target_color.red() - self._start_color.red()) * t
            ),
            round(
                self._start_color.green()
                + (self._target_color.green() - self._start_color.green()) * t
            ),
            round(
                self._start_color.blue()
                + (self._target_color.blue() - self._start_color.blue()) * t
            ),
        )
        self._glow_strength = (
            self._start_strength + (self._target_strength - self._start_strength) * t
        )
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.75, 0.75, self.width() - 1.5, self.height() - 1.5)
        rad = float(Palette.RADIUS_LG + 4)

        is_light = Palette.is_light()
        is_glass = Palette.is_glass()
        gi = max(0.2, min(1.0, Palette.GLASS_INTENSITY / 100.0))

        # Translucent liquid crystal glass base gradient
        painter.setPen(Qt.PenStyle.NoPen)
        if is_glass:
            surf_grad = QLinearGradient(0.0, 0.0, 0.0, float(self.height()))
            if is_light:
                a_top = int(160 + 68 * gi)
                a_bot = int(126 + 58 * gi)
                surf_grad.setColorAt(0.0, QColor(255, 255, 255, a_top))
                surf_grad.setColorAt(1.0, QColor(242, 246, 255, a_bot))
            else:
                a_top = int(132 + 58 * gi)
                a_bot = int(102 + 52 * gi)
                surf_grad.setColorAt(0.0, QColor(34, 44, 72, a_top))
                surf_grad.setColorAt(1.0, QColor(14, 18, 32, a_bot))
            painter.setBrush(surf_grad)
        else:
            painter.setBrush(QColor(Palette.BG_SURFACE))
        painter.drawRoundedRect(rect, rad, rad)

        # Ambient state-reactive radial glow
        cx = self.width() / 2.0
        cy = min(self.height() * 0.38, 108.0)
        radius = max(self.width(), self.height()) * 0.60
        grad = QRadialGradient(QPointF(cx, cy), radius)
        glow_col = QColor(self._current_color)
        glow_col.setAlpha(
            int(round(255 * self._glow_strength * (0.62 if is_light else 1.05)))
        )
        mid_col = QColor(self._current_color)
        mid_col.setAlpha(
            int(round(255 * self._glow_strength * (0.18 if is_light else 0.28)))
        )
        grad.setColorAt(0.0, glow_col)
        grad.setColorAt(0.55, mid_col)
        bg_c = QColor(self._current_color)
        bg_c.setAlpha(0)
        grad.setColorAt(1.0, bg_c)
        painter.setBrush(grad)
        painter.drawRoundedRect(rect, rad, rad)

        # Liquid glass specular top-edge sheen
        if is_glass and Palette.SPECULAR_HIGHLIGHTS:
            sheen = QLinearGradient(0.0, rect.top(), 0.0, rect.top() + 52.0)
            sheen.setColorAt(
                0.0,
                QColor(255, 255, 255, int(110 if is_light else 30)),
            )
            sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.setBrush(sheen)
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -self.height() * 0.62), rad - 1, rad - 1)

        # Crisp crystalline rim border
        if is_glass and Palette.SPECULAR_HIGHLIGHTS:
            rim = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.bottom())
            top_rim = QColor(255, 255, 255, 215 if is_light else 78)
            mid_rim = QColor(self._current_color)
            mid_rim.setAlpha(int(round(120 + 95 * self._glow_strength)))
            bot_rim = QColor(148, 163, 194, 100) if is_light else QColor(255, 255, 255, 24)
            rim.setColorAt(0.0, top_rim)
            rim.setColorAt(0.45, mid_rim)
            rim.setColorAt(1.0, bot_rim)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(rim, 1.15))
        else:
            base_c = QColor(Palette.BORDER_SUBTLE)
            border_col = QColor(
                max(0, min(255, round(base_c.red() + (self._current_color.red() - base_c.red()) * self._glow_strength * 1.4))),
                max(0, min(255, round(base_c.green() + (self._current_color.green() - base_c.green()) * self._glow_strength * 1.4))),
                max(0, min(255, round(base_c.blue() + (self._current_color.blue() - base_c.blue()) * self._glow_strength * 1.4))),
            )
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(border_col, 1.0))
        painter.drawRoundedRect(rect, rad, rad)
        painter.end()


class OverviewPage(QWidget):
    """Primary Rorishper studio dashboard with live pipeline, stats, transcript, and quick controls."""

    shortcut_capture_requested = Signal()
    reload_model_requested = Signal()
    preview_pill_requested = Signal()
    copy_transcript_requested = Signal()
    copy_recent_requested = Signal(str)
    rerefine_latest_requested = Signal()
    toggle_dictation_requested = Signal()
    operating_mode_changed = Signal(str)
    theme_toggle_requested = Signal()
    command_palette_requested = Signal()
    paste_quick_toggled = Signal(bool)
    overlay_quick_toggled = Signal(bool)
    refinement_quick_toggled = Signal(bool)
    open_history_requested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._has_transcript = False
        self._is_recording = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(24, 18, 22, 16)
        layout.setSpacing(14)

        # 1. Workspace Header & Live Status Strip
        hdr_row = QHBoxLayout()
        hdr_row.setSpacing(10)

        title_col = QVBoxLayout()
        title_col.setSpacing(4)
        title_top = QHBoxLayout()
        title_top.setSpacing(10)
        title_lbl = QLabel("Overview")
        title_lbl.setObjectName("PageTitle")
        title_top.addWidget(title_lbl)

        status_pill = QFrame()
        status_pill.setObjectName("InfoRowSurface")
        sp_lay = QHBoxLayout(status_pill)
        sp_lay.setContentsMargins(9, 3, 10, 3)
        sp_lay.setSpacing(6)
        self._status_dot = StatusDot()
        self._state_badge = QLabel("Loading Model")
        self._state_badge.setStyleSheet(
            f"background: transparent; border: none; padding: 0px; font-size: 11px; font-weight: 600; color: {Palette.STATE_LOADING};"
        )
        sp_lay.addWidget(self._status_dot)
        sp_lay.addWidget(self._state_badge)
        title_top.addWidget(status_pill)
        title_top.addStretch()
        title_col.addLayout(title_top)

        self._status_msg = QLabel("Starting up…")
        self._status_msg.setStyleSheet(
            f"color: {Palette.TEXT_SECONDARY}; font-size: 12px;"
        )
        self._status_msg.setWordWrap(True)
        title_col.addWidget(self._status_msg)
        hdr_row.addLayout(title_col, 1)

        self._cmd_btn = AnimatedButton("", variant="secondary", icon_name="command")
        self._cmd_btn.setToolTip("Open Command Palette (Ctrl+K)")
        self._cmd_btn.setFixedSize(34, 34)
        self._cmd_btn.clicked.connect(self.command_palette_requested.emit)
        hdr_row.addWidget(self._cmd_btn, 0, Qt.AlignmentFlag.AlignTop)

        self._theme_btn = AnimatedButton("", variant="secondary", icon_name="sun")
        self._theme_btn.setToolTip("Toggle Light / Dark Mode")
        self._theme_btn.setFixedSize(34, 34)
        self._theme_btn.clicked.connect(self.theme_toggle_requested.emit)
        hdr_row.addWidget(self._theme_btn, 0, Qt.AlignmentFlag.AlignTop)

        self._preview_btn = AnimatedButton("", variant="secondary", icon_name="eye")
        self._preview_btn.setToolTip("Preview floating recording widget")
        self._preview_btn.setFixedSize(34, 34)
        self._preview_btn.clicked.connect(self.preview_pill_requested.emit)
        hdr_row.addWidget(self._preview_btn, 0, Qt.AlignmentFlag.AlignTop)

        self._reload_btn = AnimatedButton("", variant="secondary", icon_name="reload")
        self._reload_btn.setToolTip("Reload active Whisper model")
        self._reload_btn.setFixedSize(34, 34)
        self._reload_btn.clicked.connect(self.reload_model_requested.emit)
        hdr_row.addWidget(self._reload_btn, 0, Qt.AlignmentFlag.AlignTop)

        layout.addLayout(hdr_row)

        self._download_progress = QProgressBar()
        self._download_progress.setRange(0, 100)
        self._download_progress.setVisible(False)
        layout.addWidget(self._download_progress)

        # 2. Mode & Quick Controls Bar
        mode_bar = QFrame()
        mode_bar.setObjectName("SurfaceCard")
        mode_row = QHBoxLayout(mode_bar)
        mode_row.setContentsMargins(14, 9, 14, 9)
        mode_row.setSpacing(12)
        mode_lbl = QLabel("MODE")
        mode_lbl.setObjectName("SectionMicroLabel")
        mode_row.addWidget(mode_lbl)
        self.mode_selector = SegmentedStyleSelector(
            list(OPERATING_MODES), selected_value="smart"
        )
        self.mode_selector.selection_changed.connect(self.operating_mode_changed.emit)
        mode_row.addWidget(self.mode_selector)
        mode_row.addStretch()

        self._quick_paste_switch = self._make_quick_toggle(
            "Auto-Paste", True, self.paste_quick_toggled
        )
        self._quick_overlay_switch = self._make_quick_toggle(
            "Floating Pill", True, self.overlay_quick_toggled
        )
        self._quick_refine_switch = self._make_quick_toggle(
            "AI Polish", True, self.refinement_quick_toggled
        )
        mode_row.addWidget(self._quick_paste_switch[0])
        mode_row.addWidget(self._quick_overlay_switch[0])
        mode_row.addWidget(self._quick_refine_switch[0])
        layout.addWidget(mode_bar)

        # 3. Recording Centerpiece Stage
        self._stage = _AmbientStageFrame()
        stage_layout = QVBoxLayout(self._stage)
        stage_layout.setContentsMargins(26, 20, 26, 18)
        stage_layout.setSpacing(10)

        self.visualizer = AudioVisualizerWidget(num_bars=21)
        self.visualizer.setMinimumHeight(92)
        self.visualizer.setMaximumHeight(118)
        stage_layout.addWidget(self.visualizer)

        self._headline = QLabel("Preparing Whisper engine…")
        self._headline.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._headline.setFont(display_font(16.0, self._headline.font().Weight.DemiBold))
        stage_layout.addWidget(self._headline)

        self._subheadline = QLabel(
            "Hold your push-to-talk shortcut anywhere, speak naturally, and release to transcribe."
        )
        self._subheadline.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._subheadline.setStyleSheet(
            f"color: {Palette.TEXT_SECONDARY}; font-size: 12px;"
        )
        self._subheadline.setWordWrap(True)
        stage_layout.addWidget(self._subheadline)

        trigger_wrap = QHBoxLayout()
        trigger_wrap.setSpacing(10)
        trigger_wrap.addStretch()
        self.shortcut_btn = ShortcutKeycapButton()
        self.shortcut_btn.setToolTip("Click to capture a new dictation shortcut")
        self.shortcut_btn.clicked.connect(self.shortcut_capture_requested.emit)
        trigger_wrap.addWidget(self.shortcut_btn)

        self._dictate_btn = AnimatedButton(
            "Start Dictation", variant="primary", icon_name="mic"
        )
        self._dictate_btn.setFixedHeight(42)
        self._dictate_btn.setToolTip(
            "Start or stop manual dictation directly from Rorishper"
        )
        self._dictate_btn.clicked.connect(self.toggle_dictation_requested.emit)
        trigger_wrap.addWidget(self._dictate_btn)
        trigger_wrap.addStretch()
        stage_layout.addSpacing(2)
        stage_layout.addLayout(trigger_wrap)

        self._hint_lbl = QLabel(
            "Click shortcut keycaps to rebind · Push-to-Talk active"
        )
        self._hint_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._hint_lbl.setStyleSheet(f"color: {Palette.TEXT_MUTED}; font-size: 11px;")
        stage_layout.addWidget(self._hint_lbl)

        layout.addWidget(self._stage)

        # 4. Beginner-Friendly Compact Summary Strip + Collapsible Technical Details
        summary_bar = QFrame()
        summary_bar.setObjectName("InfoRowSurface")
        sum_lay = QHBoxLayout(summary_bar)
        sum_lay.setContentsMargins(14, 8, 10, 8)
        sum_lay.setSpacing(12)

        self._summary_words_lbl = QLabel("0 words today")
        self._summary_words_lbl.setStyleSheet(
            f"color: {Palette.TEXT_PRIMARY}; font-size: 12px; font-weight: 600; background: transparent; border: none;"
        )
        self._summary_sep_lbl = QLabel("·")
        self._summary_sep_lbl.setStyleSheet(
            f"color: {Palette.TEXT_MUTED}; font-size: 12px; background: transparent; border: none;"
        )
        self._summary_hint_lbl = QLabel("Ready to dictate privately on your device")
        self._summary_hint_lbl.setStyleSheet(
            f"color: {Palette.TEXT_SECONDARY}; font-size: 11.5px; background: transparent; border: none;"
        )

        self._details_toggle_btn = AnimatedButton(
            "Details", variant="ghost", icon_name="chevron_right"
        )
        self._details_toggle_btn.setFixedHeight(26)
        self._details_toggle_btn.setCheckable(True)
        self._details_toggle_btn.setToolTip(
            "Show or hide engine, AI refinement, word totals, and hardware details"
        )
        self._details_toggle_btn.toggled.connect(self._toggle_details_drawer)

        sum_lay.addWidget(self._summary_words_lbl)
        sum_lay.addWidget(self._summary_sep_lbl)
        sum_lay.addWidget(self._summary_hint_lbl)
        sum_lay.addStretch()
        sum_lay.addWidget(self._details_toggle_btn)
        layout.addWidget(summary_bar)

        # Collapsible technical stats + telemetry drawer (hidden by default for beginners)
        self._details_drawer = QWidget()
        drawer_lay = QVBoxLayout(self._details_drawer)
        drawer_lay.setContentsMargins(0, 0, 0, 0)
        drawer_lay.setSpacing(10)

        stats_row = QHBoxLayout()
        stats_row.setSpacing(10)
        self._tile_whisper = MetricTile("Speech Engine", "—", "Initializing")
        self._tile_llm = MetricTile("AI Refinement", "—", "Local Qwen3")
        self._tile_today_words = MetricTile("Words Today", "0", "0 sessions")
        self._tile_total_words = MetricTile("Total Dictated", "0 words", "0s today")
        for tile in (
            self._tile_whisper,
            self._tile_llm,
            self._tile_today_words,
            self._tile_total_words,
        ):
            stats_row.addWidget(tile, 1)
        drawer_lay.addLayout(stats_row)

        telemetry = QFrame()
        telemetry.setObjectName("TelemetryBar")
        tel_layout = QHBoxLayout(telemetry)
        tel_layout.setContentsMargins(2, 6, 2, 0)
        tel_layout.setSpacing(18)

        self._chip_backend = self._make_telemetry_chip("cpu", "Model: loading…")
        self._chip_mic = self._make_telemetry_chip("mic", "Mic: System Default")
        self._chip_vram = self._make_telemetry_chip("shield", "Idle sleep: 5m")
        tel_layout.addWidget(self._chip_backend)
        tel_layout.addWidget(self._chip_mic)
        tel_layout.addWidget(self._chip_vram)
        tel_layout.addStretch()
        drawer_lay.addWidget(telemetry)

        self._details_drawer.setVisible(False)
        layout.addWidget(self._details_drawer)

        # 5. Lower Split: Latest Transcript + Recent Activity
        lower_row = QHBoxLayout()
        lower_row.setSpacing(12)

        transcript_box = QFrame()
        transcript_box.setObjectName("TranscriptSurface")
        transcript_box.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        tb_layout = QVBoxLayout(transcript_box)
        tb_layout.setContentsMargins(15, 12, 15, 13)
        tb_layout.setSpacing(8)

        tb_hdr = QHBoxLayout()
        tb_hdr.setSpacing(8)
        micro = QLabel("LATEST TRANSCRIPT")
        micro.setObjectName("SectionMicroLabel")
        tb_hdr.addWidget(micro)

        self._lang_pill = QLabel("")
        self._lang_pill.setStyleSheet(
            f"background-color: {Palette.BG_CONTROL}; color: {Palette.ACCENT_PRIMARY}; "
            f"border: 1px solid {Palette.BORDER_CONTROL}; border-radius: 5px; padding: 1px 7px; font-size: 10.5px; font-weight: 600;"
        )
        self._lang_pill.setVisible(False)
        tb_hdr.addWidget(self._lang_pill)

        self._count_lbl = QLabel("")
        self._count_lbl.setStyleSheet(f"color: {Palette.TEXT_MUTED}; font-size: 11px;")
        tb_hdr.addWidget(self._count_lbl)
        tb_hdr.addStretch()

        self._rerefine_btn = AnimatedButton(
            "Re-refine", variant="ghost", icon_name="sparkles"
        )
        self._rerefine_btn.setFixedHeight(27)
        self._rerefine_btn.setEnabled(False)
        self._rerefine_btn.setToolTip("Re-run AI refinement on this transcript")
        self._rerefine_btn.clicked.connect(self.rerefine_latest_requested.emit)
        tb_hdr.addWidget(self._rerefine_btn)

        self._copy_btn = AnimatedButton("Copy", variant="secondary", icon_name="copy")
        self._copy_btn.setFixedHeight(27)
        self._copy_btn.setEnabled(False)
        self._copy_btn.clicked.connect(self.copy_transcript_requested.emit)
        tb_hdr.addWidget(self._copy_btn)
        tb_layout.addLayout(tb_hdr)

        self._transcript_edit = QPlainTextEdit()
        self._transcript_edit.setObjectName("TranscriptEditor")
        self._transcript_edit.setReadOnly(True)
        self._transcript_edit.setPlaceholderText("Your transcription will appear here…")
        self._transcript_edit.setMinimumHeight(110)
        self._transcript_edit.setFont(ui_font(10.2))
        tb_layout.addWidget(self._transcript_edit, 1)

        lower_row.addWidget(transcript_box, 3)

        # Recent Activity Card
        recent_box = QFrame()
        recent_box.setObjectName("SurfaceCard")
        recent_box.setMinimumWidth(250)
        rc_layout = QVBoxLayout(recent_box)
        rc_layout.setContentsMargins(14, 12, 14, 12)
        rc_layout.setSpacing(8)

        rc_hdr = QHBoxLayout()
        rc_lbl = QLabel("RECENT ACTIVITY")
        rc_lbl.setObjectName("SectionMicroLabel")
        rc_hdr.addWidget(rc_lbl)
        rc_hdr.addStretch()
        view_all = AnimatedButton("View All", variant="ghost")
        view_all.setFixedHeight(24)
        view_all.clicked.connect(self.open_history_requested.emit)
        rc_hdr.addWidget(view_all)
        rc_layout.addLayout(rc_hdr)

        self._recent_list_lay = QVBoxLayout()
        self._recent_list_lay.setSpacing(6)
        self._recent_empty = QLabel("No dictations yet in this session.")
        self._recent_empty.setObjectName("MutedText")
        self._recent_empty.setStyleSheet("font-size: 11.5px; padding: 14px 4px;")
        self._recent_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._recent_empty.setWordWrap(True)
        self._recent_list_lay.addWidget(self._recent_empty)
        rc_layout.addLayout(self._recent_list_lay)
        rc_layout.addStretch(1)

        lower_row.addWidget(recent_box, 2)
        layout.addLayout(lower_row, 1)

        scroll.setWidget(body)
        outer.addWidget(scroll)

        self._copy_reset_timer = QTimer(self)
        self._copy_reset_timer.setSingleShot(True)
        self._copy_reset_timer.timeout.connect(self._reset_copy_button)

    @staticmethod
    def _make_quick_toggle(
        label: str, checked: bool, sig: Signal
    ) -> tuple[QWidget, AnimatedToggleSwitch]:
        wrap = QWidget()
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lbl = QLabel(label)
        lbl.setObjectName("MutedText")
        lbl.setStyleSheet("font-size: 11.5px;")
        sw = AnimatedToggleSwitch(checked=checked)
        sw.toggled.connect(sig.emit)
        lay.addWidget(lbl)
        lay.addWidget(sw)
        return wrap, sw

    @staticmethod
    def _make_telemetry_chip(icon_name: str, text: str) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        ic = QLabel()
        ic.setPixmap(svg_icon(icon_name, Palette.TEXT_MUTED, 14).pixmap(14, 14))
        lbl = QLabel(text)
        lbl.setStyleSheet(f"color: {Palette.TEXT_MUTED}; font-size: 11.5px;")
        h.addWidget(ic)
        h.addWidget(lbl)
        w._icon_label = ic  # type: ignore[attr-defined]
        w._icon_name = icon_name  # type: ignore[attr-defined]
        w._text_label = lbl  # type: ignore[attr-defined]
        return w

    def sync_quick_toggles(
        self, paste: bool, overlay: bool, refinement: bool, trigger_mode: str
    ) -> None:
        self._quick_paste_switch[1].sync_checked(paste)
        self._quick_overlay_switch[1].sync_checked(overlay)
        self._quick_refine_switch[1].sync_checked(refinement)
        trig_lbl = (
            "Toggle-to-Talk" if trigger_mode == "toggle_to_talk" else "Push-to-Talk"
        )
        self._hint_lbl.setText(f"Click shortcut keycaps to rebind · {trig_lbl} active")

    def set_runtime_state(self, state: str) -> None:
        self.visualizer.set_state(state)
        self._stage.transition_state(state)
        self._is_recording = state == "listening"

        color = Palette.STATE_COLORS.get(state, Palette.STATE_READY)
        pulse = state in ("listening", "transcribing", "loading", "waking", "refining")
        self._status_dot.set_state_color(color, pulse=pulse)

        label = STATE_LABELS.get(state, "Ready")
        self._state_badge.setText(label)
        self._state_badge.setStyleSheet(
            f"background: transparent; border: none; padding: 0px; font-size: 11px; font-weight: 600; color: {color};"
        )

        if self._is_recording:
            self._dictate_btn.setText("Stop Dictation")
            self._dictate_btn.set_variant("danger", icon_name="stop")
        else:
            self._dictate_btn.setText("Start Dictation")
            self._dictate_btn.set_variant("primary", icon_name="mic")

        headlines = {
            "ready": (
                "Ready for voice typing",
                "Use your shortcut anywhere on Windows, or click Start Dictation.",
            ),
            "initializing": (
                "Initializing AI engine…",
                "Preparing speech and refinement runtime.",
            ),
            "downloading": (
                "Downloading AI assets…",
                "Fetching verified model files in the background.",
            ),
            "listening": (
                "Listening to microphone…",
                "Release your shortcut keys (or press Stop) when you finish speaking.",
            ),
            "transcribing": (
                "Transcribing speech locally…",
                "Running Faster-Whisper inference on your machine.",
            ),
            "refining": (
                "Refining speech with local AI…",
                "Cleaning fillers, self-corrections, and formatting.",
            ),
            "pasting": (
                "Inserting text…",
                "Pasting polished transcript into the active application.",
            ),
            "resource_constrained": (
                "GPU busy, protecting active apps",
                "Using low-impact CPU fallback so background GPU workloads stay smooth.",
            ),
            "cpu_fallback": (
                "Running on CPU fallback",
                "Operating with capped CPU threads.",
            ),
            "unloading": ("Releasing model memory…", "Freeing GPU VRAM cleanly."),
            "loading": (
                "Loading Whisper model…",
                "Preparing weights and compute backend.",
            ),
            "sleeping": (
                "Model sleeping to free memory",
                "Hold your shortcut anytime, and Rorishper wakes automatically.",
            ),
            "error": (
                "Engine attention required",
                "Check status message or reload the Whisper model.",
            ),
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
        self._status_msg.setStyleSheet(
            f"color: {tone_colors.get(tone, Palette.TEXT_SECONDARY)}; font-size: 12px;"
        )

    def set_operating_mode(self, mode: str) -> None:
        self.mode_selector.set_selected(mode)

    def _toggle_details_drawer(self, expanded: bool) -> None:
        self._details_drawer.setVisible(bool(expanded))
        self._details_toggle_btn.setText("Hide Details" if expanded else "Details")
        self._details_toggle_btn.set_variant(
            "ghost", icon_name="chevron_down" if expanded else "chevron_right"
        )

    def refresh_theme(self, theme_mode: str) -> None:
        is_light = Palette.is_light()
        self._theme_btn.set_variant(
            "secondary", icon_name="moon" if is_light else "sun"
        )
        self._theme_btn.setToolTip(
            "Switch to Dark Mode" if is_light else "Switch to Light Mode"
        )
        self._cmd_btn.set_variant("secondary", icon_name="command")
        self._preview_btn.set_variant("secondary", icon_name="eye")
        self._reload_btn.set_variant("secondary", icon_name="reload")
        self._copy_btn.set_variant("secondary", icon_name="copy")
        self._rerefine_btn.set_variant("ghost", icon_name="sparkles")
        self._details_toggle_btn.set_variant(
            "ghost",
            icon_name="chevron_down"
            if self._details_toggle_btn.isChecked()
            else "chevron_right",
        )
        self._summary_words_lbl.setStyleSheet(
            f"color: {Palette.TEXT_PRIMARY}; font-size: 12px; font-weight: 600; background: transparent; border: none;"
        )
        self._summary_sep_lbl.setStyleSheet(
            f"color: {Palette.TEXT_MUTED}; font-size: 12px; background: transparent; border: none;"
        )
        self._summary_hint_lbl.setStyleSheet(
            f"color: {Palette.TEXT_SECONDARY}; font-size: 11.5px; background: transparent; border: none;"
        )
        self._subheadline.setStyleSheet(
            f"color: {Palette.TEXT_SECONDARY}; font-size: 12px;"
        )
        self._hint_lbl.setStyleSheet(f"color: {Palette.TEXT_MUTED}; font-size: 11px;")
        self._count_lbl.setStyleSheet(f"color: {Palette.TEXT_MUTED}; font-size: 11px;")
        self._lang_pill.setStyleSheet(
            f"background-color: {Palette.BG_CONTROL}; color: {Palette.ACCENT_PRIMARY}; "
            f"border: 1px solid {Palette.BORDER_CONTROL}; border-radius: 5px; padding: 1px 7px; font-size: 10.5px; font-weight: 600;"
        )
        for chip in (self._chip_backend, self._chip_mic, self._chip_vram):
            chip._icon_label.setPixmap(
                svg_icon(chip._icon_name, Palette.TEXT_MUTED, 14).pixmap(14, 14)
            )  # type: ignore[attr-defined]
            chip._text_label.setStyleSheet(
                f"color: {Palette.TEXT_MUTED}; font-size: 11.5px;"
            )  # type: ignore[attr-defined]
        self._stage.update()
        self.update()

    def set_download_progress(self, visible: bool, pct: int = 0) -> None:
        self._download_progress.setVisible(visible)
        if visible:
            self._download_progress.setValue(max(0, min(100, pct)))

    def set_live_preview(self, committed: str, provisional: str) -> None:
        combined = " ".join(
            part for part in (committed.strip(), provisional.strip()) if part
        )
        if combined:
            self._transcript_edit.setPlainText(combined)
            self._lang_pill.setText("Live Preview")
            self._lang_pill.setVisible(True)
            words = len(combined.split())
            self._count_lbl.setText(
                f"{words} word{'s' if words != 1 else ''} · provisional"
            )

    def set_transcript(self, text: str, detected_language: str = "") -> None:
        self._transcript_edit.setPlainText(text)
        self._has_transcript = bool(text.strip())
        self._copy_btn.setEnabled(self._has_transcript)
        self._rerefine_btn.setEnabled(self._has_transcript)
        if detected_language:
            self._lang_pill.setText(detected_language)
            self._lang_pill.setVisible(True)
        else:
            self._lang_pill.setVisible(False)
        if self._has_transcript:
            words = len(text.split())
            self._count_lbl.setText(
                f"{words} word{'s' if words != 1 else ''} · {len(text)} chars"
            )
        else:
            self._count_lbl.setText("")

    def update_pipeline_and_stats(
        self,
        whisper_model: str,
        device: str | None,
        state: str,
        llm_label: str,
        llm_hint: str,
        stats: dict[str, float | int],
        recent: list[HistoryRecord],
        mic_label: str = "System Default",
    ) -> None:
        if state == "sleeping":
            dev_hint = "Sleeping · VRAM released"
            dev_col = Palette.STATE_SLEEPING
        elif device == "cuda":
            dev_hint = "NVIDIA CUDA (FP16)"
            dev_col = Palette.STATE_READY
        elif device == "cpu":
            dev_hint = "CPU Active (INT8)"
            dev_col = Palette.STATE_LOADING
        else:
            dev_hint = STATE_LABELS.get(state, "Initializing")
            dev_col = None
        self._tile_whisper.set_value(whisper_model, hint=dev_hint, accent_color=dev_col)
        self._tile_llm.set_value(llm_label, hint=llm_hint)

        s_today = int(stats.get("sessions_today", 0))
        w_today = int(stats.get("words_today", 0))
        d_today = float(stats.get("duration_sec_today", 0.0))
        total_w = int(stats.get("total_words", 0))
        self._summary_words_lbl.setText(
            f"{w_today:,} word{'s' if w_today != 1 else ''} today"
        )
        if state == "sleeping":
            self._summary_hint_lbl.setText("Sleeping · wakes instantly on shortcut")
        elif state == "listening":
            self._summary_hint_lbl.setText("Listening to your voice…")
        elif state in ("transcribing", "refining"):
            self._summary_hint_lbl.setText("Polishing your speech…")
        elif s_today > 0:
            self._summary_hint_lbl.setText(
                f"{s_today} session{'s' if s_today != 1 else ''} · private & local"
            )
        else:
            self._summary_hint_lbl.setText("Ready to dictate privately on your device")
        self._tile_today_words.set_value(
            f"{w_today:,}", hint=f"{s_today} session{'s' if s_today != 1 else ''}"
        )
        self._tile_total_words.set_value(
            f"{total_w:,} words", hint=f"{d_today:.0f}s spoken today"
        )
        self._chip_mic._text_label.setText(f"Mic: {mic_label}")  # type: ignore[attr-defined]

        # Rebuild recent activity items without detaching to top-level
        for i in range(self._recent_list_lay.count() - 1, -1, -1):
            item = self._recent_list_lay.itemAt(i)
            w = item.widget() if item else None
            if w is not None and w is not self._recent_empty:
                self._recent_list_lay.takeAt(i)
                w.hide()
                w.deleteLater()

        if not recent:
            self._recent_empty.setVisible(True)
            return

        self._recent_empty.setVisible(False)
        for rec in recent[:4]:
            row = QFrame()
            row.setObjectName("InfoRowSurface")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(10, 7, 8, 7)
            rl.setSpacing(8)
            col = QVBoxLayout()
            col.setSpacing(1)
            preview = rec.text.replace("\n", " ").strip()
            if len(preview) > 54:
                preview = preview[:51] + "…"
            txt = QLabel(preview)
            txt.setStyleSheet(f"color: {Palette.TEXT_PRIMARY}; font-size: 11.5px;")
            meta = QLabel(f"{rec.timestamp} · {rec.word_count}w")
            meta.setStyleSheet(f"color: {Palette.TEXT_MUTED}; font-size: 10.5px;")
            col.addWidget(txt)
            col.addWidget(meta)
            rl.addLayout(col, 1)

            cp = AnimatedButton("", variant="ghost", icon_name="copy")
            cp.setFixedSize(26, 26)
            cp.setToolTip("Copy transcript")
            cp.clicked.connect(
                lambda _=False, t=rec.text: self.copy_recent_requested.emit(t)
            )
            rl.addWidget(cp)
            self._recent_list_lay.addWidget(row)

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
        self._chip_vram._text_label.setText(
            "Idle VRAM sleep: 5m" if idle_unload else "Idle VRAM sleep: Off"
        )  # type: ignore[attr-defined]


HomePage = OverviewPage
