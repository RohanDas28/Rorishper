"""Custom animated PySide6 controls: switches, buttons, keycap triggers, segmented selector, update banner."""

from __future__ import annotations

import math

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from rorishper.config.settings import nice_key, sort_hotkey_tokens
from rorishper.ui.styles.theme import Palette, svg_icon, svg_pixmap, ui_font


def _mix_color(c1: QColor, c2: QColor, t: float) -> QColor:
    u = max(0.0, min(1.0, t))
    return QColor(
        round(c1.red() + (c2.red() - c1.red()) * u),
        round(c1.green() + (c2.green() - c1.green()) * u),
        round(c1.blue() + (c2.blue() - c1.blue()) * u),
        round(c1.alpha() + (c2.alpha() - c1.alpha()) * u),
    )


class AnimatedToggleSwitch(QAbstractButton):
    """Smooth pill toggle switch painted with QPainter and QPropertyAnimation."""

    def __init__(self, parent: QWidget | None = None, checked: bool = False):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(44, 24)
        self._thumb_progress = 1.0 if checked else 0.0
        self._hover_progress = 0.0

        self._thumb_anim = QPropertyAnimation(self, b"thumbProgress", self)
        self._thumb_anim.setDuration(170)
        self._thumb_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._hover_anim = QPropertyAnimation(self, b"hoverProgress", self)
        self._hover_anim.setDuration(140)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self.toggled.connect(self._animate_to_checked)

    @Property(float)
    def thumbProgress(self) -> float:
        return self._thumb_progress

    @thumbProgress.setter
    def thumbProgress(self, val: float) -> None:
        self._thumb_progress = float(val)
        self.update()

    @Property(float)
    def hoverProgress(self) -> float:
        return self._hover_progress

    @hoverProgress.setter
    def hoverProgress(self, val: float) -> None:
        self._hover_progress = float(val)
        self.update()

    def _animate_to_checked(self, checked: bool) -> None:
        self._thumb_anim.stop()
        if Palette.REDUCED_MOTION:
            self._thumb_progress = 1.0 if checked else 0.0
            self.update()
            return
        self._thumb_anim.setStartValue(self._thumb_progress)
        self._thumb_anim.setEndValue(1.0 if checked else 0.0)
        self._thumb_anim.start()

    def sync_checked(self, checked: bool) -> None:
        """Update toggle state programmatically without firing toggled or jerky snap."""
        was_blocked = self.blockSignals(True)
        self.setChecked(checked)
        self.blockSignals(was_blocked)
        self._animate_to_checked(checked)

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover_progress)
        self._hover_anim.setEndValue(1.0)
        self._hover_anim.start()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover_progress)
        self._hover_anim.setEndValue(0.0)
        self._hover_anim.start()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)
        radius = rect.height() / 2.0

        off_bg = _mix_color(
            QColor(Palette.BG_CONTROL),
            QColor(Palette.BG_CONTROL_HOVER),
            self._hover_progress,
        )
        on_bg = _mix_color(
            QColor(Palette.ACCENT_PRIMARY),
            QColor(Palette.ACCENT_HOVER),
            self._hover_progress,
        )
        track_col = _mix_color(off_bg, on_bg, self._thumb_progress)

        if not self.isEnabled():
            track_col.setAlpha(110)

        border_col = _mix_color(
            QColor(Palette.BORDER_CONTROL),
            QColor(Palette.ACCENT_HOVER),
            self._thumb_progress,
        )
        painter.setPen(QPen(border_col, 1.0))
        painter.setBrush(track_col)
        painter.drawRoundedRect(rect, radius, radius)

        # Thumb
        margin = 3.0
        thumb_d = rect.height() - 2.0 * margin
        if self.isDown():
            thumb_w = thumb_d + 3.0
        else:
            thumb_w = thumb_d
        travel = rect.width() - 2.0 * margin - thumb_w
        tx = rect.left() + margin + travel * self._thumb_progress
        ty = rect.top() + margin

        thumb_col = QColor("#F7F8FC" if self.isEnabled() else "#9BA2B5")
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(thumb_col)
        painter.drawRoundedRect(
            QRectF(tx, ty, thumb_w, thumb_d), thumb_d / 2.0, thumb_d / 2.0
        )
        painter.end()


