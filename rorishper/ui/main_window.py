"""Main application window hosting collapsible navigation rail, 9 workspace pages, and toast overlay."""

from __future__ import annotations

import math
import time
from typing import Callable

from PySide6.QtCore import QEvent, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QGuiApplication,
    QKeySequence,
    QLinearGradient,
    QPainter,
    QRadialGradient,
    QShortcut,
)
from PySide6.QtWidgets import QFrame, QHBoxLayout, QMainWindow, QVBoxLayout, QWidget

from rorishper import __version__
from rorishper.config.dictionary import DictionaryManager
from rorishper.constants import APP_NAME
from rorishper.platform.win32 import apply_dark_rounded_window
from rorishper.ui.pages.about_page import AboutPage
from rorishper.ui.pages.ai_refinement_page import AiRefinementPage
from rorishper.ui.pages.appearance_page import AppearancePage
from rorishper.ui.pages.dictionary_page import DictionaryPage
from rorishper.ui.pages.history_page import HistoryPage
from rorishper.ui.pages.home_page import OverviewPage
from rorishper.ui.pages.voice_page import VoicePage
from rorishper.ui.pages.widgets_page import WidgetsPage
from rorishper.ui.sidebar import SidebarNav
from rorishper.ui.styles.theme import Palette, load_app_icon
from rorishper.ui.widgets.animated_controls import AnimatedButton, UpdateBanner
from rorishper.ui.widgets.animated_stack import AnimatedStackedWidget
from rorishper.ui.widgets.toast_overlay import ToastContainer


