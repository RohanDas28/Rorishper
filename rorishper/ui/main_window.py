"""Main application window with sidebar rail, animated page stack, update banner, and tray minimize."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QMainWindow, QVBoxLayout, QWidget

from rorishper import __version__
from rorishper.constants import APP_NAME
from rorishper.platform.win32 import apply_dark_rounded_window
from rorishper.ui.pages.about_page import AboutPage
from rorishper.ui.pages.history_page import HistoryPage
from rorishper.ui.pages.home_page import HomePage
from rorishper.ui.pages.settings_page import SettingsPage
from rorishper.ui.sidebar import SidebarNav
from rorishper.ui.styles.theme import Palette, load_app_icon
from rorishper.ui.widgets.animated_controls import UpdateBanner
from rorishper.ui.widgets.animated_stack import AnimatedStackedWidget


class MainWindow(QMainWindow):
    """Primary desktop window hosting sidebar navigation, workspace pages, and update banner."""

    update_banner_action = Signal()
    closing_to_quit = Signal()

    def __init__(
        self,
        models: list[str],
        settings_dict: dict,
        version_info: dict,
        cache_root: str,
        cuda_available: bool,
        can_minimize_to_tray_fn: Callable[[], bool],
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._can_minimize_to_tray = can_minimize_to_tray_fn
        self._force_quit = False
        self._dwm_applied = False

        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(load_app_icon())
        self.resize(1040, 720)
        self.setMinimumSize(880, 620)

        shell = QWidget()
        shell.setObjectName("MainShell")
        shell_layout = QHBoxLayout(shell)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)

        self.sidebar = SidebarNav(version=version_info.get("version", __version__))
        shell_layout.addWidget(self.sidebar)

        workspace = QFrame()
        workspace.setObjectName("WorkspacePane")
        ws_layout = QVBoxLayout(workspace)
        ws_layout.setContentsMargins(0, 0, 0, 0)
        ws_layout.setSpacing(0)

        banner_wrap = QWidget()
        bw_layout = QVBoxLayout(banner_wrap)
        bw_layout.setContentsMargins(24, 14, 24, 0)
        bw_layout.setSpacing(0)
        self.update_banner = UpdateBanner()
        self.update_banner.action_triggered.connect(self.update_banner_action.emit)
        bw_layout.addWidget(self.update_banner)
        ws_layout.addWidget(banner_wrap)

        self.stack = AnimatedStackedWidget()
        self.home_page = HomePage()
        self.history_page = HistoryPage()
        self.settings_page = SettingsPage(models=models, settings_dict=settings_dict, version_info=version_info)
        self.about_page = AboutPage(version_info=version_info, cache_root=cache_root, cuda_available=cuda_available)

        self._page_indices = {
            "home": self.stack.addWidget(self.home_page),
            "history": self.stack.addWidget(self.history_page),
            "settings": self.stack.addWidget(self.settings_page),
            "about": self.stack.addWidget(self.about_page),
        }
        ws_layout.addWidget(self.stack, 1)
        shell_layout.addWidget(workspace, 1)
        self.setCentralWidget(shell)

        self.sidebar.page_selected.connect(self.navigate_to)

    def navigate_to(self, page_key: str, animate: bool = True) -> None:
        idx = self._page_indices.get(page_key)
        if idx is None:
            return
        self.sidebar.set_active(page_key, animate=animate)
        self.stack.setCurrentIndex(idx, animate=animate)
        self._sync_visualizer_rendering()

    def _sync_visualizer_rendering(self) -> None:
        on_home = self.stack.currentIndex() == self._page_indices["home"]
        active = self.isVisible() and not self.isMinimized() and on_home
        self.home_page.visualizer.set_active_rendering(active)

    def restore_and_focus(self) -> None:
        self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()
        self._sync_visualizer_rendering()

    def prepare_force_quit(self) -> None:
        self._force_quit = True

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._dwm_applied:
            self._dwm_applied = True
            apply_dark_rounded_window(int(self.winId()), dark=(not Palette.is_light()))
        self._sync_visualizer_rendering()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._sync_visualizer_rendering()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self._sync_visualizer_rendering()

    def closeEvent(self, event) -> None:
        if not self._force_quit and self._can_minimize_to_tray():
            event.ignore()
            self.hide()
            return
        self.closing_to_quit.emit()
        event.accept()
