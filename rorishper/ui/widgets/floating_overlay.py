"""Frameless, translucent, liquid-crystal floating recording indicator with 8 styles & smooth animations."""

from __future__ import annotations

import math
import time

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QAction,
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
from PySide6.QtWidgets import QMenu, QWidget

from rorishper.platform.win32 import (
    apply_overlay_window_styles,
    is_dwm_composition_enabled,
)
from rorishper.ui.styles.theme import Palette, ui_font
from rorishper.ui.widgets.audio_visualizer import paint_visualizer

_STYLE_DIMENSIONS: dict[str, tuple[int, int]] = {
    "aurora_pill": (414, 74),
    "compact_capsule": (244, 62),
    "spectrum_dock": (364, 96),
    "halo_orb": (196, 138),
    "liquid_prism": (428, 78),
    "crystal_notch": (308, 60),
    "pulse_ring": (176, 132),
    "glass_bar": (468, 68),
}


def _lerp_color(a: QColor, b: QColor, t: float) -> QColor:
    u = max(0.0, min(1.0, t))
    return QColor(
        round(a.red() + (b.red() - a.red()) * u),
        round(a.green() + (b.green() - a.green()) * u),
        round(a.blue() + (b.blue() - a.blue()) * u),
        round(a.alpha() + (b.alpha() - a.alpha()) * u),
    )


def resolve_screen_for_name(screen_name: str = "") -> object | None:
    screens = QGuiApplication.screens()
    if screen_name:
        for scr in screens:
            if scr.name() == screen_name:
                return scr
    return QGuiApplication.primaryScreen()