class _LiquidGlassShell(QWidget):
    """Main shell painting subtle ambient aurora light orbs behind translucent liquid-glass panels."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("MainShell")
        self._t0 = time.monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(48)
        self._timer.timeout.connect(self.update)

    def sync_animation(self) -> None:
        want = (
            self.isVisible()
            and Palette.is_glass()
            and Palette.AMBIENT_AURORA
            and not Palette.REDUCED_MOTION
        )
        if want and not self._timer.isActive():
            self._timer.start()
        elif not want and self._timer.isActive():
            self._timer.stop()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.sync_animation()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._timer.stop()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        is_light = Palette.is_light()

        # Deep smooth base gradient
        bg = QLinearGradient(0.0, 0.0, w, h)
        if is_light:
            bg.setColorAt(0.0, QColor("#EEF3FC"))
            bg.setColorAt(0.5, QColor("#F4F6FC"))
            bg.setColorAt(1.0, QColor("#EBEFF9"))
        else:
            bg.setColorAt(0.0, QColor("#080B14"))
            bg.setColorAt(0.5, QColor("#0B0F1B"))
            bg.setColorAt(1.0, QColor("#090C16"))
        painter.fillRect(self.rect(), bg)

        if Palette.is_glass() and Palette.AMBIENT_AURORA:
            phase = (
                (time.monotonic() - self._t0) * 0.22
                if not Palette.REDUCED_MOTION
                else 0.35
            )
            gi = max(0.25, min(1.0, Palette.GLASS_INTENSITY / 100.0))
            alpha_scale = (0.42 if is_light else 0.72) * (0.6 + 0.4 * gi)

            orbs = (
                (
                    Palette.ACCENT_PRIMARY,
                    0.22 + 0.06 * math.sin(phase),
                    0.18 + 0.05 * math.cos(phase * 0.8),
                    0.46,
                    92,
                ),
                (
                    Palette.ACCENT_COBALT,
                    0.78 + 0.05 * math.cos(phase * 0.9),
                    0.26 + 0.06 * math.sin(phase * 1.1),
                    0.42,
                    74,
                ),
                (
                    Palette.ACCENT_LAVENDER,
                    0.56 + 0.07 * math.sin(phase * 0.7 + 1.4),
                    0.82 + 0.05 * math.cos(phase * 0.85),
                    0.48,
                    68,
                ),
            )
            max_dim = max(w, h)
            for hex_col, fx, fy, fr, base_a in orbs:
                col = QColor(hex_col)
                col.setAlpha(int(min(180, base_a * alpha_scale)))
                zero = QColor(col)
                zero.setAlpha(0)
                grad = QRadialGradient(QPointF(w * fx, h * fy), max_dim * fr)
                grad.setColorAt(0.0, col)
                grad.setColorAt(0.55, QColor(col.red(), col.green(), col.blue(), int(col.alpha() * 0.28)))
                grad.setColorAt(1.0, zero)
                painter.fillRect(self.rect(), grad)
        painter.end()


class MainWindow(QMainWindow):
    """Primary desktop window hosting grouped navigation rail, workspace pages, and toast overlay."""

    update_restart_requested = Signal()
    closing_to_quit = Signal()
    command_palette_requested = Signal()

    def __init__(
        self,
        models: list[str],
        settings_dict: dict,
        version_info: dict,
        cache_root: str,
        cuda_available: bool,
        dictionary: DictionaryManager,
        gpu_status_fn,
        runtime_info_fn,
        can_minimize_to_tray_fn: Callable[[], bool],
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._can_minimize_to_tray = can_minimize_to_tray_fn
        self._force_quit = False
        self._dwm_applied = False

        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(load_app_icon())
        target_w, target_h = 1200, 780
        scr = QGuiApplication.primaryScreen()
        if scr is not None:
            avail = scr.availableGeometry()
            target_w = min(target_w, max(980, avail.width() - 60))
            target_h = min(target_h, max(660, avail.height() - 60))
        self.resize(target_w, target_h)
        self.setMinimumSize(980, 660)

        self._shell = _LiquidGlassShell()
        shell = self._shell
        shell_layout = QHBoxLayout(shell)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)

        self.sidebar = SidebarNav(version=version_info.get("version", __version__))
        self.sidebar.set_sidebar_mode(
            str(settings_dict.get("sidebar_mode", "expanded"))
        )
        self.sidebar.command_palette_requested.connect(
            self.command_palette_requested.emit
        )
        shell_layout.addWidget(self.sidebar)

        workspace = QFrame()
        workspace.setObjectName("WorkspacePane")
        ws_layout = QVBoxLayout(workspace)
        ws_layout.setContentsMargins(0, 0, 0, 0)
        ws_layout.setSpacing(0)

        # Reveal bar shown only when sidebar is hidden
        self._reveal_bar = QWidget()
        rb_lay = QHBoxLayout(self._reveal_bar)
        rb_lay.setContentsMargins(20, 10, 20, 0)
        rb_lay.setSpacing(8)
        self._show_sidebar_btn = AnimatedButton(
            "Menu", variant="secondary", icon_name="chevron_right"
        )
        self._show_sidebar_btn.setFixedHeight(28)
        self._show_sidebar_btn.clicked.connect(
            lambda: self.set_sidebar_mode("expanded")
        )
        rb_lay.addWidget(self._show_sidebar_btn)
        rb_lay.addStretch()
        self._reveal_bar.setVisible(
            str(settings_dict.get("sidebar_mode", "expanded")) == "hidden"
        )
        ws_layout.addWidget(self._reveal_bar)

        banner_wrap = QWidget()
        bw_layout = QVBoxLayout(banner_wrap)
        bw_layout.setContentsMargins(24, 12, 24, 0)
        bw_layout.setSpacing(0)
        self.update_banner = UpdateBanner()
        self.update_banner.action_triggered.connect(self.update_restart_requested.emit)
        bw_layout.addWidget(self.update_banner)
        ws_layout.addWidget(banner_wrap)

        self.stack = AnimatedStackedWidget()
        self.overview_page = OverviewPage()
        self.home_page = self.overview_page  # Compatibility alias
        self.history_page = HistoryPage(
            retention=str(settings_dict.get("history_retention", "session"))
        )
        self.dictionary_page = DictionaryPage(dictionary=dictionary)
        self.voice_page = VoicePage(models=models, settings_dict=settings_dict)
        self.ai_page = AiRefinementPage(settings_dict=settings_dict)
        self.widgets_page = WidgetsPage(settings_dict=settings_dict)
        self.appearance_page = AppearancePage(settings_dict=settings_dict)
        self.about_page = AboutPage(
            version_info=version_info,
            cache_root=cache_root,
            cuda_available=cuda_available,
        )

        self._page_indices = {
            "overview": self.stack.addWidget(self.overview_page),
            "history": self.stack.addWidget(self.history_page),
            "dictionary": self.stack.addWidget(self.dictionary_page),
            "voice": self.stack.addWidget(self.voice_page),
            "ai": self.stack.addWidget(self.ai_page),
            "widgets": self.stack.addWidget(self.widgets_page),
            "appearance": self.stack.addWidget(self.appearance_page),
            "about": self.stack.addWidget(self.about_page),
        }
        ws_layout.addWidget(self.stack, 1)
        shell_layout.addWidget(workspace, 1)
        self.setCentralWidget(shell)

        self.toast_container = ToastContainer(self)
        self.sidebar.page_selected.connect(self.navigate_to)

        self._cmd_shortcut = QShortcut(QKeySequence("Ctrl+K"), self)
        self._cmd_shortcut.activated.connect(self.command_palette_requested.emit)

    def navigate_to(self, page_key: str, animate: bool = True) -> None:
        alias = {"home": "overview", "settings": "voice"}.get(page_key, page_key)
        idx = self._page_indices.get(alias)
        if idx is None:
            return
        self.sidebar.set_active(alias, animate=animate)
        self.stack.setCurrentIndex(idx, animate=animate)
        self._sync_visualizer_rendering()

    def set_sidebar_mode(self, mode: str) -> None:
        self.sidebar.set_sidebar_mode(mode)
        self._reveal_bar.setVisible(mode == "hidden")
        self.appearance_page.set_sidebar_mode(mode)

    def show_toast(
        self, title: str, message: str = "", tone: str = "info", duration_ms: int = 3400
    ) -> None:
        self.toast_container.show_toast(
            title=title, message=message, tone=tone, duration_ms=duration_ms
        )

    def _sync_visualizer_rendering(self) -> None:
        on_overview = self.stack.currentIndex() == self._page_indices["overview"]
        active = self.isVisible() and not self.isMinimized() and on_overview
        self.overview_page.visualizer.set_active_rendering(active)

    def restore_and_focus(self) -> None:
        self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()
        self._sync_visualizer_rendering()

    def prepare_force_quit(self) -> None:
        self._force_quit = True

    def refresh_theme(self, theme_mode: str) -> None:
        apply_dark_rounded_window(
            int(self.winId()),
            dark=(not Palette.is_light()),
            backdrop_mode=Palette.GLASS_STYLE,
        )
        self._shell.sync_animation()
        self._shell.update()
        self.sidebar.refresh_theme()
        self.overview_page.refresh_theme(theme_mode)
        self.history_page.refresh_theme()
        self.dictionary_page.refresh_theme()
        self.voice_page.refresh_theme()
        self.ai_page.refresh_theme()
        self.widgets_page.refresh_theme()
        self.appearance_page.refresh_theme()
        self.about_page.refresh_theme()
        self.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "toast_container"):
            self.toast_container._reposition()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._dwm_applied:
            self._dwm_applied = True
            apply_dark_rounded_window(
                int(self.winId()),
                dark=(not Palette.is_light()),
                backdrop_mode=Palette.GLASS_STYLE,
            )
        self._shell.sync_animation()
        self._sync_visualizer_rendering()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._sync_visualizer_rendering()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self._sync_visualizer_rendering()
        elif event.type() == QEvent.Type.ApplicationPaletteChange:
            # Allows System theme mode to react if OS theme changes
            pass

    def closeEvent(self, event) -> None:
        if not self._force_quit and self._can_minimize_to_tray():
            event.ignore()
            self.hide()
            return
        self.closing_to_quit.emit()
        event.accept()
