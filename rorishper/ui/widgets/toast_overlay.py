"""Non-intrusive in-app toast notification overlay for Rorishper."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt, QTimer
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from rorishper.ui.styles.theme import Palette, svg_icon, ui_font
from rorishper.ui.widgets.animated_controls import AnimatedButton


class _ToastCard(QFrame):
    """Single compact notification card with tone bar and auto-dismiss."""

    def __init__(
        self,
        title: str,
        message: str = "",
        tone: str = "info",
        duration_ms: int = 3400,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        tone_map = {
            "success": (Palette.STATE_READY, "check"),
            "warning": (Palette.STATE_LOADING, "about"),
            "error": (Palette.STATE_ERROR, "x"),
            "info": (Palette.ACCENT_PRIMARY, "sparkles"),
        }
        accent_hex, icon_name = tone_map.get(tone, tone_map["info"])

        self.setStyleSheet(
            f"_ToastCard {{ background-color: {Palette.BG_ELEVATED}; "
            f"border: 1px solid {Palette.BORDER_CONTROL}; "
            f"border-left: 3px solid {accent_hex}; "
            f"border-radius: {Palette.RADIUS_MD}px; }}"
        )
        self.setMaximumWidth(360)
        self.setMinimumWidth(250)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 9, 10, 9)
        lay.setSpacing(10)

        ic = QLabel()
        ic.setPixmap(svg_icon(icon_name, accent_hex, 15).pixmap(15, 15))
        lay.addWidget(ic, 0, Qt.AlignmentFlag.AlignTop)

        col = QVBoxLayout()
        col.setSpacing(2)
        t_lbl = QLabel(title)
        t_lbl.setFont(ui_font(9.5, t_lbl.font().Weight.DemiBold))
        t_lbl.setWordWrap(True)
        col.addWidget(t_lbl)
        if message:
            m_lbl = QLabel(message)
            m_lbl.setObjectName("MutedText")
            m_lbl.setStyleSheet("font-size: 11px;")
            m_lbl.setWordWrap(True)
            col.addWidget(m_lbl)
        lay.addLayout(col, 1)

        close_btn = AnimatedButton("", variant="ghost", icon_name="x")
        close_btn.setFixedSize(22, 22)
        close_btn.clicked.connect(self.dismiss)
        lay.addWidget(close_btn, 0, Qt.AlignmentFlag.AlignTop)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.dismiss)
        if duration_ms > 0:
            self._timer.start(duration_ms)

        if not Palette.REDUCED_MOTION:
            self.setWindowOpacity(0.0)
            self._fade = QPropertyAnimation(self, b"windowOpacity", self)
            self._fade.setDuration(140)
            self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._fade.setStartValue(0.0)
            self._fade.setEndValue(1.0)
            self._fade.start()

    def dismiss(self) -> None:
        self._timer.stop()
        self.hide()
        self.deleteLater()


class ToastContainer(QWidget):
    """Bottom-right non-blocking toast stack hosted inside MainWindow."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(8)
        self._layout.addStretch(1)
        self.hide()

    def show_toast(
        self, title: str, message: str = "", tone: str = "info", duration_ms: int = 3400
    ) -> None:
        # Cap at 3 simultaneous toasts
        while self._layout.count() > 3:
            item = self._layout.takeAt(1)
            if item and item.widget():
                w = item.widget()
                w.hide()
                w.deleteLater()

        card = _ToastCard(
            title, message=message, tone=tone, duration_ms=duration_ms, parent=self
        )
        card.destroyed.connect(self._reposition)
        self._layout.addWidget(card)
        self.show()
        self._reposition()

    def _reposition(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        # Check if any visible toast cards remain
        has_cards = any(
            self._layout.itemAt(i) and self._layout.itemAt(i).widget() is not None
            for i in range(self._layout.count())
        )
        if not has_cards:
            self.hide()
            return
        self.adjustSize()
        w = min(370, max(260, self.sizeHint().width()))
        h = self.sizeHint().height()
        self.setGeometry(
            max(12, parent.width() - w - 20),
            max(12, parent.height() - h - 18),
            w,
            h,
        )
        self.raise_()