def clamp_point_to_screen(
    pos: QPoint, width: int, height: int, screen_name: str = ""
) -> tuple[QPoint, str]:
    """Ensure a floating widget position stays comfortably inside available screen bounds."""
    screens = QGuiApplication.screens()
    target_scr = None
    for scr in screens:
        if screen_name and scr.name() == screen_name:
            target_scr = scr
            break
    if target_scr is None:
        center = QPoint(pos.x() + width // 2, pos.y() + height // 2)
        for scr in screens:
            if scr.availableGeometry().contains(center):
                target_scr = scr
                break
    if target_scr is None:
        target_scr = QGuiApplication.primaryScreen()
    if target_scr is None:
        return pos, ""
    avail = target_scr.availableGeometry()
    x = max(avail.left() + 6, min(avail.right() - width - 6, pos.x()))
    y = max(avail.top() + 6, min(avail.bottom() - height - 6, pos.y()))
    return QPoint(x, y), target_scr.name()


def snap_point_to_screen_edges(
    pos: QPoint, width: int, height: int, snap_dist: int = 16
) -> tuple[QPoint, str]:
    """Magnetically snap a dragged floating widget to the nearest monitor edges."""
    center = QPoint(pos.x() + width // 2, pos.y() + height // 2)
    target_scr = QGuiApplication.primaryScreen()
    for scr in QGuiApplication.screens():
        if scr.availableGeometry().contains(center):
            target_scr = scr
            break
    if target_scr is None:
        return pos, ""
    avail: QRect = target_scr.availableGeometry()
    x, y = pos.x(), pos.y()
    margin = 16
    if abs(x - (avail.left() + margin)) <= snap_dist:
        x = avail.left() + margin
    elif abs((x + width) - (avail.right() - margin)) <= snap_dist:
        x = avail.right() - width - margin
    elif abs((x + width // 2) - avail.center().x()) <= snap_dist:
        x = avail.center().x() - width // 2

    if abs(y - (avail.top() + margin)) <= snap_dist:
        y = avail.top() + margin
    elif abs((y + height) - (avail.bottom() - margin)) <= snap_dist:
        y = avail.bottom() - height - margin
    return clamp_point_to_screen(QPoint(x, y), width, height, target_scr.name())


class FloatingOverlay(QWidget):
    """Translucent always-on-top indicator supporting 4 styles, multi-monitor snap, scale, and element toggles."""

    position_committed = Signal(int, int, str)  # x, y, screen_name
    style_change_requested = Signal(str)
    open_widget_settings_requested = Signal()
    hide_widget_requested = Signal()

    def __init__(self, force_opaque_fallback: bool = False):
        super().__init__(None)
        self._overlay_style = "aurora_pill"
        self._overlay_position = "bottom_center"
        self._custom_pos: QPoint | None = None
        self._screen_name: str = ""
        self._scale: float = 1.0
        self._opacity_setting: float = 0.96
        self._always_on_top: bool = True
        self._show_border: bool = True
        self._background_style: str = "liquid"  # "liquid" | "acrylic" | "frosted" | "solid" | "translucent"
        self._ripple_progress: float = 1.0
        self._accent_override: str = ""
        self._anim_style_override: str = ""
        self._compact_mode: bool = False
        self._click_through: bool = True
        self._reposition_unlocked: bool = False
        self._elem_visualizer: bool = True
        self._elem_status_text: bool = True
        self._elem_timer: bool = True

        self._base_w, self._base_h = _STYLE_DIMENSIONS[self._overlay_style]
        self._logical_width = self._base_w
        self._logical_height = self._base_h
        self._shadow_pad = 12

        self._text = "Listening · release to finish"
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
        self._translucent_ok = (
            not force_opaque_fallback
        ) and is_dwm_composition_enabled()
        self._drag_offset: QPoint | None = None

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
        self.setAttribute(
            Qt.WidgetAttribute.WA_TranslucentBackground, self._translucent_ok
        )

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

    def _effective_click_through(self) -> bool:
        return self._click_through and not self._reposition_unlocked

    def _apply_win32_styles(self) -> None:
        ct = self._effective_click_through()
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, ct)
        if self.isVisible():
            apply_overlay_window_styles(
                int(self.winId()),
                click_through=ct,
                always_on_top=self._always_on_top,
            )

    def set_reposition_unlocked(self, unlocked: bool) -> None:
        self._reposition_unlocked = bool(unlocked)
        self.setCursor(
            Qt.CursorShape.SizeAllCursor if unlocked else Qt.CursorShape.ArrowCursor
        )
        self._apply_win32_styles()
        self.update()

    def apply_widget_config(self, cfg: dict, app_anim_key: str = "waveform") -> None:
        style_raw = str(cfg.get("style", "Aurora Pill")).lower()
        if "compact" in style_raw:
            style_key = "compact_capsule"
        elif "dock" in style_raw or "spectrum" in style_raw:
            style_key = "spectrum_dock"
        elif "orb" in style_raw or "halo" in style_raw:
            style_key = "halo_orb"
        elif "prism" in style_raw or "liquid" in style_raw:
            style_key = "liquid_prism"
        elif "notch" in style_raw or "island" in style_raw:
            style_key = "crystal_notch"
        elif "ring" in style_raw or "pulse" in style_raw:
            style_key = "pulse_ring"
        elif "glass bar" in style_raw or "cinema" in style_raw:
            style_key = "glass_bar"
        else:
            style_key = "aurora_pill"

        self._scale = max(0.75, min(1.5, float(cfg.get("scale", 1.0))))
        self._opacity_setting = max(0.4, min(1.0, float(cfg.get("opacity", 0.96))))
        self._always_on_top = bool(cfg.get("always_on_top", True))
        self._show_border = bool(cfg.get("show_border", True))
        self._background_style = str(cfg.get("background_style", "liquid")).lower()
        self._accent_override = str(cfg.get("accent_color", "") or "")
        anim_raw = str(cfg.get("animation_style", "") or "").lower()
        if "bar" in anim_raw or "capsule" in anim_raw:
            self._anim_style_override = "bars"
        elif "ribbon" in anim_raw:
            self._anim_style_override = "ribbon"
        elif "wave" in anim_raw:
            self._anim_style_override = "waveform"
        else:
            self._anim_style_override = ""
        self._style_key = self._anim_style_override or app_anim_key

        self._compact_mode = bool(cfg.get("compact_mode", False))
        self._click_through = bool(cfg.get("click_through", True))
        elems = cfg.get("elements") or {}
        self._elem_visualizer = bool(elems.get("visualizer", True))
        self._elem_status_text = bool(elems.get("status_text", True))
        self._elem_timer = bool(elems.get("timer", True))

        self._screen_name = str(cfg.get("screen_name", "") or "")
        pos = cfg.get("custom_pos")
        if isinstance(pos, (list, tuple)) and len(pos) == 2:
            self._custom_pos = QPoint(int(pos[0]), int(pos[1]))
        else:
            self._custom_pos = None

        self._overlay_position = str(cfg.get("position_anchor", "bottom_center"))
        self._overlay_style = style_key
        self._recompute_dimensions()
        self._apply_win32_styles()
        if self.isVisible():
            self._base_pos = self._compute_anchor_position()
            self.move(
                self._base_pos.x(), int(round(self._base_pos.y() + self._slide_offset))
            )
            self.update()

    def _recompute_dimensions(self) -> None:
        bw, bh = _STYLE_DIMENSIONS[self._overlay_style]
        if self._compact_mode and self._overlay_style == "aurora_pill":
            bw = 332
        self._base_w, self._base_h = bw, bh
        self._logical_width = max(120, int(round(bw * self._scale)))
        self._logical_height = max(48, int(round(bh * self._scale)))
        self.setFixedSize(self._logical_width, self._logical_height)
        if not self._translucent_ok:
            self._apply_opaque_mask()

    def _slide_direction(self) -> float:
        return -1.0 if self._overlay_position == "top_center" else 1.0

    def _min_scale(self) -> float:
        return 0.78 if self._overlay_style in ("halo_orb", "pulse_ring") else 0.90

    def _apply_opaque_mask(self) -> None:
        pad = float(self._shadow_pad)
        w = float(self._base_w)
        h = float(self._base_h)
        s = self._scale

        if self._overlay_style in ("halo_orb", "pulse_ring"):
            orb_d = int(round(72 * s))
            orb_x = int(round((w * s - orb_d) / 2.0))
            orb_y = int(round(18 * s))
            region = QRegion(orb_x, orb_y, orb_d, orb_d, QRegion.RegionType.Ellipse)
            tag_rect = QRectF(
                (w - 156.0) * s / 2.0, orb_y + orb_d + 9.0 * s, 156.0 * s, 24.0 * s
            )
            tag_path = QPainterPath()
            tag_path.addRoundedRect(tag_rect, 12.0 * s, 12.0 * s)
            region = region.united(QRegion(tag_path.toFillPolygon().toPolygon()))
            self.setMask(region)
            return

        body = QRectF(pad * s, pad * s, (w - 2 * pad) * s, (h - 2 * pad) * s)
        if self._overlay_style == "spectrum_dock":
            rad = 16.0 * s
        elif self._overlay_style == "liquid_prism":
            rad = 18.0 * s
        elif self._overlay_style == "crystal_notch":
            rad = body.height() * 0.46
        else:
            rad = body.height() / 2.0
        path = QPainterPath()
        path.addRoundedRect(body, rad, rad)
        self.setMask(QRegion(path.toFillPolygon().toPolygon()))

    def set_overlay_style(self, overlay_style_key: str) -> None:
        key = (
            overlay_style_key
            if overlay_style_key in _STYLE_DIMENSIONS
            else "aurora_pill"
        )
        if key == self._overlay_style:
            return
        self._overlay_style = key
        self._recompute_dimensions()
        if self.isVisible():
            self._base_pos = self._compute_anchor_position()
            self.move(
                self._base_pos.x(), int(round(self._base_pos.y() + self._slide_offset))
            )
            self.update()

    def set_overlay_position(self, position_key: str) -> None:
        if position_key not in (
            "bottom_center",
            "top_center",
            "bottom_right",
            "custom",
        ):
            position_key = "bottom_center"
        self._overlay_position = position_key
        if self.isVisible():
            self._base_pos = self._compute_anchor_position()
            self.move(
                self._base_pos.x(), int(round(self._base_pos.y() + self._slide_offset))
            )

    def set_rms(self, rms: float) -> None:
        self._target_rms = max(0.0, min(1.0, float(rms)))

    def set_style_key(self, style_key: str) -> None:
        self._style_key = self._anim_style_override or style_key
        if self.isVisible():
            self.update()

    def _compute_anchor_position(self) -> QPoint:
        if self._overlay_position == "custom" and self._custom_pos is not None:
            clamped, _ = clamp_point_to_screen(
                self._custom_pos,
                self._logical_width,
                self._logical_height,
                self._screen_name,
            )
            return clamped
        screen = resolve_screen_for_name(self._screen_name)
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
        if mode != prev_state or not self.isVisible():
            self._ripple_progress = 0.0
        self._style_key = self._anim_style_override or style_key
        self._preview_active = preview

        accent_col = self._accent_override or Palette.STATE_COLORS.get(
            mode, Palette.ACCENT_PRIMARY
        )
        if mode in ("error", "done", "loading", "waking"):
            accent_col = Palette.STATE_COLORS.get(mode, accent_col)
        self._target_accent = QColor(accent_col)

        if mode in ("listening", "waking") and (
            prev_state not in ("listening", "waking") or not self.isVisible()
        ):
            self._recording_started_at = time.monotonic()

        was_hidden = (not self.isVisible()) or self._fading_out
        self._fading_out = False

        if was_hidden:
            self._base_pos = self._compute_anchor_position()
            if not self.isVisible():
                self._cur_accent = QColor(self._target_accent)
                if Palette.REDUCED_MOTION:
                    self._anim_opacity = 1.0
                    self._anim_scale = 1.0
                    self._slide_offset = 0.0
                else:
                    self._anim_opacity = 0.0
                    self._anim_scale = self._min_scale()
                    self._slide_offset = 14.0 * self._slide_direction()
                self.move(
                    self._base_pos.x(),
                    int(round(self._base_pos.y() + self._slide_offset)),
                )
                self.show()
                self._apply_win32_styles()
            else:
                self._apply_win32_styles()

            if not Palette.REDUCED_MOTION:
                self._fade_anim.stop()
                self._fade_anim.setDuration(260)
                self._fade_anim.setEasingCurve(QEasingCurve.Type.OutBack)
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
        if self._reposition_unlocked:
            return
        self._hide_timer.stop()
        if not self.isVisible() or self._fading_out:
            return
        if Palette.REDUCED_MOTION:
            self.hide_immediate()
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
        raw_p = float(value)
        p = max(0.0, min(1.0, raw_p))
        self._anim_opacity = p
        min_s = self._min_scale()
        # Allow subtle OutBack spring overshoot on scale when entering
        self._anim_scale = min_s + (1.0 - min_s) * raw_p
        dist = 10.0 if self._fading_out else 16.0
        self._slide_offset = (1.0 - raw_p) * dist * self._slide_direction()
        self.move(
            self._base_pos.x(), int(round(self._base_pos.y() + self._slide_offset))
        )
        if not self._translucent_ok:
            self.setWindowOpacity(p * self._opacity_setting)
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

        color_alpha = 1.0 - math.exp(-12.0 * dt)
        self._cur_accent = _lerp_color(
            self._cur_accent, self._target_accent, color_alpha
        )
        if self._text_blend < 1.0:
            self._text_blend = min(1.0, self._text_blend + dt * 7.5)
        if self._ripple_progress < 1.0:
            self._ripple_progress = min(1.0, self._ripple_progress + dt * 2.1)

        self.update()

    def mousePressEvent(self, event) -> None:
        if (
            event.button() == Qt.MouseButton.LeftButton
            and not self._effective_click_through()
        ):
            self._drag_offset = event.globalPosition().toPoint() - self.pos()
            event.accept()
            return
        if (
            event.button() == Qt.MouseButton.RightButton
            and not self._effective_click_through()
        ):
            self._show_context_menu(event.globalPosition().toPoint())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_offset is not None and (
            event.buttons() & Qt.MouseButton.LeftButton
        ):
            target = event.globalPosition().toPoint() - self._drag_offset
            self.move(target)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if (
            self._drag_offset is not None
            and event.button() == Qt.MouseButton.LeftButton
        ):
            self._drag_offset = None
            snapped, scr_name = snap_point_to_screen_edges(
                self.pos(), self._logical_width, self._logical_height
            )
            self._custom_pos = snapped
            self._screen_name = scr_name
            self._overlay_position = "custom"
            self._base_pos = snapped
            self.move(snapped)
            self.position_committed.emit(snapped.x(), snapped.y(), scr_name)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _show_context_menu(self, global_pos: QPoint) -> None:
        menu = QMenu(self)
        key_map = {
            "Aurora Pill": "aurora_pill",
            "Compact Capsule": "compact_capsule",
            "Spectrum Dock": "spectrum_dock",
            "Halo Orb": "halo_orb",
            "Liquid Prism": "liquid_prism",
            "Crystal Notch": "crystal_notch",
            "Pulse Ring": "pulse_ring",
            "Glass Bar": "glass_bar",
        }
        for label, key in key_map.items():
            act = QAction(label, menu)
            act.setCheckable(True)
            act.setChecked(self._overlay_style == key)
            act.triggered.connect(
                lambda _=False, s=label: self.style_change_requested.emit(s)
            )
            menu.addAction(act)
        menu.addSeparator()
        cfg_act = QAction("Widget Settings…", menu)
        cfg_act.triggered.connect(self.open_widget_settings_requested.emit)
        menu.addAction(cfg_act)
        hide_act = QAction("Hide Indicator", menu)
        hide_act.triggered.connect(self.hide_widget_requested.emit)
        menu.addAction(hide_act)
        menu.exec(global_pos)

    def _paint_shadow_and_surface(
        self,
        painter: QPainter,
        body_rect: QRectF,
        radius: float,
        phase: float,
    ) -> None:
        is_light = Palette.is_light()
        bg_style = self._background_style
        if self._translucent_ok:
            rms_boost = self._smooth_rms * 24.0 if self._state == "listening" else 0.0
            shadow_rgb = (22, 30, 52) if is_light else (4, 6, 12)
            for spread, alpha in (
                (6.0, 9 if is_light else 14),
                (3.5, 16 if is_light else 26),
                (1.4, 24 if is_light else 42),
            ):
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(*shadow_rgb, alpha))
                painter.drawRoundedRect(
                    body_rect.adjusted(-spread, -spread + 1.5, spread, spread + 2.8),
                    radius + spread,
                    radius + spread,
                )
            if self._state in ("listening", "transcribing", "refining", "done"):
                halo = QColor(self._cur_accent)
                halo.setAlpha(int(20 + rms_boost))
                painter.setBrush(halo)
                painter.drawRoundedRect(
                    body_rect.adjusted(-3.0, -3.0, 3.0, 3.0),
                    radius + 3.0,
                    radius + 3.0,
                )
            # Expanding liquid ripple wave on state transitions
            if self._ripple_progress < 0.99 and not Palette.REDUCED_MOTION:
                rp = self._ripple_progress
                exp = 2.0 + rp * 10.5
                rcol = QColor(self._cur_accent)
                rcol.setAlpha(int((1.0 - rp) * 105))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(rcol, 1.8 * (1.0 - rp * 0.5)))
                painter.drawRoundedRect(
                    body_rect.adjusted(-exp, -exp, exp, exp),
                    radius + exp,
                    radius + exp,
                )

        if not self._translucent_ok or bg_style == "solid":
            fill_alpha = 255
        elif bg_style == "translucent":
            fill_alpha = 185
        elif bg_style == "acrylic":
            fill_alpha = 218
        elif bg_style == "liquid":
            fill_alpha = 212
        else:  # frosted
            fill_alpha = 236

        clip = QPainterPath()
        clip.addRoundedRect(body_rect, radius, radius)

        painter.setPen(Qt.PenStyle.NoPen)
        if bg_style in ("liquid", "acrylic") and self._translucent_ok:
            surf = QLinearGradient(
                body_rect.left(), body_rect.top(), body_rect.right(), body_rect.bottom()
            )
            if is_light:
                surf.setColorAt(0.0, QColor(255, 255, 255, min(252, fill_alpha + 24)))
                surf.setColorAt(0.55, QColor(244, 248, 255, fill_alpha))
                surf.setColorAt(1.0, QColor(232, 239, 252, max(160, fill_alpha - 16)))
            else:
                surf.setColorAt(0.0, QColor(32, 40, 66, min(245, fill_alpha + 14)))
                surf.setColorAt(0.5, QColor(16, 22, 38, fill_alpha))
                surf.setColorAt(1.0, QColor(12, 16, 28, min(245, fill_alpha + 8)))
            painter.setBrush(surf)
            painter.drawRoundedRect(body_rect, radius, radius)

            # Subtle chromatic liquid sheen inside the glass
            painter.save()
            painter.setClipPath(clip)
            ca = QColor(self._cur_accent)
            ca.setAlpha(34 if self._state == "listening" else 20)
            cx = body_rect.left() + body_rect.width() * (
                0.5 + 0.34 * math.sin(phase * 1.15)
            )
            liquid_glow = QRadialGradient(
                QPointF(cx, body_rect.top() + body_rect.height() * 0.2),
                max(body_rect.width() * 0.55, 68.0),
            )
            liquid_glow.setColorAt(0.0, ca)
            liquid_glow.setColorAt(1.0, QColor(ca.red(), ca.green(), ca.blue(), 0))
            painter.setBrush(liquid_glow)
            painter.drawRect(body_rect)

            # Animated top-edge crystalline specular highlight sweep
            if bg_style == "liquid" and not Palette.REDUCED_MOTION:
                sweep_x = body_rect.left() + (
                    ((phase * 0.36) % 1.6) - 0.3
                ) * body_rect.width()
                spec = QLinearGradient(
                    sweep_x - 48.0, body_rect.top(), sweep_x + 48.0, body_rect.bottom()
                )
                spec.setColorAt(0.0, QColor(255, 255, 255, 0))
                spec.setColorAt(
                    0.5, QColor(255, 255, 255, 38 if not is_light else 115)
                )
                spec.setColorAt(1.0, QColor(255, 255, 255, 0))
                painter.setBrush(spec)
                painter.drawRect(body_rect)

            # Soft glass top inner reflection line
            top_gloss = QLinearGradient(
                body_rect.left(),
                body_rect.top(),
                body_rect.left(),
                body_rect.top() + min(22.0, body_rect.height() * 0.44),
            )
            top_gloss.setColorAt(
                0.0, QColor(255, 255, 255, 130 if is_light else 36)
            )
            top_gloss.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.setBrush(top_gloss)
            painter.drawRect(body_rect)
            painter.restore()
        else:
            painter.setBrush(
                QColor(255, 255, 255, fill_alpha)
                if is_light
                else QColor(16, 20, 30, fill_alpha)
            )
            painter.drawRoundedRect(body_rect, radius, radius)

        if self._show_border or self._reposition_unlocked:
            border_grad = QLinearGradient(
                body_rect.left(), body_rect.top(), body_rect.right(), body_rect.bottom()
            )
            if self._reposition_unlocked:
                border_grad.setColorAt(0.0, QColor(Palette.ACCENT_PRIMARY))
                border_grad.setColorAt(1.0, QColor(Palette.STATE_LOADING))
            elif self._state == "done":
                border_grad.setColorAt(0.0, QColor(Palette.STATE_READY))
                border_grad.setColorAt(1.0, QColor(Palette.ACCENT_COBALT))
            elif self._state in ("loading", "waking"):
                sweep = 0.5 + 0.5 * math.sin(phase * 3.0)
                border_grad.setColorAt(0.0, QColor(240, 168, 66, 190))
                border_grad.setColorAt(
                    max(0.15, min(0.85, sweep)), QColor(Palette.ACCENT_LAVENDER)
                )
                border_grad.setColorAt(1.0, QColor(240, 168, 66, 190))
            elif self._state == "error":
                border_grad.setColorAt(0.0, QColor(Palette.STATE_ERROR))
                border_grad.setColorAt(1.0, QColor(Palette.ACCENT_PRIMARY))
            elif bg_style == "liquid":
                shift = 0.5 + 0.34 * math.sin(phase * 2.2)
                c0 = QColor(255, 255, 255, 200 if is_light else 115)
                c1 = QColor(self._cur_accent)
                c1.setAlpha(225)
                c2 = QColor(Palette.ACCENT_LAVENDER)
                c2.setAlpha(205)
                border_grad.setColorAt(0.0, c0)
                border_grad.setColorAt(max(0.12, min(0.88, shift)), c1)
                border_grad.setColorAt(1.0, c2)
            else:
                shift = 0.5 + 0.30 * math.sin(phase * 2.2)
                c0 = QColor(Palette.ACCENT_COBALT)
                c0.setAlpha(190)
                c1 = QColor(self._cur_accent)
                c1.setAlpha(215)
                c2 = QColor(Palette.ACCENT_LAVENDER)
                c2.setAlpha(190)
                border_grad.setColorAt(0.0, c0)
                border_grad.setColorAt(shift, c1)
                border_grad.setColorAt(1.0, c2)

            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(border_grad, 1.8 if self._reposition_unlocked else 1.3))
            painter.drawRoundedRect(
                body_rect.adjusted(0.65, 0.65, -0.65, -0.65), radius, radius
            )

    def _draw_crossfading_text(
        self,
        painter: QPainter,
        rect: QRectF,
        font: QFont,
        metrics: QFontMetricsF,
        align: Qt.AlignmentFlag,
    ) -> None:
        painter.setFont(font)
        if self._text_blend < 0.99 and self._prev_text:
            prev_elided = metrics.elidedText(
                self._prev_text, Qt.TextElideMode.ElideRight, rect.width()
            )
            painter.save()
            painter.setOpacity(painter.opacity() * (1.0 - self._text_blend))
            painter.setPen(QColor(Palette.TEXT_PRIMARY))
            painter.drawText(rect, align, prev_elided)
            painter.restore()

            cur_elided = metrics.elidedText(
                self._text, Qt.TextElideMode.ElideRight, rect.width()
            )
            painter.save()
            painter.setOpacity(painter.opacity() * self._text_blend)
            painter.setPen(QColor(Palette.TEXT_PRIMARY))
            painter.drawText(rect, align, cur_elided)
            painter.restore()
        else:
            elided = metrics.elidedText(
                self._text, Qt.TextElideMode.ElideRight, rect.width()
            )
            painter.setPen(QColor(Palette.TEXT_PRIMARY))
            painter.drawText(rect, align, elided)

    def _draw_status_dot(
        self, painter: QPainter, cx: float, cy: float, phase: float
    ) -> None:
        if (
            self._state in ("listening", "transcribing", "loading", "waking")
            and not Palette.REDUCED_MOTION
        ):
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
        body = QRectF(pad, pad, self._base_w - 2 * pad, self._base_h - 2 * pad)
        radius = body.height() / 2.0
        self._paint_shadow_and_surface(painter, body, radius, phase)

        cur_x = body.left() + 18.0
        if self._elem_visualizer:
            viz_width = 78.0 if self._compact_mode else 98.0
            viz_rect = QRectF(cur_x, body.top() + 8.0, viz_width, body.height() - 16.0)
            paint_visualizer(
                painter,
                viz_rect,
                style=self._style_key,
                state=self._state,
                phase=phase,
                rms=self._smooth_rms,
                num_bars=8 if self._compact_mode else 9,
            )
            cur_x += viz_width + 13.0
            if self._elem_status_text:
                cy = body.center().y()
                div_col = (
                    QColor(214, 220, 234, 220)
                    if Palette.is_light()
                    else QColor(46, 54, 82, 200)
                )
                painter.setPen(QPen(div_col, 1.1))
                painter.drawLine(QPointF(cur_x, cy - 11.0), QPointF(cur_x, cy + 11.0))
                cur_x += 17.5

        cy = body.center().y()
        self._draw_status_dot(painter, cur_x, cy, phase)
        if self._elem_status_text:
            tx = cur_x + 12.0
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
        body = QRectF(pad, pad, self._base_w - 2 * pad, self._base_h - 2 * pad)
        radius = body.height() / 2.0
        self._paint_shadow_and_surface(painter, body, radius, phase)

        cy = body.center().y()
        cur_x = body.left() + 14.0
        if self._elem_visualizer:
            viz_rect = QRectF(cur_x, body.top() + 8.0, 62.0, body.height() - 16.0)
            paint_visualizer(
                painter,
                viz_rect,
                style=self._style_key,
                state=self._state,
                phase=phase,
                rms=self._smooth_rms,
                num_bars=7,
            )
            cur_x = viz_rect.right() + 12.0

        self._draw_status_dot(painter, cur_x, cy, phase)

        if self._elem_status_text:
            short_map = {
                "listening": "Listening",
                "waking": "Waking…",
                "loading": "Loading…",
                "transcribing": "Transcribing…",
                "refining": "Refining…",
                "done": "Done",
                "error": "Error",
            }
            concise = short_map.get(self._state, self._text)
            tx = cur_x + 11.0
            max_w = max(20.0, body.right() - 14.0 - tx)
            painter.setFont(self._small_font)
            painter.setPen(QColor(Palette.TEXT_PRIMARY))
            elided = self._small_metrics.elidedText(
                concise, Qt.TextElideMode.ElideRight, max_w
            )
            painter.drawText(
                QRectF(tx, body.top(), max_w, body.height()),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                elided,
            )

    def _paint_spectrum_dock(self, painter: QPainter, phase: float) -> None:
        pad = float(self._shadow_pad)
        body = QRectF(pad, pad, self._base_w - 2 * pad, self._base_h - 2 * pad)
        self._paint_shadow_and_surface(painter, body, 16.0, phase)

        hdr_top = body.top() + 9.0
        dot_cx = body.left() + 19.0
        self._draw_status_dot(painter, dot_cx, hdr_top + 9.0, phase)

        timer_txt = ""
        if self._elem_timer:
            if self._state in ("listening", "waking"):
                elapsed = max(0, int(time.monotonic() - self._recording_started_at))
                timer_txt = f"{elapsed // 60}:{elapsed % 60:02d}"
            elif self._state == "done":
                timer_txt = "Copied"

        timer_w = 46.0 if timer_txt else 0.0
        if self._elem_status_text:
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
            painter.setPen(
                QColor(
                    Palette.STATE_READY
                    if self._state == "done"
                    else Palette.TEXT_SECONDARY
                )
            )
            painter.drawText(
                QRectF(body.right() - 15.0 - timer_w, hdr_top, timer_w, 18.0),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                timer_txt,
            )

        if self._elem_visualizer:
            well = QRectF(
                body.left() + 12.0,
                body.top() + 30.0,
                body.width() - 24.0,
                body.height() - 39.0,
            )
            is_light = Palette.is_light()
            painter.setPen(QPen(QColor(Palette.BORDER_SUBTLE), 1.0))
            painter.setBrush(
                QColor(242, 244, 250, 240) if is_light else QColor(11, 14, 22, 225)
            )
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
        w = float(self._base_w)
        orb_d = 72.0
        cx = w / 2.0
        cy = 18.0 + orb_d / 2.0
        r = orb_d / 2.0

        if (
            self._translucent_ok
            and self._state in ("listening", "waking")
            and not Palette.REDUCED_MOTION
        ):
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

        inner_grad = QRadialGradient(QPointF(cx, cy - 8.0), r * 0.95)
        tint = QColor(self._cur_accent)
        tint.setAlpha(46 if self._state == "listening" else 28)
        inner_grad.setColorAt(0.0, tint)
        inner_grad.setColorAt(1.0, QColor(14, 17, 26, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(inner_grad)
        painter.drawEllipse(orb_rect.adjusted(2.0, 2.0, -2.0, -2.0))

        if self._elem_visualizer:
            if self._state in ("transcribing", "loading", "waking", "refining"):
                arc_rect = orb_rect.adjusted(8.0, 8.0, -8.0, -8.0)
                deg = (phase * 220.0) % 360.0 if not Palette.REDUCED_MOTION else 0.0
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(
                    QPen(
                        QColor(Palette.ACCENT_COBALT),
                        2.4,
                        Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap,
                    )
                )
                painter.drawArc(arc_rect, int(-deg * 16), 95 * 16)
                painter.setPen(
                    QPen(
                        QColor(Palette.ACCENT_LAVENDER),
                        2.4,
                        Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap,
                    )
                )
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
                painter.setPen(
                    QPen(
                        QColor(Palette.STATE_READY),
                        2.8,
                        Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap,
                        Qt.PenJoinStyle.RoundJoin,
                    )
                )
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

        if self._elem_status_text:
            tag_w = 156.0
            tag_h = 24.0
            tag_rect = QRectF((w - tag_w) / 2.0, cy + r + 9.0, tag_w, tag_h)
            self._paint_shadow_and_surface(painter, tag_rect, tag_h / 2.0, phase)

            tag_labels = {
                "listening": "Listening",
                "waking": "Waking model…",
                "loading": "Loading…",
                "transcribing": "Transcribing…",
                "refining": "Refining…",
                "done": "Done",
                "error": "Error",
            }
            caption = tag_labels.get(self._state, self._text)
            painter.setFont(self._small_font)
            elided = self._small_metrics.elidedText(
                caption, Qt.TextElideMode.ElideRight, tag_w - 30.0
            )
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

    def _paint_liquid_prism(self, painter: QPainter, phase: float) -> None:
        """Faceted liquid-crystal bar with iridescent sliding shimmer and floating prism node."""
        pad = float(self._shadow_pad)
        body = QRectF(pad, pad, self._base_w - 2 * pad, self._base_h - 2 * pad)
        rad = 18.0
        self._paint_shadow_and_surface(painter, body, rad, phase)

        # Iridescent subtle diagonal prism highlight strip
        if self._translucent_ok:
            prism = QLinearGradient(
                body.left(), body.top(), body.right(), body.bottom()
            )
            prism.setColorAt(0.0, QColor(56, 189, 248, 34))
            prism.setColorAt(0.5, QColor(self._cur_accent.red(), self._cur_accent.green(), self._cur_accent.blue(), 18))
            prism.setColorAt(1.0, QColor(244, 114, 182, 30))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(prism)
            painter.drawRoundedRect(body.adjusted(2, 2, -2, -2), rad - 2, rad - 2)

        cur_x = body.left() + 18.0
        cy = body.center().y()
        # Faceted diamond status gem
        gem_r = 5.5 + (self._smooth_rms * 2.0 if self._state == "listening" else 0.0)
        gem = QPainterPath()
        gem.moveTo(cur_x + gem_r, cy - gem_r)
        gem.lineTo(cur_x + gem_r * 2.0, cy)
        gem.lineTo(cur_x + gem_r, cy + gem_r)
        gem.lineTo(cur_x, cy)
        gem.closeSubpath()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._cur_accent)
        painter.drawPath(gem)
        cur_x += gem_r * 2.0 + 13.0

        if self._elem_visualizer:
            viz_w = 112.0
            viz_rect = QRectF(cur_x, body.top() + 9.0, viz_w, body.height() - 18.0)
            paint_visualizer(
                painter,
                viz_rect,
                style=self._style_key,
                state=self._state,
                phase=phase,
                rms=self._smooth_rms,
                num_bars=11,
            )
            cur_x = viz_rect.right() + 14.0

        if self._elem_status_text:
            max_w = max(24.0, body.right() - 18.0 - cur_x)
            self._draw_crossfading_text(
                painter,
                QRectF(cur_x, body.top(), max_w, body.height()),
                self._text_font,
                self._text_metrics,
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            )

    def _paint_crystal_notch(self, painter: QPainter, phase: float) -> None:
        """Dynamic-Island-inspired compact crystal notch with flanking wave & status indicator."""
        pad = float(self._shadow_pad)
        body = QRectF(pad, pad, self._base_w - 2 * pad, self._base_h - 2 * pad)
        rad = body.height() * 0.48
        self._paint_shadow_and_surface(painter, body, rad, phase)

        cy = body.center().y()
        self._draw_status_dot(painter, body.left() + 18.0, cy, phase)

        if self._elem_status_text:
            short_map = {
                "listening": "Listening",
                "waking": "Waking…",
                "loading": "Loading…",
                "transcribing": "Transcribing…",
                "refining": "Refining…",
                "done": "Done",
                "error": "Error",
            }
            caption = short_map.get(self._state, self._text)
            tx = body.left() + 33.0
            viz_reserve = 74.0 if self._elem_visualizer else 14.0
            max_w = max(32.0, body.right() - viz_reserve - tx)
            painter.setFont(self._small_font)
            painter.setPen(QColor(Palette.TEXT_PRIMARY))
            elided = self._small_metrics.elidedText(
                caption, Qt.TextElideMode.ElideRight, max_w
            )
            painter.drawText(
                QRectF(tx, body.top(), max_w, body.height()),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                elided,
            )

        if self._elem_visualizer:
            viz_rect = QRectF(body.right() - 68.0, body.top() + 7.0, 54.0, body.height() - 14.0)
            paint_visualizer(
                painter,
                viz_rect,
                style=self._style_key,
                state=self._state,
                phase=phase,
                rms=self._smooth_rms,
                num_bars=6,
            )

    def _paint_pulse_ring(self, painter: QPainter, phase: float) -> None:
        """Ultra-minimal concentric liquid glass rings radiating outward with live audio."""
        w = float(self._base_w)
        orb_d = 68.0
        cx = w / 2.0
        cy = 18.0 + orb_d / 2.0
        r = orb_d / 2.0

        if self._translucent_ok and not Palette.REDUCED_MOTION:
            for idx in range(3):
                prog = ((phase * 0.85) + idx * 0.33) % 1.0
                rr = r + 2.0 + prog * (11.0 + 10.0 * self._smooth_rms)
                col = QColor(self._cur_accent)
                col.setAlpha(int((1.0 - prog) * (95 if self._state == "listening" else 42)))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(col, 1.4))
                painter.drawEllipse(QPointF(cx, cy), rr, rr)

        orb_rect = QRectF(cx - r, cy - r, orb_d, orb_d)
        self._paint_shadow_and_surface(painter, orb_rect, r, phase)

        # Glowing liquid core
        core_r = 12.0 + (7.0 * self._smooth_rms if self._state == "listening" else 2.0 * math.sin(phase * 3.0))
        core_grad = QRadialGradient(QPointF(cx, cy), core_r * 1.65)
        c1 = QColor(self._cur_accent)
        c1.setAlpha(215)
        c2 = QColor(Palette.ACCENT_LAVENDER)
        c2.setAlpha(0)
        core_grad.setColorAt(0.0, c1)
        core_grad.setColorAt(1.0, c2)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(core_grad)
        painter.drawEllipse(QPointF(cx, cy), core_r * 1.65, core_r * 1.65)

        painter.setBrush(QColor(255, 255, 255, 210))
        painter.drawEllipse(QPointF(cx, cy), 4.5, 4.5)

        if self._elem_status_text:
            tag_w, tag_h = 132.0, 22.0
            tag_rect = QRectF((w - tag_w) / 2.0, cy + r + 10.0, tag_w, tag_h)
            self._paint_shadow_and_surface(painter, tag_rect, tag_h / 2.0, phase)
            short_map = {
                "listening": "Listening",
                "waking": "Waking…",
                "loading": "Loading…",
                "transcribing": "Transcribing…",
                "refining": "Refining…",
                "done": "Done",
                "error": "Error",
            }
            caption = short_map.get(self._state, self._text)
            painter.setFont(self._small_font)
            painter.setPen(QColor(Palette.TEXT_PRIMARY))
            painter.drawText(tag_rect, Qt.AlignmentFlag.AlignCenter, caption)

    def _paint_glass_bar(self, painter: QPainter, phase: float) -> None:
        """Cinema-grade wide frosted acrylic bar with centered symmetric liquid visualizer."""
        pad = float(self._shadow_pad)
        body = QRectF(pad, pad, self._base_w - 2 * pad, self._base_h - 2 * pad)
        rad = body.height() / 2.0
        self._paint_shadow_and_surface(painter, body, rad, phase)

        cy = body.center().y()
        self._draw_status_dot(painter, body.left() + 20.0, cy, phase)

        if self._elem_visualizer:
            viz_w = body.width() - (170.0 if self._elem_status_text else 60.0)
            viz_x = body.left() + 36.0
            viz_rect = QRectF(viz_x, body.top() + 7.0, max(80.0, viz_w), body.height() - 14.0)
            paint_visualizer(
                painter,
                viz_rect,
                style=self._style_key,
                state=self._state,
                phase=phase,
                rms=self._smooth_rms,
                num_bars=21,
            )

        if self._elem_status_text:
            short_map = {
                "listening": "Listening",
                "waking": "Waking…",
                "loading": "Loading…",
                "transcribing": "Transcribing…",
                "refining": "Refining…",
                "done": "Done",
                "error": "Error",
            }
            caption = short_map.get(self._state, self._text)
            painter.setFont(self._small_font)
            painter.setPen(QColor(Palette.TEXT_PRIMARY))
            painter.drawText(
                QRectF(body.right() - 122.0, body.top(), 102.0, body.height()),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                caption,
            )

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self._translucent_ok:
            painter.setOpacity(self._anim_opacity * self._opacity_setting)

        if abs(self._scale - 1.0) > 0.002:
            painter.scale(self._scale, self._scale)

        cx = self._base_w / 2.0
        cy = self._base_h / 2.0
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
        elif self._overlay_style == "liquid_prism":
            self._paint_liquid_prism(painter, phase)
        elif self._overlay_style == "crystal_notch":
            self._paint_crystal_notch(painter, phase)
        elif self._overlay_style == "pulse_ring":
            self._paint_pulse_ring(painter, phase)
        elif self._overlay_style == "glass_bar":
            self._paint_glass_bar(painter, phase)
        else:
            self._paint_aurora_pill(painter, phase)

        painter.end()


DictationIndicatorWidget = FloatingOverlay
