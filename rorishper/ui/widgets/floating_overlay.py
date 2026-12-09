"""Frameless, translucent, non-focus-stealing floating status pill for Rorishper."""

from __future__ import annotations

import math
import time

from PySide6.QtCore import QEasingCurve, QPoint, QRectF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QGuiApplication, QLinearGradient, QPainter, QPainterPath, QPen, QRegion
from PySide6.QtWidgets import QWidget

from rorishper.platform.win32 import apply_overlay_window_styles, is_dwm_composition_enabled
from rorishper.ui.styles.theme import Palette, ui_font
from rorishper.ui.widgets.audio_visualizer import paint_visualizer


class FloatingOverlay(QWidget):
    """Translucent always-on-top recording indicator pill with smooth fade/slide and click-through."""

    def __init__(self, width: int = 412, height: int = 72, force_opaque_fallback: bool = False):
        super().__init__(None)
        self._logical_width = width
        self._logical_height = height
        self._shadow_pad = 10
        self._pill_radius = (height - 2 * self._shadow_pad) / 2.0

        self._text = "Listening — release to finish"
        self._state = "listening"
        self._style_key = "waveform"
        self._target_rms = 0.0
        self._smooth_rms = 0.0
        self._t0 = time.monotonic()
        self._last_tick = self._t0

        self._base_pos = QPoint(0, 0)
        self._anim_opacity = 0.0
        self._slide_offset = 12.0
        self._fading_out = False
        self._translucent_ok = (not force_opaque_fallback) and is_dwm_composition_enabled()
        self._text_font = ui_font(9.8, QFont.Weight.Medium)
        self._text_metrics = QFontMetricsF(self._text_font)

        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        if self._translucent_ok:
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        else:
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)

        self.setFixedSize(self._logical_width, self._logical_height)
        if not self._translucent_ok:
            self._apply_opaque_mask()

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide_animated)

        self._render_timer = QTimer(self)
        self._render_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._render_timer.setInterval(16)
        self._render_timer.timeout.connect(self._on_render_tick)

        self._fade_anim = QVariantAnimation(self)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade_anim.valueChanged.connect(self._on_anim_progress)
        self._fade_anim.finished.connect(self._on_anim_finished)

    def _apply_opaque_mask(self) -> None:
        """Provide rounded-corner fallback mask when compositor transparency is unavailable."""
        pad = self._shadow_pad
        pill_rect = QRectF(
            pad,
            pad,
            self._logical_width - 2 * pad,
            self._logical_height - 2 * pad,
        )
        path = QPainterPath()
        path.addRoundedRect(pill_rect, self._pill_radius, self._pill_radius)
        self.setMask(QRegion(path.toFillPolygon().toPolygon()))

    @property
    def is_translucent(self) -> bool:
        return self._translucent_ok

    def set_rms(self, rms: float) -> None:
        self._target_rms = max(0.0, min(1.0, float(rms)))

    def set_style_key(self, style_key: str) -> None:
        self._style_key = style_key
        if self.isVisible():
            self.update()

    def _compute_anchor_position(self) -> QPoint:
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            x = avail.left() + (avail.width() - self._logical_width) // 2
            y = avail.bottom() - self._logical_height - 34
            return QPoint(x, y)
        return QPoint(100, 100)

    def show_status(self, text: str, mode: str = "listening", style_key: str = "waveform", auto_hide_ms: int = 0) -> None:
        """Show or update the floating indicator smoothly without stealing focus."""
        self._hide_timer.stop()
        self._text = text
        self._state = mode
        self._style_key = style_key

        was_hidden = (not self.isVisible()) or self._fading_out
        self._fading_out = False

        if was_hidden:
            self._base_pos = self._compute_anchor_position()
            if not self.isVisible():
                self._anim_opacity = 0.0
                self._slide_offset = 12.0
                self.move(self._base_pos.x(), int(round(self._base_pos.y() + self._slide_offset)))
                self.show()
                apply_overlay_window_styles(int(self.winId()))
            else:
                # Interrupted fade-out: smoothly reverse from current visual progress
                apply_overlay_window_styles(int(self.winId()))

            self._fade_anim.stop()
            self._fade_anim.setDuration(190)
            self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._fade_anim.setStartValue(self._anim_opacity)
            self._fade_anim.setEndValue(1.0)
            self._fade_anim.start()

        self._last_tick = time.monotonic()
        if not self._render_timer.isActive():
            self._render_timer.start()

        if auto_hide_ms > 0:
            self._hide_timer.start(auto_hide_ms)
        self.update()

    def hide_animated(self) -> None:
        self._hide_timer.stop()
        if not self.isVisible() or self._fading_out:
            return
        self._fading_out = True
        self._fade_anim.stop()
        self._fade_anim.setDuration(160)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.InCubic)
        self._fade_anim.setStartValue(self._anim_opacity)
        self._fade_anim.setEndValue(0.0)
        self._fade_anim.start()

    def hide_immediate(self) -> None:
        self._hide_timer.stop()
        self._fade_anim.stop()
        self._render_timer.stop()
        self._fading_out = False
        self._anim_opacity = 0.0
        self.hide()

    def _on_anim_progress(self, value) -> None:
        self._anim_opacity = max(0.0, min(1.0, float(value)))
        self._slide_offset = (1.0 - self._anim_opacity) * 12.0
        self.move(self._base_pos.x(), int(round(self._base_pos.y() + self._slide_offset)))
        if not self._translucent_ok:
            self.setWindowOpacity(self._anim_opacity)
        self.update()

    def _on_anim_finished(self) -> None:
        if self._fading_out and self._anim_opacity <= 0.01:
            self._fading_out = False
            self._render_timer.stop()
            self.hide()

    def _on_render_tick(self) -> None:
        if not self.isVisible():
            self._render_timer.stop()
            return
        now = time.monotonic()
        dt = max(0.004, min(0.1, now - self._last_tick))
        self._last_tick = now

        target = self._target_rms if self._state == "listening" else 0.0
        rate = 20.0 if target > self._smooth_rms else 10.0
        alpha = 1.0 - math.exp(-rate * dt)
        self._smooth_rms += (target - self._smooth_rms) * alpha
        if self._smooth_rms < 0.001 and target == 0.0:
            self._smooth_rms = 0.0
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self._translucent_ok:
            painter.setOpacity(self._anim_opacity)

        pad = float(self._shadow_pad)
        pill_rect = QRectF(
            pad,
            pad,
            self._logical_width - 2 * pad,
            self._logical_height - 2 * pad,
        )
        radius = pill_rect.height() / 2.0

        # 1. Soft diffused outer shadow & subtle accent glow
        if self._translucent_ok:
            for spread, alpha in ((5.0, 14), (3.0, 28), (1.2, 46)):
                shadow_col = QColor(6, 8, 14, alpha)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(shadow_col)
                painter.drawRoundedRect(
                    pill_rect.adjusted(-spread, -spread + 1.5, spread, spread + 2.5),
                    radius + spread,
                    radius + spread,
                )

        # 2. Translucent obsidian surface fill
        fill_alpha = 240 if self._translucent_ok else 255
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(17, 21, 31, fill_alpha))
        painter.drawRoundedRect(pill_rect, radius, radius)

        # 3. Refined gradient rim border
        border_grad = QLinearGradient(pill_rect.left(), pill_rect.top(), pill_rect.right(), pill_rect.top())
        if self._state == "done":
            border_grad.setColorAt(0.0, QColor(34, 197, 139, 185))
            border_grad.setColorAt(1.0, QColor(99, 132, 245, 160))
        elif self._state in ("loading", "waking"):
            border_grad.setColorAt(0.0, QColor(240, 168, 66, 185))
            border_grad.setColorAt(1.0, QColor(180, 142, 244, 165))
        elif self._state == "error":
            border_grad.setColorAt(0.0, QColor(239, 100, 97, 195))
            border_grad.setColorAt(1.0, QColor(124, 108, 240, 150))
        else:
            border_grad.setColorAt(0.0, QColor(99, 132, 245, 185))
            border_grad.setColorAt(0.5, QColor(124, 108, 240, 200))
            border_grad.setColorAt(1.0, QColor(180, 142, 244, 185))

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(border_grad, 1.3))
        painter.drawRoundedRect(pill_rect.adjusted(0.65, 0.65, -0.65, -0.65), radius, radius)

        # Subtle top specular highlight
        painter.setPen(QPen(QColor(255, 255, 255, 28), 1.0))
        painter.drawLine(
            int(pill_rect.left() + radius),
            int(pill_rect.top() + 1.5),
            int(pill_rect.right() - radius),
            int(pill_rect.top() + 1.5),
        )

        # 4. Live Visualizer region
        viz_left = pill_rect.left() + 18.0
        viz_width = 96.0
        viz_rect = QRectF(viz_left, pill_rect.top() + 8.0, viz_width, pill_rect.height() - 16.0)
        phase = time.monotonic() - self._t0
        paint_visualizer(
            painter,
            viz_rect,
            style=self._style_key,
            state=self._state,
            phase=phase,
            rms=self._smooth_rms,
            num_bars=9,
        )

        # 5. Vertical hairline divider
        div_x = viz_left + viz_width + 13.0
        cy = pill_rect.center().y()
        painter.setPen(QPen(QColor(45, 53, 79, 200), 1.1))
        painter.drawLine(int(div_x), int(cy - 11), int(div_x), int(cy + 11))

        # 6. Status dot + crisp elided text
        tx = div_x + 14.0
        dot_color = QColor(Palette.STATE_COLORS.get(self._state, Palette.ACCENT_PRIMARY))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(dot_color)
        painter.drawEllipse(QRectF(tx, cy - 3.5, 7.0, 7.0))
        tx += 14.0

        painter.setFont(self._text_font)
        painter.setPen(QColor(Palette.TEXT_PRIMARY))

        max_text_w = max(24.0, pill_rect.right() - 18.0 - tx)
        elided = self._text_metrics.elidedText(self._text, Qt.TextElideMode.ElideRight, max_text_w)
        text_rect = QRectF(tx, pill_rect.top(), max_text_w, pill_rect.height())
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)

        painter.end()