class AnimatedButton(QPushButton):
    """Button with smooth hover/press interpolation and crisp optional SVG icon."""

    def __init__(
        self,
        text: str = "",
        variant: str = "secondary",
        icon_name: str | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(text, parent)
        self._variant = variant
        self._icon_name = icon_name
        self._hover = 0.0
        self._press = 0.0
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(32)
        self.setFont(ui_font(9.5, QFontWeightMedium()))

        self._hover_anim = QPropertyAnimation(self, b"hoverLevel", self)
        self._hover_anim.setDuration(140)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._press_anim = QPropertyAnimation(self, b"pressLevel", self)
        self._press_anim.setDuration(90)
        self._press_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        if icon_name:
            self._update_icon()

    def _update_icon(self) -> None:
        if not self._icon_name:
            return
        col = (
            Palette.TEXT_PRIMARY
            if self._variant in ("primary", "danger")
            else Palette.TEXT_SECONDARY
        )
        self.setIcon(svg_icon(self._icon_name, color=col, size=15))
        self.setIconSize(QSize(15, 15))

    def set_variant(self, variant: str, icon_name: str | None = None) -> None:
        self._variant = variant
        if icon_name is not None:
            self._icon_name = icon_name
        self._update_icon()
        self.update()

    @Property(float)
    def hoverLevel(self) -> float:
        return self._hover

    @hoverLevel.setter
    def hoverLevel(self, val: float) -> None:
        self._hover = float(val)
        self.update()

    @Property(float)
    def pressLevel(self) -> float:
        return self._press

    @pressLevel.setter
    def pressLevel(self, val: float) -> None:
        self._press = float(val)
        self.update()

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover)
        self._hover_anim.setEndValue(1.0)
        self._hover_anim.start()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover)
        self._hover_anim.setEndValue(0.0)
        self._hover_anim.start()

    def mousePressEvent(self, event) -> None:
        super().mousePressEvent(event)
        if self.isEnabled():
            self._press_anim.stop()
            self._press_anim.setStartValue(self._press)
            self._press_anim.setEndValue(1.0)
            self._press_anim.start()

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        self._press_anim.stop()
        self._press_anim.setStartValue(self._press)
        self._press_anim.setEndValue(0.0)
        self._press_anim.start()

    def sizeHint(self) -> QSize:
        base = super().sizeHint()
        if not self.text() and not self.icon().isNull():
            return QSize(max(32, base.width()), max(32, base.height()))
        return QSize(max(base.width() + 20, 74), max(base.height(), 32))

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        is_light = Palette.is_light()
        if self._variant == "primary":
            bg_rest, bg_hov, bg_prs = (
                QColor(Palette.ACCENT_PRIMARY),
                QColor(Palette.ACCENT_HOVER),
                QColor(Palette.ACCENT_PRESSED),
            )
            bd_rest, bd_hov = (
                QColor(Palette.ACCENT_HOVER),
                QColor(Palette.ACCENT_LAVENDER),
            )
            fg_col = QColor("#FFFFFF")
        elif self._variant == "danger":
            if is_light:
                bg_rest, bg_hov, bg_prs = (
                    QColor("#FEE2E2"),
                    QColor("#FECACA"),
                    QColor("#FCA5A5"),
                )
                bd_rest, bd_hov = QColor("#FCA5A5"), QColor("#EF4444")
                fg_col = QColor("#B91C1C")
            else:
                bg_rest, bg_hov, bg_prs = (
                    QColor("#3A1D24"),
                    QColor("#4A242D"),
                    QColor("#2D161C"),
                )
                bd_rest, bd_hov = QColor("#7C3942"), QColor("#EF6461")
                fg_col = QColor("#FCA5A5")
        elif self._variant == "ghost":
            hov_col = QColor(Palette.BG_CONTROL)
            prs_col = QColor(Palette.BG_CONTROL_PRESSED)
            bg_rest, bg_hov, bg_prs = QColor(0, 0, 0, 0), hov_col, prs_col
            bd_rest, bd_hov = QColor(0, 0, 0, 0), QColor(Palette.BORDER_CONTROL)
            fg_col = _mix_color(
                QColor(Palette.TEXT_SECONDARY),
                QColor(Palette.TEXT_PRIMARY),
                self._hover,
            )
        else:  # secondary
            bg_rest, bg_hov, bg_prs = (
                QColor(Palette.BG_CONTROL),
                QColor(Palette.BG_CONTROL_HOVER),
                QColor(Palette.BG_CONTROL_PRESSED),
            )
            bd_rest, bd_hov = (
                QColor(Palette.BORDER_CONTROL),
                QColor("#A4AFC9" if is_light else "#424C6F"),
            )
            fg_col = QColor(Palette.TEXT_PRIMARY)

        bg = _mix_color(bg_rest, bg_hov, self._hover)
        bg = _mix_color(bg, bg_prs, self._press)
        bd = _mix_color(bd_rest, bd_hov, self._hover)

        if not self.isEnabled():
            bg.setAlpha(120)
            bd.setAlpha(90)
            fg_col = QColor(Palette.TEXT_MUTED)

        rect = QRectF(0.75, 0.75, self.width() - 1.5, self.height() - 1.5)
        painter.setPen(QPen(bd, 1.0))
        painter.setBrush(bg)
        painter.drawRoundedRect(
            rect, float(Palette.RADIUS_SM), float(Palette.RADIUS_SM)
        )

        # Draw icon + centered text
        painter.setFont(self.font())
        painter.setPen(fg_col)
        fm = QFontMetricsF(self.font())
        text = self.text()
        text_w = fm.horizontalAdvance(text) if text else 0.0
        has_icon = not self.icon().isNull()
        icon_w = 15.0 if has_icon else 0.0
        gap = 7.0 if (has_icon and text) else 0.0
        total_w = icon_w + gap + text_w
        start_x = (self.width() - total_w) / 2.0

        if has_icon:
            iy = round((self.height() - icon_w) / 2.0)
            self.icon().paint(
                painter, int(round(start_x)), int(iy), int(icon_w), int(icon_w)
            )
            start_x += icon_w + gap

        if text:
            painter.drawText(
                QRectF(start_x, 0.0, text_w + 4.0, float(self.height())),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                text,
            )
        painter.end()


def QFontWeightMedium():
    from PySide6.QtGui import QFont

    return QFont.Weight.Medium


