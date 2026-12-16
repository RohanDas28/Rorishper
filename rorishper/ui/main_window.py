"""Main application window hosting collapsible navigation rail, 9 workspace pages, and toast overlay."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QEvent, Signal
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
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

        shell = QWidget()
        shell.setObjectName("MainShell")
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
        apply_dark_rounded_window(int(self.winId()), dark=(not Palette.is_light()))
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
            apply_dark_rounded_window(int(self.winId()), dark=(not Palette.is_light()))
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
