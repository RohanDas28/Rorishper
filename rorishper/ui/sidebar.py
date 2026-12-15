"""Compact navigation sidebar with animated sliding active indicator and live status footer."""

from __future__ import annotations

from PySide6.QtCore import (
    QEasingCurve,
    Property,
    QPropertyAnimation,
    QRectF,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from rorishper import __version__
from rorishper.constants import APP_NAME
from rorishper.ui.styles.theme import Palette, load_brand_pixmap, svg_icon, ui_font
from rorishper.ui.widgets.animated_controls import StatusDot


class _SidebarNavButton(QWidget):
    """Individual sidebar destination item with smooth hover tint and SVG icon."""

    clicked = Signal()

    def __init__(self, key: str, label: str, icon_name: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.key = key
        self._label = label
        self._icon_name = icon_name
        self._active = False
        self._hover = 0.0
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(38)

        self._hover_anim = QPropertyAnimation(self, b"hoverLevel", self)
        self._hover_anim.setDuration(130)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    @Property(float)
    def hoverLevel(self) -> float:
        return self._hover

    @hoverLevel.setter
    def hoverLevel(self, val: float) -> None:
        self._hover = float(val)
        self.update()

    def set_active(self, active: bool) -> None:
        if self._active != active:
            self._active = active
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

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        if not self._active and self._hover > 0.01:
            col = QColor(255, 255, 255, round(12 * self._hover))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(col)
            painter.drawRoundedRect(QRectF(0, 1, self.width(), self.height() - 2), 9.0, 9.0)

        icon_color = Palette.TEXT_PRIMARY if self._active else Palette.TEXT_SECONDARY
        icon = svg_icon(self._icon_name, color=icon_color, size=17)
        icon.paint(painter, 14, int((self.height() - 17) / 2), 17, 17)

        weight = self.font().Weight.DemiBold if self._active else self.font().Weight.Medium
        painter.setFont(ui_font(9.8, weight))
        painter.setPen(QColor(Palette.TEXT_PRIMARY if self._active else Palette.TEXT_SECONDARY))
        painter.drawText(
            QRectF(42.0, 0.0, self.width() - 50.0, float(self.height())),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self._label,
        )
        painter.end()


class _SlidingIndicatorOverlay(QWidget):
    """Paints the sliding active pill behind sidebar items smoothly."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._y = 0.0
        self._h = 38.0

        self._anim = QPropertyAnimation(self, b"indicatorY", self)
        self._anim.setDuration(190)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    @Property(float)
    def indicatorY(self) -> float:
        return self._y

    @indicatorY.setter
    def indicatorY(self, val: float) -> None:
        self._y = float(val)
        self.update()

    def move_to(self, target_y: float, target_h: float, animate: bool = True) -> None:
        self._h = target_h
        if not animate:
            self._anim.stop()
            self._y = target_y
            self.update()
            return
        self._anim.stop()
        self._anim.setStartValue(self._y)
        self._anim.setEndValue(target_y)
        self._anim.start()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        is_light = Palette.is_light()
        rect = QRectF(0.0, self._y + 1.0, float(self.width()), self._h - 2.0)
        painter.setPen(QPen(QColor("#D0C9FA" if is_light else "#292C4E"), 1.0))
        painter.setBrush(QColor("#EFECFD" if is_light else "#1A1E33"))
        painter.drawRoundedRect(rect, 9.0, 9.0)

        # Crisp left accent rail inside active pill
        bar_rect = QRectF(0.5, self._y + 9.0, 3.0, self._h - 18.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(Palette.ACCENT_PRIMARY))
        painter.drawRoundedRect(bar_rect, 1.5, 1.5)
        painter.end()


class SidebarNav(QFrame):
    """Left navigation rail with brand mark, animated active indicator, and live state summary."""

    page_selected = Signal(str)

    def __init__(self, version: str = __version__, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("SidebarRail")
        self.setFixedWidth(214)

        self._buttons: dict[str, _SidebarNavButton] = {}
        self._current_key = "home"

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 18, 14, 16)
        layout.setSpacing(16)

        # Brand Header
        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        logo_lbl = QLabel()
        pix = load_brand_pixmap(32)
        if pix is not None:
            logo_lbl.setPixmap(pix)
        else:
            logo_lbl.setText("R")
            logo_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            logo_lbl.setStyleSheet(
                "background-color: #7C6CF0; color: white; border-radius: 9px; font-weight: 700; font-size: 16px;"
            )
        logo_lbl.setFixedSize(32, 32)
        brand_row.addWidget(logo_lbl)

        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        name_row = QHBoxLayout()
        name_row.setSpacing(6)
        brand_title = QLabel(APP_NAME)
        brand_title.setObjectName("BrandTitle")
        name_row.addWidget(brand_title)

        self._ver_pill = QLabel(f"v{version}")
        self._ver_pill.setObjectName("VersionPill")
        name_row.addWidget(self._ver_pill)
        name_row.addStretch()

        tagline = QLabel("Voice Dictation")
        tagline.setObjectName("MutedText")
        tagline.setStyleSheet("font-size: 11px;")
        title_col.addLayout(name_row)
        title_col.addWidget(tagline)
        brand_row.addLayout(title_col, 1)
        layout.addLayout(brand_row)

        # Navigation Container
        self._nav_container = QWidget()
        self._indicator = _SlidingIndicatorOverlay(self._nav_container)
        nav_layout = QVBoxLayout(self._nav_container)
        nav_layout.setContentsMargins(0, 0, 0, 0)
        nav_layout.setSpacing(4)

        items = (
            ("home", "Home", "home"),
            ("history", "History", "history"),
            ("settings", "Settings", "settings"),
            ("about", "About", "about"),
        )
        for key, title, icon_name in items:
            btn = _SidebarNavButton(key, title, icon_name, self._nav_container)
            btn.clicked.connect(lambda k=key: self._on_btn_clicked(k))
            nav_layout.addWidget(btn)
            self._buttons[key] = btn

        self._indicator.lower()
        layout.addWidget(self._nav_container)
        layout.addStretch(1)

        # Bottom Live Status Card
        status_box = QFrame()
        status_box.setObjectName("StatusPill")
        sb_layout = QVBoxLayout(status_box)
        sb_layout.setContentsMargins(11, 10, 11, 10)
        sb_layout.setSpacing(4)

        top_status = QHBoxLayout()
        top_status.setSpacing(7)
        self._status_dot = StatusDot()
        self._state_label = QLabel("Loading Model")
        self._state_label.setFont(ui_font(9.5, self._state_label.font().Weight.DemiBold))
        top_status.addWidget(self._status_dot)
        top_status.addWidget(self._state_label, 1)

        self._sub_label = QLabel("Initializing…")
        self._sub_label.setObjectName("MutedText")
        self._sub_label.setStyleSheet("font-size: 11px;")
        self._sub_label.setWordWrap(True)

        sb_layout.addLayout(top_status)
        sb_layout.addWidget(self._sub_label)
        layout.addWidget(status_box)

        self.set_active("home", animate=False)

    def _on_btn_clicked(self, key: str) -> None:
        self.set_active(key, animate=True)
        self.page_selected.emit(key)

    def set_active(self, key: str, animate: bool = True) -> None:
        if key not in self._buttons:
            return
        self._current_key = key
        for k, btn in self._buttons.items():
            btn.set_active(k == key)
        target = self._buttons[key]
        self._indicator.setGeometry(0, 0, self._nav_container.width(), self._nav_container.height())
        self._indicator.move_to(float(target.y()), float(target.height()), animate=animate)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._indicator.setGeometry(0, 0, self._nav_container.width(), self._nav_container.height())
        if self._current_key in self._buttons:
            target = self._buttons[self._current_key]
            self._indicator.move_to(float(target.y()), float(target.height()), animate=False)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._current_key in self._buttons:
            target = self._buttons[self._current_key]
            self._indicator.setGeometry(0, 0, self._nav_container.width(), self._nav_container.height())
            self._indicator.move_to(float(target.y()), float(target.height()), animate=False)

    def set_version(self, version: str) -> None:
        self._ver_pill.setText(f"v{version}")

    def update_status(self, state: str, state_title: str, detail: str) -> None:
        col = Palette.STATE_COLORS.get(state, Palette.STATE_READY)
        pulse = state in ("listening", "transcribing", "loading", "waking")
        self._status_dot.set_state_color(col, pulse=pulse)
        self._state_label.setText(state_title)
        self._sub_label.setText(detail)