def QFontWeightSemiBold():
    from PySide6.QtGui import QFont

    return QFont.Weight.DemiBold


class ShortcutKeycapButton(QWidget):
    """Interactive tactile keycap strip showing the global shortcut and live capture state."""

    clicked = Signal()

    def __init__(self, tokens: list[str] | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self._tokens: list[str] = sort_hotkey_tokens(tokens or ["alt", "shift"])
        self._capturing = False
        self._hover = 0.0
        self._pulse = 0.0

        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(44)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

        self._hover_anim = QPropertyAnimation(self, b"hoverLevel", self)
        self._hover_anim.setDuration(150)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._pulse_anim = QVariantAnimation(self)
        self._pulse_anim.setDuration(1100)
        self._pulse_anim.setStartValue(0.0)
        self._pulse_anim.setEndValue(1.0)
        self._pulse_anim.setLoopCount(-1)
        self._pulse_anim.valueChanged.connect(self._on_pulse)

    def _on_pulse(self, val) -> None:
        self._pulse = 0.5 - 0.5 * math.cos(float(val) * 2.0 * math.pi)
        self.update()

    @Property(float)
    def hoverLevel(self) -> float:
        return self._hover

    @hoverLevel.setter
    def hoverLevel(self, val: float) -> None:
        self._hover = float(val)
        self.update()

    def set_hotkey(self, tokens: list[str] | set[str]) -> None:
        self._tokens = sort_hotkey_tokens(list(tokens))
        self.updateGeometry()
        self.update()

    def set_capturing(self, capturing: bool) -> None:
        self._capturing = bool(capturing)
        if capturing:
            self._pulse_anim.start()
        else:
            self._pulse_anim.stop()
            self._pulse = 0.0
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:
        font = ui_font(9.5, QFontWeightSemiBold())
        fm = QFontMetricsF(font)
        if self._capturing:
            w = fm.horizontalAdvance("Press keys together · Esc cancels") + 44.0
            return QSize(max(220, int(w)), 44)
        labels = [nice_key(t) for t in self._tokens] or ["Set Shortcut"]
        caps_w = sum(max(36.0, fm.horizontalAdvance(lbl) + 22.0) for lbl in labels)
        plus_w = max(0, len(labels) - 1) * 20.0
        return QSize(max(168, int(caps_w + plus_w + 36.0)), 44)

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover)
        self._hover_anim.setEndValue(1.0)
        self._hover_anim.start()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover)
        self._hover_anim.setEndValue(0.0)
        self._hover_anim.start()

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton and not self._capturing:
            self.clicked.emit()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        is_light = Palette.is_light()
        rect = QRectF(0.75, 0.75, self.width() - 1.5, self.height() - 1.5)
        if self._capturing:
            bg = _mix_color(
                QColor(Palette.ACCENT_SUBTLE),
                QColor(Palette.ACCENT_BORDER),
                self._pulse,
            )
            bd = _mix_color(
                QColor(Palette.ACCENT_PRIMARY),
                QColor(Palette.ACCENT_LAVENDER),
                self._pulse,
            )
        else:
            bg = _mix_color(
                QColor(Palette.BG_ELEVATED), QColor(Palette.BG_CONTROL), self._hover
            )
            bd = _mix_color(
                QColor(Palette.BORDER_CONTROL),
                QColor(Palette.ACCENT_PRIMARY),
                self._hover * 0.85,
            )

        painter.setPen(QPen(bd, 1.15))
        painter.setBrush(bg)
        painter.drawRoundedRect(
            rect, float(Palette.RADIUS_MD - 1), float(Palette.RADIUS_MD - 1)
        )

        font = ui_font(9.5, QFontWeightSemiBold())
        painter.setFont(font)
        fm = QFontMetricsF(font)

        if self._capturing:
            painter.setPen(QColor(Palette.ACCENT_LAVENDER))
            painter.drawText(
                rect, Qt.AlignmentFlag.AlignCenter, "Press keys together · Esc cancels"
            )
            painter.end()
            return

        labels = [nice_key(t) for t in self._tokens] or ["Set Shortcut"]
        cap_widths = [max(36.0, fm.horizontalAdvance(lbl) + 20.0) for lbl in labels]
        plus_w = 18.0
        total_w = sum(cap_widths) + max(0, len(labels) - 1) * plus_w
        x = (self.width() - total_w) / 2.0
        cy = self.height() / 2.0
        cap_h = 26.0
        cap_y = cy - cap_h / 2.0

        for idx, (lbl, cw) in enumerate(zip(labels, cap_widths)):
            cap_rect = QRectF(x, cap_y, cw, cap_h)
            # Subtle bottom key bezel
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#CBD2E3" if is_light else "#0B0D14"))
            painter.drawRoundedRect(cap_rect.adjusted(0, 1.8, 0, 1.8), 6.5, 6.5)

            cap_bg = _mix_color(
                QColor("#FFFFFF" if is_light else "#20273B"),
                QColor("#F5F7FC" if is_light else "#27304A"),
                self._hover,
            )
            cap_bd = _mix_color(
                QColor("#CFD6E6" if is_light else "#323B58"),
                QColor("#9AA5BF" if is_light else "#4A5580"),
                self._hover,
            )
            painter.setPen(QPen(cap_bd, 1.0))
            painter.setBrush(cap_bg)
            painter.drawRoundedRect(cap_rect, 6.5, 6.5)

            painter.setPen(QColor(Palette.TEXT_PRIMARY))
            painter.drawText(cap_rect, Qt.AlignmentFlag.AlignCenter, lbl)
            x += cw

            if idx < len(labels) - 1:
                painter.setPen(QColor(Palette.TEXT_MUTED))
                painter.drawText(
                    QRectF(x, 0.0, plus_w, float(self.height())),
                    Qt.AlignmentFlag.AlignCenter,
                    "+",
                )
                x += plus_w

        painter.end()


