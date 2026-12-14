"""Frameless, translucent, click-through floating recording widgets with 4 distinct animated styles."""

from __future__ import annotations

import math
import time

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPointF,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QGuiApplication,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
    QRegion,
)
from PySide6.QtWidgets import QWidget

from rorishper.platform.win32 import apply_overlay_window_styles, is_dwm_composition_enabled
from rorishper.ui.styles.theme import Palette, ui_font
from rorishper.ui.widgets.audio_visualizer import paint_visualizer

_STYLE_DIMENSIONS: dict[str, tuple[int, int]] = {
    "aurora_pill": (414, 74),
    "compact_capsule": (244, 62),
    "spectrum_dock": (364, 96),
    "halo_orb": (196, 138),
}


def _lerp_color(a: QColor, b: QColor, t: float) -> QColor:
    u = max(0.0, min(1.0, t))
    return QColor(
        round(a.red() + (b.red() - a.red()) * u),
        round(a.green() + (b.green() - a.green()) * u),
        round(a.blue() + (b.blue() - a.blue()) * u),
        round(a.alpha() + (b.alpha() - a.alpha()) * u),
    )


class FloatingOverlay(QWidget):
    """Translucent always-on-top indicator supporting 4 animated widget layouts and 3 screen positions."""

    def __init__(self, force_opaque_fallback: bool = False):
        super().__init__(None)
        self._overlay_style = "aurora_pill"
        self._overlay_position = "bottom_center"
        self._logical_width, self._logical_height = _STYLE_DIMENSIONS[self._overlay_style]
        self._shadow_pad = 12

        self._text = "Listening — release to finish"
        self._prev_text = ""
        self._text_blend = 1.0
        self._state = "listening"
        self._style_key = "waveform"
        self._target_rms = 0.0
        self._smooth_rms = 0.0
        self._preview_active = False

        self._t0 = time.monotonic()
        self._last_tick = self._t0
        self._recording_started_at = self._t0

        self._cur_accent = QColor(Palette.ACCENT_PRIMARY)
        self._target_accent = QColor(Palette.ACCENT_PRIMARY)

        self._base_pos = QPoint(0, 0)
        self._anim_opacity = 0.0
        self._anim_scale = 0.92
        self._slide_offset = 14.0
        self._fading_out = False
        self._translucent_ok = (not force_opaque_fallback) and is_dwm_composition_enabled()

        self._text_font = ui_font(9.8, QFont.Weight.Medium)
        self._text_metrics = QFontMetricsF(self._text_font)
        self._small_font = ui_font(8.8, QFont.Weight.DemiBold)
        self._small_metrics = QFontMetricsF(self._small_font)

        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, self._translucent_ok)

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

    @property
    def is_translucent(self) -> bool:
        return self._translucent_ok

    @property
    def overlay_style(self) -> str:
        return self._overlay_style

    @property
    def overlay_position(self) -> str:
        return self._overlay_position

    def _slide_direction(self) -> float:
        return -1.0 if self._overlay_position == "top_center" else 1.0

    def _min_scale(self) -> float:
        return 0.78 if self._overlay_style == "halo_orb" else 0.92

    def _apply_opaque_mask(self) -> None:
        pad = float(self._shadow_pad)
        w = float(self._logical_width)
        h = float(self._logical_height)

        if self._overlay_style == "halo_orb":
            orb_d = 72
            orb_x = int((w - orb_d) / 2.0)
            orb_y = 18
            region = QRegion(orb_x, orb_y, orb_d, orb_d, QRegion.RegionType.Ellipse)
            tag_rect = QRectF((w - 156.0) / 2.0, orb_y + orb_d + 9.0, 156.0, 24.0)
            tag_path = QPainterPath()
            tag_path.addRoundedRect(tag_rect, 12.0, 12.0)
            region = region.united(QRegion(tag_path.toFillPolygon().toPolygon()))
            self.setMask(region)
            return

        body = QRectF(pad, pad, w - 2 * pad, h - 2 * pad)
        rad = 16.0 if self._overlay_style == "spectrum_dock" else body.height() / 2.0
        path = QPainterPath()
        path.addRoundedRect(body, rad, rad)
        self.setMask(QRegion(path.toFillPolygon().toPolygon()))

    def set_overlay_style(self, overlay_style_key: str) -> None:
        key = overlay_style_key if overlay_style_key in _STYLE_DIMENSIONS else "aurora_pill"
        if key == self._overlay_style:
            return
        self._overlay_style = key
        self._logical_width, self._logical_height = _STYLE_DIMENSIONS[key]
        self.setFixedSize(self._logical_width, self._logical_height)
        if not self._translucent_ok:
            self._apply_opaque_mask()
        if self.isVisible():
            self._base_pos = self._compute_anchor_position()
            self.move(self._base_pos.x(), int(round(self._base_pos.y() + self._slide_offset)))
            self.update()

    def set_overlay_position(self, position_key: str) -> None:
        if position_key not in ("bottom_center", "top_center", "bottom_right"):
            position_key = "bottom_center"
        self._overlay_position = position_key
        if self.isVisible():
            self._base_pos = self._compute_anchor_position()
            self.move(self._base_pos.x(), int(round(self._base_pos.y() + self._slide_offset)))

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
            if self._overlay_position == "top_center":
                x = avail.left() + (avail.width() - self._logical_width) // 2
                y = avail.top() + 24
            elif self._overlay_position == "bottom_right":
                x = avail.right() - self._logical_width - 28
                y = avail.bottom() - self._logical_height - 28
            else:
                x = avail.left() + (avail.width() - self._logical_width) // 2
                y = avail.bottom() - self._logical_height - 32
            return QPoint(x, y)
        return QPoint(100, 100)

    def show_status(
        self,
        text: str,
        mode: str = "listening",
        style_key: str = "waveform",
        auto_hide_ms: int = 0,
        overlay_style_key: str | None = None,
        overlay_position: str | None = None,
        preview: bool = False,
    ) -> None:
        """Show or update the floating indicator smoothly without stealing focus."""
        self._hide_timer.stop()
        if overlay_style_key is not None:
            self.set_overlay_style(overlay_style_key)
        if overlay_position is not None:
            self.set_overlay_position(overlay_position)

        if text != self._text and self.isVisible():
            self._prev_text = self._text
            self._text_blend = 0.0
        self._text = text

        prev_state = self._state
        self._state = mode
        self._style_key = style_key
        self._preview_active = preview
        self._target_accent = QColor(Palette.STATE_COLORS.get(mode, Palette.ACCENT_PRIMARY))

        if mode in ("listening", "waking") and (prev_state not in ("listening", "waking") or not self.isVisible()):
            self._recording_started_at = time.monotonic()

        was_hidden = (not self.isVisible()) or self._fading_out
        self._fading_out = False

        if was_hidden:
            self._base_pos = self._compute_anchor_position()
            if not self.isVisible():
                self._cur_accent = QColor(self._target_accent)
                self._anim_opacity = 0.0
                self._anim_scale = self._min_scale()
                self._slide_offset = 14.0 * self._slide_direction()
                self.move(self._base_pos.x(), int(round(self._base_pos.y() + self._slide_offset)))
                self.show()
                apply_overlay_window_styles(int(self.winId()))
            else:
                apply_overlay_window_styles(int(self.winId()))

            self._fade_anim.stop()
            self._fade_anim.setDuration(200)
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
        self._preview_active = False
        self._fade_anim.stop()
        self._fade_anim.setDuration(165)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.InCubic)
        self._fade_anim.setStartValue(self._anim_opacity)
        self._fade_anim.setEndValue(0.0)
        self._fade_anim.start()

    def hide_immediate(self) -> None:
        self._hide_timer.stop()
        self._fade_anim.stop()
        self._render_timer.stop()
        self._fading_out = False
        self._preview_active = False
        self._anim_opacity = 0.0
        self.hide()

    def _on_anim_progress(self, value) -> None:
        p = max(0.0, min(1.0, float(value)))
        self._anim_opacity = p
        min_s = self._min_scale()
        self._anim_scale = min_s + (1.0 - min_s) * p
        dist = 10.0 if self._fading_out else 14.0
        self._slide_offset = (1.0 - p) * dist * self._slide_direction()
        self.move(self._base_pos.x(), int(round(self._base_pos.y() + self._slide_offset)))
        if not self._translucent_ok:
            self.setWindowOpacity(p)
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

        if self._preview_active and self._state in ("listening", "waking"):
            phase = now - self._t0
            sim = 0.34 + 0.24 * math.sin(phase * 4.7) + 0.14 * math.sin(phase * 11.3)
            target = max(0.08, min(0.85, sim))
        else:
            target = self._target_rms if self._state == "listening" else 0.0

        rate = 20.0 if target > self._smooth_rms else 10.0
        alpha = 1.0 - math.exp(-rate * dt)
        self._smooth_rms += (target - self._smooth_rms) * alpha
        if self._smooth_rms < 0.001 and target == 0.0:
            self._smooth_rms = 0.0

        # Smoothly blend accent color & status text transitions
        color_alpha = 1.0 - math.exp(-12.0 * dt)
        self._cur_accent = _lerp_color(self._cur_accent, self._target_accent, color_alpha)
        if self._text_blend < 1.0:
            self._text_blend = min(1.0, self._text_blend + dt * 7.5)

        self.update()

    def _paint_shadow_and_surface(
        self,
        painter: QPainter,
        body_rect: QRectF,
        radius: float,
        phase: float,
    ) -> None:
        is_light = Palette.is_light()
        if self._translucent_ok:
            rms_boost = self._smooth_rms * 18.0 if self._state == "listening" else 0.0
            shadow_rgb = (18, 24, 42) if is_light else (6, 8, 14)
            for spread, alpha in ((5.0, 10 if is_light else 14), (3.0, 18 if is_light else 28), (1.2, 28 if is_light else 46)):
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(*shadow_rgb, alpha))
                painter.drawRoundedRect(
                    body_rect.adjusted(-spread, -spread + 1.5, spread, spread + 2.5),
                    radius + spread,
                    radius + spread,
                )
            if self._state in ("listening", "transcribing", "done"):
                halo = QColor(self._cur_accent)
                halo.setAlpha(int(18 + rms_boost))
                painter.setBrush(halo)
                painter.drawRoundedRect(
                    body_rect.adjusted(-2.5, -2.5, 2.5, 2.5),
                    radius + 2.5,
                    radius + 2.5,
                )

        fill_alpha = 246 if self._translucent_ok else 255
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, fill_alpha) if is_light else QColor(16, 20, 30, fill_alpha))
        painter.drawRoundedRect(body_rect, radius, radius)

        # Animated subtle gradient border
        border_grad = QLinearGradient(body_rect.left(), body_rect.top(), body_rect.right(), body_rect.top())
        if self._state == "done":
            border_grad.setColorAt(0.0, QColor(34, 197, 139, 205))
            border_grad.setColorAt(1.0, QColor(99, 132, 245, 170))
        elif self._state in ("loading", "waking"):
            sweep = 0.5 + 0.5 * math.sin(phase * 3.0)
            border_grad.setColorAt(0.0, QColor(240, 168, 66, 175))
            border_grad.setColorAt(max(0.15, min(0.85, sweep)), QColor(180, 142, 244, 210))
            border_grad.setColorAt(1.0, QColor(240, 168, 66, 175))
        elif self._state == "error":
            border_grad.setColorAt(0.0, QColor(239, 100, 97, 200))
            border_grad.setColorAt(1.0, QColor(124, 108, 240, 150))
        else:
            shift = 0.5 + 0.30 * math.sin(phase * 2.2)
            border_grad.setColorAt(0.0, QColor(99, 132, 245, 190))
            border_grad.setColorAt(shift, QColor(124, 108, 240, 215))
            border_grad.setColorAt(1.0, QColor(180, 142, 244, 190))

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(border_grad, 1.3))
        painter.drawRoundedRect(body_rect.adjusted(0.65, 0.65, -0.65, -0.65), radius, radius)

        # Top specular highlight
        inset = min(radius, body_rect.width() * 0.25)
        painter.setPen(QPen(QColor(255, 255, 255, 26), 1.0))
        painter.drawLine(
            QPointF(body_rect.left() + inset, body_rect.top() + 1.5),
            QPointF(body_rect.right() - inset, body_rect.top() + 1.5),
        )

    def _draw_crossfading_text(self, painter: QPainter, rect: QRectF, font: QFont, metrics: QFontMetricsF, align: Qt.AlignmentFlag) -> None:
        painter.setFont(font)
        if self._text_blend < 0.99 and self._prev_text:
            prev_elided = metrics.elidedText(self._prev_text, Qt.TextElideMode.ElideRight, rect.width())
            painter.save()
            painter.setOpacity(painter.opacity() * (1.0 - self._text_blend))
            painter.setPen(QColor(Palette.TEXT_PRIMARY))
            painter.drawText(rect, align, prev_elided)
            painter.restore()

            cur_elided = metrics.elidedText(self._text, Qt.TextElideMode.ElideRight, rect.width())
            painter.save()
            painter.setOpacity(painter.opacity() * self._text_blend)
            painter.setPen(QColor(Palette.TEXT_PRIMARY))
            painter.drawText(rect, align, cur_elided)
            painter.restore()
        else:
            elided = metrics.elidedText(self._text, Qt.TextElideMode.ElideRight, rect.width())
            painter.setPen(QColor(Palette.TEXT_PRIMARY))
            painter.drawText(rect, align, elided)

    def _draw_status_dot(self, painter: QPainter, cx: float, cy: float, phase: float) -> None:
        if self._state in ("listening", "transcribing", "loading", "waking"):
            pulse = 0.5 + 0.5 * math.sin(phase * 5.2)
            halo = QColor(self._cur_accent)
            halo.setAlpha(int(45 + 75 * pulse))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(halo)
            painter.drawEllipse(QPointF(cx, cy), 5.6 + 1.8 * pulse, 5.6 + 1.8 * pulse)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._cur_accent)
        painter.drawEllipse(QPointF(cx, cy), 3.6, 3.6)

    def _paint_aurora_pill(self, painter: QPainter, phase: float) -> None:
        pad = float(self._shadow_pad)
        body = QRectF(pad, pad, self._logical_width - 2 * pad, self._logical_height - 2 * pad)
        radius = body.height() / 2.0
        self._paint_shadow_and_surface(painter, body, radius, phase)

        viz_left = body.left() + 18.0
        viz_width = 98.0
        viz_rect = QRectF(viz_left, body.top() + 8.0, viz_width, body.height() - 16.0)
        paint_visualizer(
            painter,
            viz_rect,
            style=self._style_key,
            state=self._state,
            phase=phase,
            rms=self._smooth_rms,
            num_bars=9,
        )

        div_x = viz_left + viz_width + 13.0
        cy = body.center().y()
        div_col = QColor(214, 220, 234, 220) if Palette.is_light() else QColor(46, 54, 82, 200)
        painter.setPen(QPen(div_col, 1.1))
        painter.drawLine(QPointF(div_x, cy - 11.0), QPointF(div_x, cy + 11.0))

        dot_cx = div_x + 17.5
        self._draw_status_dot(painter, dot_cx, cy, phase)

        tx = dot_cx + 12.0
        max_w = max(24.0, body.right() - 18.0 - tx)
        self._draw_crossfading_text(
            painter,
            QRectF(tx, body.top(), max_w, body.height()),
            self._text_font,
            self._text_metrics,
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
        )

    def _paint_compact_capsule(self, painter: QPainter, phase: float) -> None:
        pad = float(self._shadow_pad)
        body = QRectF(pad, pad, self._logical_width - 2 * pad, self._logical_height - 2 * pad)
        radius = body.height() / 2.0
        self._paint_shadow_and_surface(painter, body, radius, phase)

        cy = body.center().y()
        viz_rect = QRectF(body.left() + 14.0, body.top() + 8.0, 62.0, body.height() - 16.0)
        paint_visualizer(
            painter,
            viz_rect,
            style=self._style_key,
            state=self._state,
            phase=phase,
            rms=self._smooth_rms,
            num_bars=7,
        )

        dot_cx = viz_rect.right() + 12.0
        self._draw_status_dot(painter, dot_cx, cy, phase)

        short_map = {
            "listening": "Listening",
            "waking": "Waking…",
            "loading": "Loading…",
            "transcribing": "Transcribing…",
            "done": "Done",
            "error": "Error",
        }
        concise = short_map.get(self._state, self._text)
        tx = dot_cx + 11.0
        max_w = max(20.0, body.right() - 14.0 - tx)
        painter.setFont(self._small_font)
        painter.setPen(QColor(Palette.TEXT_PRIMARY))
        elided = self._small_metrics.elidedText(concise, Qt.TextElideMode.ElideRight, max_w)
        painter.drawText(
            QRectF(tx, body.top(), max_w, body.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            elided,
        )

        # Animated progress sweep along bottom edge during transcribing / loading
        if self._state in ("transcribing", "loading", "waking"):
            clip_path = QPainterPath()
            clip_path.addRoundedRect(body.adjusted(1.0, 1.0, -1.0, -1.0), radius - 1.0, radius - 1.0)
            painter.save()
            painter.setClipPath(clip_path)
            prog = (phase * 0.85) % 1.0
            bar_w = body.width() * 0.36
            bx = body.left() - bar_w + (body.width() + bar_w) * prog
            sweep_grad = QLinearGradient(bx, 0, bx + bar_w, 0)
            sweep_grad.setColorAt(0.0, QColor(124, 108, 240, 0))
            sweep_grad.setColorAt(0.5, QColor(self._cur_accent.red(), self._cur_accent.green(), self._cur_accent.blue(), 220))
            sweep_grad.setColorAt(1.0, QColor(180, 142, 244, 0))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(sweep_grad)
            painter.drawRect(QRectF(bx, body.bottom() - 2.6, bar_w, 2.6))
            painter.restore()

    def _paint_spectrum_dock(self, painter: QPainter, phase: float) -> None:
        pad = float(self._shadow_pad)
        body = QRectF(pad, pad, self._logical_width - 2 * pad, self._logical_height - 2 * pad)
        self._paint_shadow_and_surface(painter, body, 16.0, phase)

        # Header row inside dock
        hdr_top = body.top() + 9.0
        dot_cx = body.left() + 19.0
        self._draw_status_dot(painter, dot_cx, hdr_top + 9.0, phase)

        # Live elapsed timer during listening
        timer_txt = ""
        if self._state in ("listening", "waking"):
            elapsed = max(0, int(time.monotonic() - self._recording_started_at))
            timer_txt = f"{elapsed // 60}:{elapsed % 60:02d}"
        elif self._state == "done":
            timer_txt = "Copied"

        timer_w = 46.0 if timer_txt else 0.0
        tx = dot_cx + 12.0
        max_w = max(40.0, body.right() - 16.0 - timer_w - tx)
        self._draw_crossfading_text(
            painter,
            QRectF(tx, hdr_top, max_w, 18.0),
            self._small_font,
            self._small_metrics,
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
        )

        if timer_txt:
            painter.setFont(self._small_font)
            painter.setPen(QColor(Palette.STATE_READY if self._state == "done" else Palette.TEXT_SECONDARY))
            painter.drawText(
                QRectF(body.right() - 15.0 - timer_w, hdr_top, timer_w, 18.0),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                timer_txt,
            )

        # Recessed spectrum stage well
        well = QRectF(body.left() + 12.0, body.top() + 30.0, body.width() - 24.0, body.height() - 39.0)
        is_light = Palette.is_light()
        painter.setPen(QPen(QColor("#DCE1EE" if is_light else "#1F263A"), 1.0))
        painter.setBrush(QColor(242, 244, 250, 240) if is_light else QColor(11, 14, 22, 225))
        painter.drawRoundedRect(well, 9.0, 9.0)

        paint_visualizer(
            painter,
            well.adjusted(10.0, 0.5, -10.0, -0.5),
            style=self._style_key,
            state=self._state,
            phase=phase,
            rms=max(self._smooth_rms, 0.25 if self._state == "listening" else 0.0),
            num_bars=15,
        )

    def _paint_halo_orb(self, painter: QPainter, phase: float) -> None:
        w = float(self._logical_width)
        orb_d = 72.0
        cx = w / 2.0
        cy = 18.0 + orb_d / 2.0
        r = orb_d / 2.0

        # Acoustic concentric ripple rings reacting to voice RMS
        if self._translucent_ok and self._state in ("listening", "waking"):
            for idx in range(2):
                prog = ((phase * 1.15) + idx * 0.5) % 1.0
                ring_r = r + 3.0 + prog * (7.0 + 7.0 * self._smooth_rms)
                ring_col = QColor(self._cur_accent)
                ring_col.setAlpha(int((1.0 - prog) * (55 + 95 * self._smooth_rms)))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(ring_col, 1.5))
                painter.drawEllipse(QPointF(cx, cy), ring_r, ring_r)

        orb_rect = QRectF(cx - r, cy - r, orb_d, orb_d)
        self._paint_shadow_and_surface(painter, orb_rect, r, phase)

        # Inner radial depth sheen
        inner_grad = QRadialGradient(QPointF(cx, cy - 8.0), r * 0.95)
        tint = QColor(self._cur_accent)
        tint.setAlpha(46 if self._state == "listening" else 28)
        inner_grad.setColorAt(0.0, tint)
        inner_grad.setColorAt(1.0, QColor(14, 17, 26, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(inner_grad)
        painter.drawEllipse(orb_rect.adjusted(2.0, 2.0, -2.0, -2.0))

        # Core state graphic inside the orb
        if self._state in ("transcribing", "loading", "waking"):
            arc_rect = orb_rect.adjusted(8.0, 8.0, -8.0, -8.0)
            deg = (phase * 220.0) % 360.0
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(Palette.ACCENT_COBALT), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawArc(arc_rect, int(-deg * 16), 95 * 16)
            painter.setPen(QPen(QColor(Palette.ACCENT_LAVENDER), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawArc(arc_rect, int(-(deg + 180.0) * 16), 95 * 16)
            paint_visualizer(
                painter,
                orb_rect.adjusted(18.0, 22.0, -18.0, -22.0),
                style=self._style_key,
                state=self._state,
                phase=phase,
                rms=self._smooth_rms,
                num_bars=5,
            )
        elif self._state == "done":
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(Palette.STATE_READY), 2.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            check = QPainterPath()
            check.moveTo(cx - 10.0, cy + 1.0)
            check.lineTo(cx - 3.0, cy + 8.0)
            check.lineTo(cx + 11.0, cy - 8.0)
            painter.drawPath(check)
        else:
            paint_visualizer(
                painter,
                orb_rect.adjusted(13.0, 17.0, -13.0, -17.0),
                style=self._style_key,
                state=self._state,
                phase=phase,
                rms=self._smooth_rms,
                num_bars=7,
            )

        # Compact caption pill below orb
        tag_w = 156.0
        tag_h = 24.0
        tag_rect = QRectF((w - tag_w) / 2.0, cy + r + 9.0, tag_w, tag_h)
        self._paint_shadow_and_surface(painter, tag_rect, tag_h / 2.0, phase)

        tag_labels = {
            "listening": "Listening",
            "waking": "Waking model…",
            "loading": "Loading…",
            "transcribing": "Transcribing…",
            "done": "Done",
            "error": "Error",
        }
        caption = tag_labels.get(self._state, self._text)
        painter.setFont(self._small_font)
        elided = self._small_metrics.elidedText(caption, Qt.TextElideMode.ElideRight, tag_w - 30.0)
        text_w = self._small_metrics.horizontalAdvance(elided)
        total_w = 7.0 + 7.0 + text_w
        sx = tag_rect.center().x() - total_w / 2.0
        self._draw_status_dot(painter, sx + 3.5, tag_rect.center().y(), phase)
        painter.setPen(QColor(Palette.TEXT_PRIMARY))
        painter.drawText(
            QRectF(sx + 14.0, tag_rect.top(), text_w + 4.0, tag_rect.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            elided,
        )

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self._translucent_ok:
            painter.setOpacity(self._anim_opacity)

        cx = self._logical_width / 2.0
        cy = self._logical_height / 2.0
        if abs(self._anim_scale - 1.0) > 0.002:
            painter.translate(cx, cy)
            painter.scale(self._anim_scale, self._anim_scale)
            painter.translate(-cx, -cy)

        phase = time.monotonic() - self._t0
        if self._overlay_style == "compact_capsule":
            self._paint_compact_capsule(painter, phase)
        elif self._overlay_style == "spectrum_dock":
            self._paint_spectrum_dock(painter, phase)
        elif self._overlay_style == "halo_orb":
            self._paint_halo_orb(painter, phase)
        else:
            self._paint_aurora_pill(painter, phase)

        painter.end()
