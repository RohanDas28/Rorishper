"""High-performance QPainter audio visualizer preserving all three Rorishper styles."""

from __future__ import annotations

import math
import time
from functools import lru_cache

import numpy as np
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from rorishper.ui.styles.theme import Palette


@lru_cache(maxsize=32)
def _cached_wave_grid(
    width_px: int, style: str, num_pts: int = 120
) -> tuple[np.ndarray, np.ndarray]:
    """Precompute normalized X offsets and Hann-like boundary envelope for a given width."""
    w = max(40, int(width_px))
    pts = max(32, min(w // 2, num_pts))
    xs = np.linspace(0.0, float(w), pts)
    power = 1.18 if style == "ribbon" else 1.32
    env = (0.5 * (1.0 - np.cos(2.0 * np.pi * xs / float(w)))) ** power
    return xs, env


@lru_cache(maxsize=16)
def _cached_bar_colors(num_bars: int, c0: str, c1: str, c2: str) -> tuple[QColor, ...]:
    c_start = QColor(c0)
    c_mid = QColor(c1)
    c_end = QColor(c2)
    colors: list[QColor] = []
    for i in range(num_bars):
        t = i / max(1, num_bars - 1)
        if t < 0.5:
            u = t * 2.0
            colors.append(_lerp_color(c_start, c_mid, u))
        else:
            u = (t - 0.5) * 2.0
            colors.append(_lerp_color(c_mid, c_end, u))
    return tuple(colors)


def _lerp_color(a: QColor, b: QColor, t: float) -> QColor:
    u = max(0.0, min(1.0, t))
    return QColor(
        round(a.red() + (b.red() - a.red()) * u),
        round(a.green() + (b.green() - a.green()) * u),
        round(a.blue() + (b.blue() - a.blue()) * u),
        round(a.alpha() + (b.alpha() - a.alpha()) * u),
    )


def paint_visualizer(
    painter: QPainter,
    rect: QRectF,
    style: str,
    state: str,
    phase: float,
    rms: float,
    num_bars: int = 13,
) -> None:
    """Draw anti-aliased audio visualizer directly via QPainter (zero PIL allocation)."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    vx = rect.left()
    vw = max(40.0, rect.width())
    cy = rect.center().y()
    max_amp = max(8.0, rect.height() * 0.44)

    # Restrained state-driven tint blend
    is_sleeping = state == "sleeping"
    is_error = state == "error"
    is_loading = state in ("loading", "waking")
    is_listening = state == "listening"
    is_transcribing = state == "transcribing"

    if style == "bars":
        bar_w = max(3.6, min(6.5, vw / (num_bars * 2.15)))
        gap = (vw - num_bars * bar_w) / max(1, num_bars - 1)
        max_h = max_amp * 1.72
        colors = _cached_bar_colors(
            num_bars,
            Palette.ACCENT_COBALT,
            Palette.ACCENT_PRIMARY,
            Palette.ACCENT_LAVENDER,
        )

        for i in range(num_bars):
            bx = vx + i * (bar_w + gap)
            env = math.sin((i + 1) / (num_bars + 1) * math.pi)

            if is_listening:
                osc = math.sin(phase * 6.8 + i * 0.68) * 0.28 + 0.72
                h_val = max(bar_w * 1.15, max_h * (0.20 + 0.80 * rms) * env * osc)
                base_col = colors[i]
            elif is_transcribing or is_loading:
                osc = math.sin(phase * 5.0 - i * 0.50) * 0.34 + 0.66
                h_val = max(bar_w * 1.15, max_h * 0.52 * env * osc)
                base_col = QColor(Palette.STATE_LOADING) if is_loading else colors[i]
            elif state == "done":
                h_val = max(bar_w * 1.1, max_h * 0.30 * env)
                base_col = QColor(Palette.STATE_READY)
            elif is_sleeping:
                osc = math.sin(phase * 1.2 + i * 0.25) * 0.08 + 0.92
                h_val = max(bar_w, max_h * 0.14 * env * osc)
                base_col = QColor(Palette.STATE_SLEEPING)
            elif is_error:
                h_val = max(bar_w, max_h * 0.18 * env)
                base_col = QColor(Palette.STATE_ERROR)
            else:  # ready calm breathing
                osc = math.sin(phase * 2.1 + i * 0.38) * 0.16 + 0.84
                h_val = max(bar_w * 1.05, max_h * 0.24 * env * osc)
                base_col = colors[i]

            if is_listening and rms > 0.08:
                glow = QColor(base_col)
                glow.setAlpha(int(48 + 56 * rms))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(glow)
                painter.drawRoundedRect(
                    QRectF(bx - 1.5, cy - h_val / 2.0 - 1.5, bar_w + 3.0, h_val + 3.0),
                    (bar_w + 3.0) / 2.0,
                    (bar_w + 3.0) / 2.0,
                )

            bar_rect = QRectF(bx, cy - h_val / 2.0, bar_w, h_val)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(base_col)
            painter.drawRoundedRect(bar_rect, bar_w / 2.0, bar_w / 2.0)

            sheen_h = max(2.5, h_val * 0.30)
            sheen = QColor(246, 248, 255, 110 if is_listening else 65)
            painter.setBrush(sheen)
            painter.drawRoundedRect(
                QRectF(bx + 0.9, cy - sheen_h / 2.0, max(1.2, bar_w - 1.8), sheen_h),
                bar_w / 2.0,
                bar_w / 2.0,
            )

    elif style == "ribbon":
        xs, env = _cached_wave_grid(int(round(vw)), "ribbon")
        if is_listening:
            energy = 0.20 + 0.80 * rms
        elif is_transcribing or is_loading:
            energy = 0.44 + 0.12 * math.sin(phase * 4.4)
        elif state == "done":
            energy = 0.22
        elif is_sleeping:
            energy = 0.12
        elif is_error:
            energy = 0.16
        else:
            energy = 0.28 + 0.05 * math.sin(phase * 1.9)

        y_top = cy + np.sin(xs * 0.044 + phase * 4.0) * max_amp * energy * env
        y_bot = (
            cy + np.sin(xs * 0.044 + phase * 4.0 + 1.25) * max_amp * energy * env * 0.70
        )

        top_path = QPainterPath()
        poly_path = QPainterPath()
        top_path.moveTo(vx + float(xs[0]), float(y_top[0]))
        poly_path.moveTo(vx + float(xs[0]), float(y_top[0]))
        for idx in range(1, len(xs)):
            px = vx + float(xs[idx])
            py = float(y_top[idx])
            top_path.lineTo(px, py)
            poly_path.lineTo(px, py)
        for idx in range(len(xs) - 1, -1, -1):
            poly_path.lineTo(vx + float(xs[idx]), float(y_bot[idx]))
        poly_path.closeSubpath()

        fill_grad = QLinearGradient(vx, cy - max_amp, vx + vw, cy + max_amp)
        if is_loading:
            fill_grad.setColorAt(0.0, QColor(240, 168, 66, 70))
            fill_grad.setColorAt(1.0, QColor(180, 142, 244, 55))
        elif is_error:
            fill_grad.setColorAt(0.0, QColor(239, 100, 97, 70))
            fill_grad.setColorAt(1.0, QColor(124, 108, 240, 40))
        elif is_sleeping:
            fill_grad.setColorAt(0.0, QColor(110, 119, 141, 45))
            fill_grad.setColorAt(1.0, QColor(110, 119, 141, 30))
        else:
            fill_grad.setColorAt(0.0, QColor(99, 132, 245, 78))
            fill_grad.setColorAt(0.5, QColor(124, 108, 240, 92))
            fill_grad.setColorAt(1.0, QColor(180, 142, 244, 72))

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill_grad)
        painter.drawPath(poly_path)

        stroke_grad = QLinearGradient(vx, cy, vx + vw, cy)
        if is_loading:
            stroke_grad.setColorAt(0.0, QColor(Palette.STATE_LOADING))
            stroke_grad.setColorAt(1.0, QColor(Palette.ACCENT_LAVENDER))
        elif is_error:
            stroke_grad.setColorAt(0.0, QColor(Palette.STATE_ERROR))
            stroke_grad.setColorAt(1.0, QColor(Palette.ACCENT_PRIMARY))
        elif state == "done":
            stroke_grad.setColorAt(0.0, QColor(Palette.STATE_READY))
            stroke_grad.setColorAt(1.0, QColor(Palette.ACCENT_COBALT))
        elif is_sleeping:
            stroke_grad.setColorAt(0.0, QColor(Palette.STATE_SLEEPING))
            stroke_grad.setColorAt(1.0, QColor("#535B70"))
        else:
            stroke_grad.setColorAt(0.0, QColor(Palette.ACCENT_COBALT))
            stroke_grad.setColorAt(0.5, QColor(Palette.ACCENT_PRIMARY))
            stroke_grad.setColorAt(1.0, QColor(Palette.ACCENT_LAVENDER))

        # Subtle soft halo behind main ribbon crest
        halo_pen = QPen(
            stroke_grad,
            4.4,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
        painter.setOpacity(0.24 if not is_sleeping else 0.10)
        painter.setPen(halo_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(top_path)

        painter.setOpacity(1.0)
        core_pen = QPen(
            stroke_grad,
            2.1,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
        painter.setPen(core_pen)
        painter.drawPath(top_path)

    else:  # Waveform (Audio-style)
        xs, env = _cached_wave_grid(int(round(vw)), "waveform")
        if is_listening:
            energy = 0.22 + 0.78 * rms
        elif is_transcribing or is_loading:
            energy = 0.42 + 0.14 * math.sin(phase * 4.0)
        elif state == "done":
            energy = 0.22
        elif is_sleeping:
            energy = 0.11
        elif is_error:
            energy = 0.15
        else:
            energy = 0.28 + 0.08 * math.sin(phase * 2.1)

        k = 2.0 * math.pi / vw * 2.9
        w_fill = np.sin(xs * k + phase * 3.8) * np.cos(xs * k * 0.5 - phase * 2.2)
        y_fill_top = cy + w_fill * max_amp * energy * env
        y_fill_bot = cy - (y_fill_top - cy) * 0.62

        fill_path = QPainterPath()
        fill_path.moveTo(vx + float(xs[0]), float(y_fill_top[0]))
        for idx in range(1, len(xs)):
            fill_path.lineTo(vx + float(xs[idx]), float(y_fill_top[idx]))
        for idx in range(len(xs) - 1, -1, -1):
            fill_path.lineTo(vx + float(xs[idx]), float(y_fill_bot[idx]))
        fill_path.closeSubpath()

        painter.setPen(Qt.PenStyle.NoPen)
        fill_color = QColor(Palette.ACCENT_PRIMARY)
        fill_color.setAlpha(46 if is_listening else 30)
        painter.setBrush(fill_color)
        painter.drawPath(fill_path)

        # Harmonic secondary wave
        w_acc = np.sin(xs * k * 1.32 + phase * 5.4 + 1.2) * env
        y_acc = cy + w_acc * max_amp * energy * 0.74
        acc_path = QPainterPath()
        acc_path.moveTo(vx + float(xs[0]), float(y_acc[0]))
        for idx in range(1, len(xs)):
            acc_path.lineTo(vx + float(xs[idx]), float(y_acc[idx]))

        acc_color = QColor(
            Palette.STATE_SLEEPING if is_sleeping else Palette.ACCENT_LAVENDER
        )
        acc_color.setAlpha(155 if not is_sleeping else 85)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(
            QPen(
                acc_color,
                1.5,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
        )
        painter.drawPath(acc_path)

        # Primary waveform curve
        w_main = np.sin(xs * k - phase * 4.4) * env
        y_main = cy + w_main * max_amp * energy * 1.02
        main_path = QPainterPath()
        main_path.moveTo(vx + float(xs[0]), float(y_main[0]))
        for idx in range(1, len(xs)):
            main_path.lineTo(vx + float(xs[idx]), float(y_main[idx]))

        stroke_grad = QLinearGradient(vx, cy, vx + vw, cy)
        if is_loading:
            stroke_grad.setColorAt(0.0, QColor(Palette.STATE_LOADING))
            stroke_grad.setColorAt(1.0, QColor(Palette.ACCENT_LAVENDER))
        elif is_error:
            stroke_grad.setColorAt(0.0, QColor(Palette.STATE_ERROR))
            stroke_grad.setColorAt(1.0, QColor(Palette.ACCENT_PRIMARY))
        elif state == "done":
            stroke_grad.setColorAt(0.0, QColor(Palette.STATE_READY))
            stroke_grad.setColorAt(1.0, QColor(Palette.ACCENT_COBALT))
        elif is_sleeping:
            stroke_grad.setColorAt(0.0, QColor(Palette.STATE_SLEEPING))
            stroke_grad.setColorAt(1.0, QColor("#535B70"))
        else:
            stroke_grad.setColorAt(0.0, QColor(Palette.ACCENT_COBALT))
            stroke_grad.setColorAt(0.5, QColor(Palette.ACCENT_PRIMARY))
            stroke_grad.setColorAt(1.0, QColor(Palette.ACCENT_LAVENDER))

        painter.setOpacity(0.24 if not is_sleeping else 0.10)
        painter.setPen(
            QPen(
                stroke_grad,
                4.6,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
        )
        painter.drawPath(main_path)

        painter.setOpacity(1.0)
        painter.setPen(
            QPen(
                stroke_grad,
                2.2,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
        )
        painter.drawPath(main_path)

    painter.restore()


class AudioVisualizerWidget(QWidget):
    """Smooth 60 FPS QPainter audio visualizer widget with monotonic clock & automatic idle pause."""

    def __init__(self, parent: QWidget | None = None, num_bars: int = 17):
        super().__init__(parent)
        self._style_key: str = "waveform"
        self._state: str = "loading"
        self._target_rms: float = 0.0
        self._smooth_rms: float = 0.0
        self._num_bars = num_bars
        self._t0 = time.monotonic()
        self._last_tick = self._t0
        self._rendering_enabled = True

        self.setMinimumHeight(84)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, False)

        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._on_tick)
        self._update_timer_cadence()

    def set_style_key(self, style_key: str) -> None:
        if style_key != self._style_key:
            self._style_key = style_key
            self.update()

    def set_state(self, state: str) -> None:
        if state != self._state:
            self._state = state
            self._update_timer_cadence()
            self.update()

    def set_rms(self, rms: float) -> None:
        self._target_rms = max(0.0, min(1.0, float(rms)))

    def set_active_rendering(self, enabled: bool) -> None:
        self._rendering_enabled = bool(enabled)
        self._update_timer_cadence()
        if enabled:
            self.update()

    def _should_run_high_fps(self) -> bool:
        return (
            self._state in ("listening", "transcribing", "loading", "waking")
            or self._smooth_rms > 0.004
        )

    def _update_timer_cadence(self) -> None:
        if not self._rendering_enabled or not self.isVisible():
            if self._timer.isActive():
                self._timer.stop()
            return

        if self._state in ("sleeping", "error") and self._smooth_rms <= 0.004:
            # Calm static/low-power cadence when sleeping or error
            if self._timer.isActive():
                self._timer.stop()
            return

        interval = (
            33
            if (Palette.REDUCED_MOTION and self._should_run_high_fps())
            else (
                120
                if Palette.REDUCED_MOTION
                else (16 if self._should_run_high_fps() else 45)
            )
        )
        if not self._timer.isActive() or self._timer.interval() != interval:
            self._timer.start(interval)

    def _on_tick(self) -> None:
        if not self._rendering_enabled or not self.isVisible():
            self._timer.stop()
            return
        now = time.monotonic()
        dt = max(0.004, min(0.1, now - self._last_tick))
        self._last_tick = now

        target = self._target_rms if self._state == "listening" else 0.0
        rate = 18.0 if target > self._smooth_rms else 9.0
        alpha = 1.0 - math.exp(-rate * dt)
        self._smooth_rms += (target - self._smooth_rms) * alpha
        if self._smooth_rms < 0.001 and target == 0.0:
            self._smooth_rms = 0.0

        self._update_timer_cadence()
        self.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._last_tick = time.monotonic()
        self._update_timer_cadence()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._timer.stop()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        rect = QRectF(self.rect()).adjusted(10.0, 8.0, -10.0, -8.0)
        phase = time.monotonic() - self._t0
        paint_visualizer(
            painter,
            rect,
            style=self._style_key,
            state=self._state,
            phase=phase,
            rms=self._smooth_rms,
            num_bars=self._num_bars,
        )
        painter.end()
