"""Native PySide6 QSystemTrayIcon service with dynamic state badges and animation."""

from __future__ import annotations

import math

from PySide6.QtCore import QObject, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from rorishper.constants import APP_NAME, ICONS_DIR
from rorishper.ui.styles.theme import Palette


class TrayService(QObject):
    """Manages Windows system tray icon, live animated state badges, and context menu."""

    _ANIMATED_STATES = ("listening", "transcribing", "loading")

    show_requested = Signal()
    command_palette_requested = Signal()
    preview_overlay_requested = Signal()
    reload_model_requested = Signal()
    quit_requested = Signal()

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._state = "loading"
        self._status_text = "Starting up…"
        self._anim_frame = 0
        self._base_logo: QPixmap | None = None
        self._static_cache: dict[str, QIcon] = {}

        self._tray: QSystemTrayIcon | None = None
        self._menu: QMenu | None = None
        self._status_action: QAction | None = None

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(180)
        self._anim_timer.timeout.connect(self._on_anim_tick)

        self._init_tray()

    def is_available(self) -> bool:
        return self._tray is not None and QSystemTrayIcon.isSystemTrayAvailable()

    def _init_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self._menu = QMenu()

        open_action = QAction("Open Rorishper", self._menu)
        font = open_action.font()
        font.setBold(True)
        open_action.setFont(font)
        open_action.triggered.connect(self.show_requested.emit)
        self._menu.addAction(open_action)

        self._status_action = QAction(self._status_text, self._menu)
        self._status_action.setEnabled(False)
        self._menu.addAction(self._status_action)

        self._menu.addSeparator()

        cmd_action = QAction("Command Palette", self._menu)
        cmd_action.triggered.connect(self.command_palette_requested.emit)
        self._menu.addAction(cmd_action)

        preview_action = QAction("Preview Floating Widget", self._menu)
        preview_action.triggered.connect(self.preview_overlay_requested.emit)
        self._menu.addAction(preview_action)

        reload_action = QAction("Reload Whisper Model", self._menu)
        reload_action.triggered.connect(self.reload_model_requested.emit)
        self._menu.addAction(reload_action)

        self._menu.addSeparator()

        quit_action = QAction("Quit Rorishper", self._menu)
        quit_action.triggered.connect(self.quit_requested.emit)
        self._menu.addAction(quit_action)

        self._tray = QSystemTrayIcon(self._make_icon("loading", 0), self)
        self._tray.setToolTip(f"{APP_NAME} · {self._status_text}")
        self._tray.setContextMenu(self._menu)
        self._tray.activated.connect(self._on_activated)
        self._tray.show()
        self._anim_timer.start()

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_requested.emit()

    def _get_base_logo(self, size: int = 64) -> QPixmap | None:
        if self._base_logo is not None:
            return self._base_logo
        for name in ("logo_clean.png", "app_mark.png", "logo.png"):
            path = ICONS_DIR / name
            if path.is_file():
                pix = QPixmap(str(path))
                if not pix.isNull():
                    self._base_logo = pix.scaled(
                        size,
                        size,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                    return self._base_logo
        return None

    def _make_icon(self, state: str, frame: int = 0) -> QIcon:
        is_animated = state in self._ANIMATED_STATES
        if not is_animated and state in self._static_cache:
            return self._static_cache[state]

        size = 64
        pix = QPixmap(size, size)
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        base = self._get_base_logo(size)
        if base is not None:
            painter.drawPixmap(0, 0, base)
        else:
            # Crisp vector fallback icon
            painter.setPen(QPen(QColor(Palette.ACCENT_PRIMARY), 3.0))
            painter.setBrush(QColor(Palette.BG_BASE))
            painter.drawRoundedRect(QRectF(3, 3, 58, 58), 16, 16)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(Palette.TEXT_PRIMARY))
            painter.drawRoundedRect(QRectF(25, 13, 14, 22), 7, 7)

        if state == "listening":
            pulse = frame % 3
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(
                QPen(
                    QColor(Palette.ACCENT_COBALT),
                    3.0,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                )
            )
            painter.drawArc(QRectF(10, 16, 12, 20), 105 * 16, 150 * 16)
            painter.drawArc(QRectF(42, 16, 12, 20), 285 * 16, 150 * 16)
            if pulse >= 1:
                col2 = QColor(
                    Palette.ACCENT_LAVENDER if pulse == 2 else Palette.ACCENT_PRIMARY
                )
                painter.setPen(
                    QPen(col2, 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
                )
                painter.drawArc(QRectF(4, 11, 14, 30), 105 * 16, 150 * 16)
                painter.drawArc(QRectF(46, 11, 14, 30), 285 * 16, 150 * 16)
        elif state == "transcribing":
            deg = (frame * 40) % 360
            rad = math.radians(deg)
            cx, cy, r = 32.0, 32.0, 24.0
            for offset, col in (
                (0.0, Palette.ACCENT_COBALT),
                (math.pi, Palette.ACCENT_LAVENDER),
            ):
                x = cx + r * math.cos(rad + offset)
                y = cy + r * math.sin(rad + offset)
                painter.setPen(QPen(QColor("#FFFFFF"), 1.4))
                painter.setBrush(QColor(col))
                painter.drawEllipse(QRectF(x - 4.2, y - 4.2, 8.4, 8.4))
        elif state == "loading":
            start_ang = (frame * 45) % 360
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(
                QPen(
                    QColor(Palette.STATE_LOADING),
                    4.0,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                )
            )
            painter.drawArc(QRectF(5, 5, 54, 54), -start_ang * 16, -110 * 16)

        # Status badge at bottom-right
        badge_col = QColor(Palette.STATE_COLORS.get(state, Palette.STATE_READY))
        bx, by = 50.0, 50.0
        br = 10.5 + (1.4 if (state == "listening" and frame % 2 == 0) else 0.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(Palette.BG_BASE))
        painter.drawEllipse(
            QRectF(bx - br - 2.4, by - br - 2.4, (br + 2.4) * 2, (br + 2.4) * 2)
        )

        painter.setPen(QPen(QColor("#FFFFFF"), 1.4))
        painter.setBrush(badge_col)
        painter.drawEllipse(QRectF(bx - br, by - br, br * 2, br * 2))

        painter.end()
        icon = QIcon(pix)
        if not is_animated:
            self._static_cache[state] = icon
        return icon

    def set_state(self, state: str, status_text: str) -> None:
        self._state = state
        self._status_text = status_text
        self._anim_frame = 0
        if self._tray is not None:
            self._tray.setIcon(self._make_icon(state, 0))
            self._tray.setToolTip(f"{APP_NAME} · {status_text}")
        if self._status_action is not None:
            self._status_action.setText(status_text)

        if state in self._ANIMATED_STATES:
            if not self._anim_timer.isActive():
                self._anim_timer.start()
        else:
            self._anim_timer.stop()

    def refresh_theme(self) -> None:
        self._static_cache.clear()
        self.set_state(self._state, self._status_text)

    def _on_anim_tick(self) -> None:
        if self._tray is None or self._state not in self._ANIMATED_STATES:
            self._anim_timer.stop()
            return
        self._anim_frame += 1
        self._tray.setIcon(self._make_icon(self._state, self._anim_frame))

    def stop(self) -> None:
        self._anim_timer.stop()
        if self._tray is not None:
            self._tray.hide()
            self._tray.deleteLater()
            self._tray = None
