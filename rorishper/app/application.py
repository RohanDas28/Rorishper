"""PySide6 QApplication setup and lifecycle wrapper."""

from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from rorishper import __version__
from rorishper.app.controller import AppController
from rorishper.constants import APP_NAME, AUTHOR_NAME
from rorishper.platform.win32 import SingleInstanceGuard, set_windows_app_user_model_id
from rorishper.ui.styles.theme import load_app_icon, load_stylesheet


def create_qt_application(argv: list[str] | None = None) -> QApplication:
    """Create and configure QApplication with Windows AppUserModelID, DPI policy, and theme."""
    set_windows_app_user_model_id()
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setOrganizationName(AUTHOR_NAME)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(load_app_icon())
    stylesheet = load_stylesheet()
    if stylesheet:
        app.setStyleSheet(stylesheet)
    return app


def run_application(argv: list[str] | None = None) -> int:
    """Acquire single-instance lock, start controller, show window, and run Qt event loop."""
    guard = SingleInstanceGuard()
    if not guard.acquire():
        return 0

    try:
        app = create_qt_application(argv)
        controller = AppController(app=app, instance_guard=guard)
        controller.window.show()
        return app.exec()
    finally:
        guard.release()