class SegmentedStyleSelector(QWidget):
    """Animated segmented selector for the three visualizer styles."""

    selection_changed = Signal(str)

    def __init__(
        self,
        items: list[tuple[str, str]],
        selected_value: str,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._items = list(items)  # [(value, short_label), ...]
        self._selected_index = 0
        for idx, (val, _) in enumerate(self._items):
            if val == selected_value:
                self._selected_index = idx
                break

        self._pill_x = float(self._selected_index)
        self._hover_idx = -1
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(36)
        fm = self.fontMetrics()
        max_lbl_w = max(
            (fm.horizontalAdvance(lbl) for _, lbl in self._items), default=80
        )
        seg_w = max(100, max_lbl_w + 26)
        self.setMinimumWidth(seg_w * max(1, len(self._items)) + 8)

        self._slide_anim = QPropertyAnimation(self, b"pillIndex", self)
        self._slide_anim.setDuration(190)
        self._slide_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.setMouseTracking(True)

    @Property(float)
    def pillIndex(self) -> float:
        return self._pill_x

    @pillIndex.setter
    def pillIndex(self, val: float) -> None:
        self._pill_x = float(val)
        self.update()

    def set_selected(self, value: str, emit: bool = False) -> None:
        for idx, (val, _) in enumerate(self._items):
            if val == value:
                if idx != self._selected_index:
                    self._selected_index = idx
                    self._animate_to(idx)
                    if emit:
                        self.selection_changed.emit(val)
                return

    def _animate_to(self, idx: int) -> None:
        self._slide_anim.stop()
        if Palette.REDUCED_MOTION:
            self._pill_x = float(idx)
            self.update()
            return
        self._slide_anim.setStartValue(self._pill_x)
        self._slide_anim.setEndValue(float(idx))
        self._slide_anim.start()

    def _index_at_x(self, x: float) -> int:
        count = max(1, len(self._items))
        seg_w = max(1.0, (self.width() - 6.0) / count)
        idx = int((x - 3.0) // seg_w)
        return max(0, min(count - 1, idx))

    def mouseMoveEvent(self, event) -> None:
        idx = self._index_at_x(event.position().x())
        if idx != self._hover_idx:
            self._hover_idx = idx
            self.update()

    def leaveEvent(self, event) -> None:
        self._hover_idx = -1
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            idx = self._index_at_x(event.position().x())
            if idx != self._selected_index:
                self._selected_index = idx
                self._animate_to(idx)
                self.selection_changed.emit(self._items[idx][0])

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        is_light = Palette.is_light()
        outer = QRectF(0.75, 0.75, self.width() - 1.5, self.height() - 1.5)
        painter.setPen(QPen(QColor(Palette.BORDER_SUBTLE), 1.0))
        painter.setBrush(QColor(Palette.BG_WELL))
        painter.drawRoundedRect(
            outer, float(Palette.RADIUS_SM + 1), float(Palette.RADIUS_SM + 1)
        )

        count = max(1, len(self._items))
        pad = 3.0
        seg_w = (self.width() - 2.0 * pad) / count
        seg_h = self.height() - 2.0 * pad

        # Hover highlight
        if 0 <= self._hover_idx < count and self._hover_idx != self._selected_index:
            hx = pad + self._hover_idx * seg_w
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(
                QColor(0, 0, 0, 12) if is_light else QColor(255, 255, 255, 10)
            )
            painter.drawRoundedRect(
                QRectF(hx + 1.0, pad, seg_w - 2.0, seg_h),
                float(max(4, Palette.RADIUS_SM - 1)),
                float(max(4, Palette.RADIUS_SM - 1)),
            )

        # Animated active pill
        px = pad + self._pill_x * seg_w
        pill_rect = QRectF(px, pad, seg_w, seg_h)
        painter.setPen(QPen(QColor(Palette.ACCENT_BORDER), 1.0))
        painter.setBrush(
            QColor(Palette.BG_SURFACE if is_light else Palette.ACCENT_SUBTLE)
        )
        painter.drawRoundedRect(
            pill_rect,
            float(max(4, Palette.RADIUS_SM - 1)),
            float(max(4, Palette.RADIUS_SM - 1)),
        )

        font = ui_font(9.2, QFontWeightMedium())
        painter.setFont(font)
        for idx, (_, label) in enumerate(self._items):
            sx = pad + idx * seg_w
            srect = QRectF(sx, pad, seg_w, seg_h)
            is_sel = idx == self._selected_index
            painter.setPen(
                QColor(Palette.TEXT_PRIMARY if is_sel else Palette.TEXT_SECONDARY)
            )
            painter.drawText(srect, Qt.AlignmentFlag.AlignCenter, label)

        painter.end()


class StatusDot(QWidget):
    """Subtle animated status indicator dot."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._color = QColor(Palette.STATE_LOADING)
        self._pulse_active = True
        self._phase = 0.0
        self.setFixedSize(14, 14)

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(1400)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setLoopCount(-1)
        self._anim.valueChanged.connect(self._on_tick)
        self._anim.start()

    def _on_tick(self, val) -> None:
        self._phase = 0.5 - 0.5 * math.cos(float(val) * 2.0 * math.pi)
        self.update()

    def set_state_color(self, hex_color: str, pulse: bool = False) -> None:
        self._color = QColor(hex_color)
        self._pulse_active = bool(pulse and not Palette.REDUCED_MOTION)
        if self._pulse_active and self.isVisible():
            if self._anim.state() != QVariantAnimation.State.Running:
                self._anim.start()
        else:
            self._anim.stop()
            self._phase = 0.0
        self.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._pulse_active and self._anim.state() != QVariantAnimation.State.Running:
            self._anim.start()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._anim.stop()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        cx, cy = self.width() / 2.0, self.height() / 2.0

        if self._pulse_active:
            halo = QColor(self._color)
            halo.setAlpha(int(30 + 65 * self._phase))
            r = 4.2 + 2.5 * self._phase
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(halo)
            painter.drawEllipse(QPointF(cx, cy), r, r)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._color)
        painter.drawEllipse(QPointF(cx, cy), 3.6, 3.6)
        painter.end()


class UpdateBanner(QFrame):
    """Non-intrusive top update-ready bar with Restart Now and Later controls."""

    action_triggered = Signal()
    dismissed = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("UpdateBanner")
        self._target_height = 0
        self.setMaximumHeight(0)
        self.setVisible(False)

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(14, 10, 14, 10)
        root_layout.setSpacing(6)

        top_row = QHBoxLayout()
        top_row.setSpacing(10)

        icon_lbl = QLabel()
        icon_lbl.setPixmap(
            svg_icon("download", Palette.ACCENT_LAVENDER, 16).pixmap(16, 16)
        )
        top_row.addWidget(icon_lbl)

        text_col = QVBoxLayout()
        text_col.setSpacing(1)
        self._title_label = QLabel("")
        self._title_label.setFont(ui_font(9.8, QFontWeightSemiBold()))
        self._subtitle_label = QLabel("")
        self._subtitle_label.setObjectName("MutedText")
        self._subtitle_label.setWordWrap(True)
        text_col.addWidget(self._title_label)
        text_col.addWidget(self._subtitle_label)
        top_row.addLayout(text_col, 1)

        self._action_btn = AnimatedButton("Restart Now", variant="primary")
        self._action_btn.setFixedHeight(29)
        self._action_btn.clicked.connect(self.action_triggered.emit)
        top_row.addWidget(self._action_btn)

        self._dismiss_btn = AnimatedButton("Later", variant="ghost")
        self._dismiss_btn.setFixedHeight(29)
        self._dismiss_btn.clicked.connect(self.hide_banner)
        self._dismiss_btn.clicked.connect(self.dismissed.emit)
        top_row.addWidget(self._dismiss_btn)

        root_layout.addLayout(top_row)

        self._height_anim = QPropertyAnimation(self, b"maximumHeight", self)
        self._height_anim.setDuration(210)
        self._height_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._height_anim.finished.connect(self._on_anim_done)

    def show_ready(self, title: str, subtitle: str = "") -> None:
        self._title_label.setText(title)
        self._subtitle_label.setText(subtitle)
        self._subtitle_label.setVisible(bool(subtitle))
        self.setVisible(True)
        self.layout().activate()
        needed = max(54, self.sizeHint().height() + 4)
        self._target_height = needed
        if self.maximumHeight() != needed:
            self._height_anim.stop()
            self._height_anim.setStartValue(self.maximumHeight())
            self._height_anim.setEndValue(needed)
            self._height_anim.start()

    def hide_banner(self) -> None:
        self._target_height = 0
        self._height_anim.stop()
        self._height_anim.setStartValue(self.maximumHeight())
        self._height_anim.setEndValue(0)
        self._height_anim.start()

    def _on_anim_done(self) -> None:
        if self._target_height == 0 and self.maximumHeight() <= 1:
            self.setVisible(False)


class _FloatingStyleCard(QWidget):
    """Animated miniature preview card for selecting a floating overlay widget style."""

    clicked = Signal(str)

    def __init__(
        self, value: str, title: str, subtitle: str, parent: QWidget | None = None
    ):
        super().__init__(parent)
        self.value = value
        self._title = title
        self._subtitle = subtitle
        self._selected = False
        self._hover = 0.0
        self._select_anim_val = 0.0

        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(94)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self._hover_anim = QPropertyAnimation(self, b"hoverLevel", self)
        self._hover_anim.setDuration(140)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._select_anim = QPropertyAnimation(self, b"selectLevel", self)
        self._select_anim.setDuration(180)
        self._select_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    @Property(float)
    def hoverLevel(self) -> float:
        return self._hover

    @hoverLevel.setter
    def hoverLevel(self, val: float) -> None:
        self._hover = float(val)
        self.update()

    @Property(float)
    def selectLevel(self) -> float:
        return self._select_anim_val

    @selectLevel.setter
    def selectLevel(self, val: float) -> None:
        self._select_anim_val = float(val)
        self.update()

    def set_selected(self, selected: bool, animate: bool = True) -> None:
        if self._selected == selected:
            return
        self._selected = selected
        target = 1.0 if selected else 0.0
        self._select_anim.stop()
        if not animate:
            self._select_anim_val = target
            self.update()
            return
        self._select_anim.setStartValue(self._select_anim_val)
        self._select_anim.setEndValue(target)
        self._select_anim.start()

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover)
        self._hover_anim.setEndValue(1.0)
        self._hover_anim.start()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover)
        self._hover_anim.setEndValue(0.0)
        self._hover_anim.start()

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.value)

    def _draw_mini_preview(self, painter: QPainter, box: QRectF) -> None:
        is_light = Palette.is_light()
        painter.setPen(QPen(QColor("#DCE1EE" if is_light else "#1E2436"), 1.0))
        painter.setBrush(QColor("#F3F5FA" if is_light else "#0B0E15"))
        painter.drawRoundedRect(box, 7.0, 7.0)

        cx = box.center().x()
        cy = box.center().y()
        accent = _mix_color(
            QColor(Palette.ACCENT_COBALT),
            QColor(Palette.ACCENT_LAVENDER),
            0.35 + 0.4 * self._select_anim_val,
        )
        mini_surface = QColor("#FFFFFF" if is_light else "#171C2A")
        mini_muted = QColor("#9AA2B8")

        if self.value == "Compact Capsule":
            pw, ph = 64.0, 18.0
            pill = QRectF(cx - pw / 2.0, cy - ph / 2.0, pw, ph)
            painter.setPen(QPen(accent, 1.0))
            painter.setBrush(mini_surface)
            painter.drawRoundedRect(pill, ph / 2.0, ph / 2.0)
            for idx, h in enumerate((4.0, 8.0, 6.0, 9.0, 5.0)):
                bx = pill.left() + 8.0 + idx * 4.2
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(accent)
                painter.drawRoundedRect(QRectF(bx, cy - h / 2.0, 2.2, h), 1.1, 1.1)
            painter.setBrush(mini_muted)
            painter.drawRoundedRect(
                QRectF(pill.left() + 34.0, cy - 1.5, 20.0, 3.0), 1.5, 1.5
            )
        elif self.value == "Spectrum Dock":
            dw, dh = 86.0, 28.0
            dock = QRectF(cx - dw / 2.0, cy - dh / 2.0, dw, dh)
            painter.setPen(QPen(accent, 1.0))
            painter.setBrush(mini_surface)
            painter.drawRoundedRect(dock, 6.0, 6.0)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(accent)
            painter.drawEllipse(QPointF(dock.left() + 8.0, dock.top() + 6.5), 2.0, 2.0)
            painter.setBrush(mini_muted)
            painter.drawRoundedRect(
                QRectF(dock.left() + 13.0, dock.top() + 5.2, 26.0, 2.4), 1.2, 1.2
            )
            well = QRectF(dock.left() + 6.0, dock.top() + 12.0, dw - 12.0, 11.0)
            painter.setBrush(QColor("#EDF0F7" if is_light else "#0C0F18"))
            painter.drawRoundedRect(well, 3.5, 3.5)
            for idx, h in enumerate((3.0, 6.0, 8.0, 5.0, 8.5, 6.0, 4.0, 7.0, 4.5, 3.0)):
                bx = well.left() + 7.0 + idx * 6.2
                painter.setBrush(accent)
                painter.drawRoundedRect(
                    QRectF(bx, well.center().y() - h / 2.0, 2.8, h), 1.4, 1.4
                )
        elif self.value == "Halo Orb":
            orb_r = 12.0
            ocy = cy - 4.5
            painter.setBrush(Qt.BrushStyle.NoBrush)
            ring = QColor(accent)
            ring.setAlpha(95)
            painter.setPen(QPen(ring, 1.0))
            painter.drawEllipse(QPointF(cx, ocy), orb_r + 4.0, orb_r + 4.0)
            painter.setPen(QPen(accent, 1.1))
            painter.setBrush(mini_surface)
            painter.drawEllipse(QPointF(cx, ocy), orb_r, orb_r)
            for idx, h in enumerate((4.0, 9.0, 6.0, 8.0, 4.0)):
                bx = cx - 8.5 + idx * 4.0
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(accent)
                painter.drawRoundedRect(QRectF(bx, ocy - h / 2.0, 2.0, h), 1.0, 1.0)
            tag = QRectF(cx - 22.0, ocy + orb_r + 3.0, 44.0, 7.0)
            painter.setBrush(QColor("#E2E6F2" if is_light else "#1D2335"))
            painter.drawRoundedRect(tag, 3.5, 3.5)
        elif self.value == "Liquid Prism":
            pw, ph = 92.0, 22.0
            pill = QRectF(cx - pw / 2.0, cy - ph / 2.0, pw, ph)
            painter.setPen(QPen(QColor("#38BDF8"), 1.15))
            painter.setBrush(mini_surface)
            painter.drawRoundedRect(pill, 6.5, 6.5)
            # Small diamond gem
            gx, gy = pill.left() + 10.0, cy
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#38BDF8"))
            painter.drawPolygon([QPointF(gx, gy - 3.5), QPointF(gx + 3.5, gy), QPointF(gx, gy + 3.5), QPointF(gx - 3.5, gy)])
            for idx, h in enumerate((4.0, 9.0, 6.0, 10.5, 7.0, 4.5)):
                bx = pill.left() + 20.0 + idx * 4.5
                painter.setBrush(accent)
                painter.drawRoundedRect(QRectF(bx, cy - h / 2.0, 2.3, h), 1.1, 1.1)
            painter.setBrush(mini_muted)
            painter.drawRoundedRect(QRectF(pill.left() + 52.0, cy - 1.5, 29.0, 3.0), 1.5, 1.5)
        elif self.value == "Crystal Notch":
            nw, nh = 74.0, 17.0
            notch = QRectF(cx - nw / 2.0, cy - nh / 2.0, nw, nh)
            painter.setPen(QPen(accent, 1.0))
            painter.setBrush(QColor("#0F1320" if not is_light else "#FFFFFF"))
            painter.drawRoundedRect(notch, nh / 2.0, nh / 2.0)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(accent)
            painter.drawEllipse(QPointF(notch.left() + 9.0, cy), 2.2, 2.2)
            painter.setBrush(mini_muted)
            painter.drawRoundedRect(QRectF(notch.left() + 16.0, cy - 1.5, 24.0, 3.0), 1.5, 1.5)
            for idx, h in enumerate((4.0, 7.5, 5.0, 6.5)):
                bx = notch.right() - 22.0 + idx * 4.2
                painter.setBrush(accent)
                painter.drawRoundedRect(QRectF(bx, cy - h / 2.0, 2.1, h), 1.0, 1.0)
        elif self.value == "Pulse Ring":
            ocy = cy - 4.0
            for rr, a in ((16.5, 55), (12.5, 100)):
                ring = QColor(accent)
                ring.setAlpha(a)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(ring, 1.0))
                painter.drawEllipse(QPointF(cx, ocy), rr, rr)
            painter.setPen(QPen(accent, 1.1))
            painter.setBrush(mini_surface)
            painter.drawEllipse(QPointF(cx, ocy), 9.0, 9.0)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(accent)
            painter.drawEllipse(QPointF(cx, ocy), 3.6, 3.6)
            tag = QRectF(cx - 20.0, ocy + 14.5, 40.0, 6.5)
            painter.setBrush(QColor("#E2E6F2" if is_light else "#1D2335"))
            painter.drawRoundedRect(tag, 3.2, 3.2)
        elif self.value == "Glass Bar":
            bw, bh = 98.0, 18.0
            bar = QRectF(cx - bw / 2.0, cy - bh / 2.0, bw, bh)
            painter.setPen(QPen(accent, 1.0))
            painter.setBrush(mini_surface)
            painter.drawRoundedRect(bar, bh / 2.0, bh / 2.0)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(accent)
            painter.drawEllipse(QPointF(bar.left() + 8.0, cy), 2.0, 2.0)
            for idx, h in enumerate((3.0, 5.5, 8.5, 6.0, 9.5, 7.0, 10.0, 6.0, 8.0, 5.0, 3.0)):
                bx = bar.left() + 15.0 + idx * 4.7
                painter.setBrush(accent)
                painter.drawRoundedRect(QRectF(bx, cy - h / 2.0, 2.2, h), 1.1, 1.1)
            painter.setBrush(mini_muted)
            painter.drawRoundedRect(QRectF(bar.right() - 26.0, cy - 1.5, 18.0, 3.0), 1.5, 1.5)
        else:  # Aurora Pill
            pw, ph = 92.0, 20.0
            pill = QRectF(cx - pw / 2.0, cy - ph / 2.0, pw, ph)
            painter.setPen(QPen(accent, 1.05))
            painter.setBrush(mini_surface)
            painter.drawRoundedRect(pill, ph / 2.0, ph / 2.0)
            for idx, h in enumerate((4.0, 8.5, 5.5, 9.5, 6.5, 4.0)):
                bx = pill.left() + 9.0 + idx * 4.2
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(accent)
                painter.drawRoundedRect(QRectF(bx, cy - h / 2.0, 2.2, h), 1.1, 1.1)
            painter.setPen(QPen(QColor("#CBD2E3" if is_light else "#2D3550"), 1.0))
            painter.drawLine(
                QPointF(pill.left() + 38.0, cy - 5.0),
                QPointF(pill.left() + 38.0, cy + 5.0),
            )
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(accent)
            painter.drawEllipse(QPointF(pill.left() + 45.0, cy), 2.0, 2.0)
            painter.setBrush(mini_muted)
            painter.drawRoundedRect(
                QRectF(pill.left() + 51.0, cy - 1.5, 29.0, 3.0), 1.5, 1.5
            )

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(0.75, 0.75, self.width() - 1.5, self.height() - 1.5)
        bg = _mix_color(
            QColor(Palette.BG_SURFACE), QColor(Palette.BG_SURFACE_ALT), self._hover
        )
        bg = _mix_color(bg, QColor(Palette.ACCENT_SUBTLE), self._select_anim_val)
        bd = _mix_color(
            QColor(Palette.BORDER_SUBTLE), QColor(Palette.BORDER_CONTROL), self._hover
        )
        bd = _mix_color(bd, QColor(Palette.ACCENT_PRIMARY), self._select_anim_val)

        painter.setPen(QPen(bd, 1.15 if self._selected else 1.0))
        painter.setBrush(bg)
        painter.drawRoundedRect(
            rect, float(Palette.RADIUS_MD), float(Palette.RADIUS_MD)
        )

        # Mini preview well
        preview_box = QRectF(9.0, 9.0, self.width() - 18.0, 44.0)
        self._draw_mini_preview(painter, preview_box)

        # Selection indicator dot
        if self._select_anim_val > 0.05:
            dot = QColor(Palette.ACCENT_PRIMARY)
            dot.setAlpha(int(255 * self._select_anim_val))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(dot)
            painter.drawEllipse(QPointF(self.width() - 15.0, 16.0), 3.2, 3.2)

        painter.setFont(ui_font(9.2, QFontWeightSemiBold()))
        painter.setPen(
            QColor(Palette.TEXT_PRIMARY if self._selected else Palette.TEXT_SECONDARY)
        )
        painter.drawText(
            QRectF(10.0, 56.0, self.width() - 20.0, 17.0),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self._title,
        )

        painter.setFont(ui_font(8.2))
        painter.setPen(QColor(Palette.TEXT_MUTED))
        painter.drawText(
            QRectF(10.0, 72.0, self.width() - 20.0, 15.0),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self._subtitle,
        )
        painter.end()


class FloatingWidgetStyleSelector(QWidget):
    """2x4 grid of interactive miniature preview cards for choosing the floating widget style."""

    selection_changed = Signal(str)

    def __init__(
        self, selected_value: str = "Aurora Pill", parent: QWidget | None = None
    ):
        super().__init__(parent)
        self._cards: dict[str, _FloatingStyleCard] = {}
        from PySide6.QtWidgets import QGridLayout

        layout = QGridLayout(self)
        layout.setContentsMargins(0, 4, 0, 2)
        layout.setHorizontalSpacing(10)
        layout.setVerticalSpacing(10)

        specs = (
            ("Aurora Pill", "Aurora Pill", "Signature glass bar"),
            ("Compact Capsule", "Compact", "Minimal micro-pill"),
            ("Spectrum Dock", "Spectrum Dock", "Studio wave & timer"),
            ("Halo Orb", "Halo Orb", "Radial voice orb"),
            ("Liquid Prism", "Liquid Prism", "Iridescent crystal"),
            ("Crystal Notch", "Crystal Notch", "Dynamic island pill"),
            ("Pulse Ring", "Pulse Ring", "Concentric ripples"),
            ("Glass Bar", "Glass Bar", "Wide cinema acrylic"),
        )
        for idx, (val, title, sub) in enumerate(specs):
            card = _FloatingStyleCard(val, title, sub, self)
            card.clicked.connect(self._on_card_clicked)
            row, col = divmod(idx, 4)
            layout.addWidget(card, row, col)
            self._cards[val] = card

        self.set_selected(selected_value, animate=False)

    def _on_card_clicked(self, value: str) -> None:
        self.set_selected(value, animate=True)
        self.selection_changed.emit(value)

    def set_selected(self, value: str, animate: bool = True) -> None:
        target = value if value in self._cards else "Aurora Pill"
        for val, card in self._cards.items():
            card.set_selected(val == target, animate=animate)


class StyledComboBox(QComboBox):
    """QComboBox with a crisp vector chevron-down indicator matching the theme."""

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        chevron = svg_pixmap(
            "chevron_down", color=Palette.TEXT_SECONDARY, size=14, dpr=2.0
        )
        x = self.width() - 22
        y = (self.height() - 14) // 2
        painter.drawPixmap(x, y, chevron)
        painter.end()


class ConfirmDialog(QDialog):
    """Smoothly animated dark modal dialog for confirmations and alerts."""

    def __init__(
        self,
        title: str,
        message: str,
        confirm_text: str = "Confirm",
        cancel_text: str = "Cancel",
        danger: bool = False,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMinimumWidth(380)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)

        card = QFrame()
        card.setStyleSheet(
            f"QFrame {{ background-color: {Palette.BG_SURFACE}; border: 1px solid {Palette.BORDER_CONTROL}; border-radius: 14px; }}"
        )
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(20, 18, 20, 16)
        card_layout.setSpacing(10)

        title_lbl = QLabel(title)
        title_lbl.setFont(ui_font(12, QFontWeightSemiBold()))
        card_layout.addWidget(title_lbl)

        msg_lbl = QLabel(message)
        msg_lbl.setWordWrap(True)
        msg_lbl.setStyleSheet(
            f"color: {Palette.TEXT_SECONDARY}; font-size: 12.5px; border: none;"
        )
        card_layout.addWidget(msg_lbl)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        if cancel_text:
            cancel_btn = AnimatedButton(cancel_text, variant="secondary")
            cancel_btn.clicked.connect(self.reject)
            btn_row.addWidget(cancel_btn)

        confirm_btn = AnimatedButton(
            confirm_text, variant="danger" if danger else "primary"
        )
        confirm_btn.clicked.connect(self.accept)
        btn_row.addWidget(confirm_btn)

        card_layout.addSpacing(4)
        card_layout.addLayout(btn_row)
        outer.addWidget(card)

        self.setWindowOpacity(0.0)
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(150)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if Palette.REDUCED_MOTION:
            self.setWindowOpacity(1.0)
        else:
            self._fade.start()
