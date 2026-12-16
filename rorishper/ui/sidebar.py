"""Collapsible grouped navigation rail with sliding active pill, Command Palette trigger, and status footer."""

from __future__ import annotations

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPropertyAnimation,
    QRectF,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from rorishper import __version__
from rorishper.constants import APP_NAME
from rorishper.ui.styles.theme import Palette, load_brand_pixmap, svg_icon, ui_font
from rorishper.ui.widgets.animated_controls import AnimatedButton, StatusDot


class _SidebarNavButton(QWidget):
    """Individual sidebar destination item supporting expanded and compact icon-only modes."""

    clicked = Signal()

    def __init__(
        self, key: str, label: str, icon_name: str, parent: QWidget | None = None
    ):
        super().__init__(parent)
        self.key = key
        self._label = label
        self._icon_name = icon_name
        self._active = False
        self._compact = False
        self._hover = 0.0
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(34)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setToolTip(label)

        self._hover_anim = QPropertyAnimation(self, b"hoverLevel", self)
        self._hover_anim.setDuration(120)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    @Property(float)
    def hoverLevel(self) -> float:
        return self._hover

    @hoverLevel.setter
    def hoverLevel(self, val: float) -> None:
        self._hover = float(val)
        self.update()

    def set_compact(self, compact: bool) -> None:
        self._compact = bool(compact)
        self.update()

    def set_active(self, active: bool) -> None:
        if self._active != active:
            self._active = active
            self.update()

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        if Palette.REDUCED_MOTION:
            self._hover = 1.0
            self.update()
            return
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover)
        self._hover_anim.setEndValue(1.0)
        self._hover_anim.start()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        if Palette.REDUCED_MOTION:
            self._hover = 0.0
            self.update()
            return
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
            col = (
                QColor(0, 0, 0, round(12 * self._hover))
                if Palette.is_light()
                else QColor(255, 255, 255, round(12 * self._hover))
            )
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(col)
            painter.drawRoundedRect(
                QRectF(0, 1, self.width(), self.height() - 2),
                float(Palette.RADIUS_SM),
                float(Palette.RADIUS_SM),
            )

        icon_color = Palette.ACCENT_PRIMARY if self._active else Palette.TEXT_SECONDARY
        icon = svg_icon(self._icon_name, color=icon_color, size=16)

        if self._compact:
            parent_w = (
                self.parentWidget().width()
                if self.parentWidget() is not None
                else self.width()
            )
            vis_w = min(self.width(), parent_w) if parent_w > 0 else self.width()
            ix = round((vis_w - 16) / 2.0)
            iy = round((self.height() - 16) / 2.0)
            icon.paint(painter, ix, iy, 16, 16)
        else:
            icon.paint(painter, 12, int((self.height() - 16) / 2), 16, 16)
            weight = (
                self.font().Weight.DemiBold
                if self._active
                else self.font().Weight.Medium
            )
            painter.setFont(ui_font(9.5, weight))
            painter.setPen(
                QColor(Palette.TEXT_PRIMARY if self._active else Palette.TEXT_SECONDARY)
            )
            painter.drawText(
                QRectF(36.0, 0.0, self.width() - 42.0, float(self.height())),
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
        self._h = 34.0

        self._anim = QPropertyAnimation(self, b"indicatorY", self)
        self._anim.setDuration(180)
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
        if not animate or Palette.REDUCED_MOTION:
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
        rect = QRectF(0.0, self._y + 1.0, float(self.width()), self._h - 2.0)
        painter.setPen(QPen(QColor(Palette.ACCENT_BORDER), 1.0))
        painter.setBrush(QColor(Palette.ACCENT_SUBTLE))
        painter.drawRoundedRect(
            rect, float(Palette.RADIUS_SM), float(Palette.RADIUS_SM)
        )

        bar_rect = QRectF(0.5, self._y + 8.0, 3.0, self._h - 16.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(Palette.ACCENT_PRIMARY))
        painter.drawRoundedRect(bar_rect, 1.5, 1.5)
        painter.end()


class SidebarNav(QFrame):
    """Collapsible grouped navigation rail with Command Palette trigger and live status footer."""

    page_selected = Signal(str)
    command_palette_requested = Signal()
    collapse_toggled = Signal(str)  # new sidebar mode ("expanded" | "compact")

    def __init__(self, version: str = __version__, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("SidebarRail")
        self._mode = "expanded"
        self.setFixedWidth(226)

        self._buttons: dict[str, _SidebarNavButton] = {}
        self._group_labels: list[QLabel] = []
        self._current_key = "overview"

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 16, 12, 14)
        layout.setSpacing(12)

        # Brand Header
        brand_row = QHBoxLayout()
        brand_row.setSpacing(9)
        self._logo_lbl = QLabel()
        pix = load_brand_pixmap(30)
        if pix is not None:
            self._logo_lbl.setPixmap(pix)
        else:
            self._logo_lbl.setText("R")
            self._logo_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._logo_lbl.setStyleSheet(
                f"background-color: {Palette.ACCENT_PRIMARY}; color: white; border-radius: 8px; font-weight: 700; font-size: 15px;"
            )
        self._logo_lbl.setFixedSize(30, 30)
        brand_row.addWidget(self._logo_lbl)

        self._brand_meta = QWidget()
        bm_lay = QVBoxLayout(self._brand_meta)
        bm_lay.setContentsMargins(0, 0, 0, 0)
        bm_lay.setSpacing(1)
        name_row = QHBoxLayout()
        name_row.setSpacing(6)
        brand_title = QLabel(APP_NAME)
        brand_title.setObjectName("BrandTitle")
        name_row.addWidget(brand_title)
        self._ver_pill = QLabel(f"v{version}")
        self._ver_pill.setObjectName("VersionPill")
        name_row.addWidget(self._ver_pill)
        name_row.addStretch()
        bm_lay.addLayout(name_row)
        brand_row.addWidget(self._brand_meta, 1)

        self._collapse_btn = AnimatedButton(
            "", variant="ghost", icon_name="chevron_left"
        )
        self._collapse_btn.setFixedSize(26, 26)
        self._collapse_btn.setToolTip("Collapse sidebar")
        self._collapse_btn.clicked.connect(self._toggle_compact)
        brand_row.addWidget(self._collapse_btn)
        layout.addLayout(brand_row)

        # Command Palette Quick Trigger
        self._cmd_btn = AnimatedButton(
            "Commands  Ctrl+K", variant="secondary", icon_name="command"
        )
        self._cmd_btn.setFixedHeight(30)
        self._cmd_btn.setToolTip("Open Command Palette (Ctrl+K)")
        self._cmd_btn.clicked.connect(self.command_palette_requested.emit)
        layout.addWidget(self._cmd_btn)

        # Grouped Navigation Container
        self._nav_container = QWidget()
        self._indicator = _SlidingIndicatorOverlay(self._nav_container)
        nav_layout = QVBoxLayout(self._nav_container)
        nav_layout.setContentsMargins(0, 0, 0, 0)
        nav_layout.setSpacing(2)

        groups = (
            (
                "WORKSPACE",
                (
                    ("overview", "Overview", "home"),
                    ("history", "History", "history"),
                    ("dictionary", "Dictionary", "dictionary"),
                ),
            ),
            (
                "CONFIGURE",
                (
                    ("voice", "Voice & Dictation", "mic"),
                    ("ai", "AI Refinement", "sparkles"),
                    ("widgets", "Floating Indicator", "widgets"),
                    ("appearance", "Appearance", "palette"),
                ),
            ),
        )

        for g_idx, (group_title, items) in enumerate(groups):
            if g_idx > 0:
                nav_layout.addSpacing(8)
            g_lbl = QLabel(group_title)
            g_lbl.setObjectName("SectionMicroLabel")
            g_lbl.setContentsMargins(10, 2, 4, 2)
            nav_layout.addWidget(g_lbl)
            self._group_labels.append(g_lbl)

            for key, title, icon_name in items:
                btn = _SidebarNavButton(key, title, icon_name, self._nav_container)
                btn.clicked.connect(lambda k=key: self._on_btn_clicked(k))
                nav_layout.addWidget(btn)
                self._buttons[key] = btn

        nav_layout.addSpacing(8)
        about_btn = _SidebarNavButton(
            "about", "About & Setup", "about", self._nav_container
        )
        about_btn.clicked.connect(lambda: self._on_btn_clicked("about"))
        nav_layout.addWidget(about_btn)
        self._buttons["about"] = about_btn

        self._indicator.lower()
        layout.addWidget(self._nav_container)
        layout.addStretch(1)

        # Bottom Live Status Card
        self._status_box = QFrame()
        self._status_box.setObjectName("StatusPill")
        sb_layout = QVBoxLayout(self._status_box)
        sb_layout.setContentsMargins(10, 9, 10, 9)
        sb_layout.setSpacing(3)

        top_status = QHBoxLayout()
        top_status.setSpacing(7)
        self._status_dot = StatusDot()
        self._state_label = QLabel("Loading Model")
        self._state_label.setFont(
            ui_font(9.2, self._state_label.font().Weight.DemiBold)
        )
        top_status.addWidget(self._status_dot)
        top_status.addWidget(self._state_label, 1)

        self._sub_label = QLabel("Initializing…")
        self._sub_label.setObjectName("MutedText")
        self._sub_label.setStyleSheet("font-size: 11px;")
        self._sub_label.setWordWrap(True)

        sb_layout.addLayout(top_status)
        sb_layout.addWidget(self._sub_label)
        layout.addWidget(self._status_box)

        self.set_active("overview", animate=False)

    def _toggle_compact(self) -> None:
        next_mode = "compact" if self._mode == "expanded" else "expanded"
        self.set_sidebar_mode(next_mode)
        self.collapse_toggled.emit(next_mode)

    def _sync_indicator(self) -> None:
        if self._nav_container.layout() is not None:
            self._nav_container.layout().activate()
        if self._current_key in self._buttons:
            target = self._buttons[self._current_key]
            self._indicator.setGeometry(
                0, 0, self._nav_container.width(), self._nav_container.height()
            )
            self._indicator.move_to(
                float(target.y()), float(target.height()), animate=False
            )

    def set_sidebar_mode(self, mode: str) -> None:
        norm = mode if mode in ("expanded", "compact", "hidden") else "expanded"
        self._mode = norm
        if norm == "hidden":
            self.setVisible(False)
            return
        self.setVisible(True)
        compact = norm == "compact"
        self.setFixedWidth(68 if compact else 226)
        self._logo_lbl.setVisible(not compact)
        self._brand_meta.setVisible(not compact)
        self._status_box.setVisible(not compact)
        for lbl in self._group_labels:
            lbl.setVisible(not compact)
        for btn in self._buttons.values():
            btn.set_compact(compact)
        if compact:
            self._cmd_btn.setText("")
            self._cmd_btn.set_variant("secondary", icon_name="command")
            self._collapse_btn.setFixedSize(44, 28)
            self._collapse_btn.set_variant("ghost", icon_name="chevron_right")
            self._collapse_btn.setToolTip("Expand sidebar")
        else:
            self._cmd_btn.setText("Commands  Ctrl+K")
            self._cmd_btn.set_variant("secondary", icon_name="command")
            self._collapse_btn.setFixedSize(26, 26)
            self._collapse_btn.set_variant("ghost", icon_name="chevron_left")
            self._collapse_btn.setToolTip("Collapse sidebar")
        if self.layout() is not None:
            self.layout().activate()
        self._sync_indicator()
        QTimer.singleShot(0, self._sync_indicator)
        self.update()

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
        self._indicator.setGeometry(
            0, 0, self._nav_container.width(), self._nav_container.height()
        )
        self._indicator.move_to(
            float(target.y()), float(target.height()), animate=animate
        )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._indicator.setGeometry(
            0, 0, self._nav_container.width(), self._nav_container.height()
        )
        if self._current_key in self._buttons:
            target = self._buttons[self._current_key]
            self._indicator.move_to(
                float(target.y()), float(target.height()), animate=False
            )

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._current_key in self._buttons:
            target = self._buttons[self._current_key]
            self._indicator.setGeometry(
                0, 0, self._nav_container.width(), self._nav_container.height()
            )
            self._indicator.move_to(
                float(target.y()), float(target.height()), animate=False
            )

    def set_version(self, version: str) -> None:
        self._ver_pill.setText(f"v{version}")

    def refresh_theme(self) -> None:
        self._collapse_btn.set_variant(
            "ghost",
            icon_name="chevron_right" if self._mode == "compact" else "chevron_left",
        )
        self._cmd_btn.set_variant("secondary", icon_name="command")
        self.update()

    def update_status(self, state: str, state_title: str, detail: str) -> None:
        col = Palette.STATE_COLORS.get(state, Palette.STATE_READY)
        pulse = state in ("listening", "transcribing", "loading", "waking")
        self._status_dot.set_state_color(col, pulse=pulse)
        self._state_label.setText(state_title)
        self._sub_label.setText(detail)
