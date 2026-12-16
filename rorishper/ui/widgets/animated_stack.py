"""Smooth crossfade + subtle slide stacked page container handling rapid page changes."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPoint, QRect, Qt, QVariantAnimation
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QStackedLayout, QWidget

from rorishper.ui.styles.theme import Palette


class _TransitionCurtain(QWidget):
    """Lightweight temporary overlay painting outgoing/incoming snapshots during transitions."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._old_pix: QPixmap | None = None
        self._new_pix: QPixmap | None = None
        self._progress = 1.0
        self._direction = 1
        self.hide()

    def begin(self, old_pix: QPixmap, new_pix: QPixmap, direction: int) -> None:
        self._old_pix = old_pix
        self._new_pix = new_pix
        self._progress = 0.0
        self._direction = direction
        self.setGeometry(self.parentWidget().rect())
        self.raise_()
        self.show()
        self.update()

    def set_progress(self, progress: float) -> None:
        self._progress = max(0.0, min(1.0, float(progress)))
        self.update()

    def finish(self) -> None:
        self._old_pix = None
        self._new_pix = None
        self.hide()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        p = self._progress
        shift = 10.0 * self._direction

        if self._old_pix is not None and not self._old_pix.isNull():
            painter.setOpacity(max(0.0, 1.0 - p * 1.15))
            painter.drawPixmap(QPoint(0, int(round(-shift * 0.45 * p))), self._old_pix)

        if self._new_pix is not None and not self._new_pix.isNull():
            painter.setOpacity(p)
            painter.drawPixmap(QPoint(0, int(round(shift * (1.0 - p)))), self._new_pix)

        painter.end()


class AnimatedStackedWidget(QWidget):
    """Page container with smooth crossfade/slide transitions and clean interruption recovery."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._layout = QStackedLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._curtain = _TransitionCurtain(self)

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(175)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.valueChanged.connect(self._curtain.set_progress)
        self._anim.finished.connect(self._on_finished)

    def addWidget(self, widget: QWidget) -> int:
        return self._layout.addWidget(widget)

    def currentIndex(self) -> int:
        return self._layout.currentIndex()

    def currentWidget(self) -> QWidget | None:
        return self._layout.currentWidget()

    def widget(self, index: int) -> QWidget | None:
        return self._layout.widget(index)

    def setCurrentIndex(self, index: int, animate: bool = True) -> None:
        if index < 0 or index >= self._layout.count():
            return
        cur_idx = self._layout.currentIndex()
        if index == cur_idx:
            return

        if (
            not animate
            or Palette.REDUCED_MOTION
            or not self.isVisible()
            or self.width() <= 0
            or self.height() <= 0
        ):
            self._anim.stop()
            self._curtain.finish()
            self._layout.setCurrentIndex(index)
            return

        # Capture current visible composite (handles mid-transition interruptions seamlessly!)
        if self._curtain.isVisible():
            old_pix = self._curtain.grab()
            self._anim.stop()
            self._curtain.finish()
        else:
            old_widget = self._layout.currentWidget()
            old_pix = old_widget.grab() if old_widget is not None else QPixmap()

        direction = 1 if index > cur_idx else -1
        self._layout.setCurrentIndex(index)
        target = self._layout.currentWidget()
        if target is None:
            return
        target.resize(self.size())
        if target.layout() is not None:
            target.layout().activate()
        new_pix = target.grab()

        self._curtain.begin(old_pix, new_pix, direction)
        self._anim.start()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._curtain.isVisible():
            self._curtain.setGeometry(QRect(0, 0, self.width(), self.height()))

    def _on_finished(self) -> None:
        self._curtain.finish()
