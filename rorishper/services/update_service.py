"""Qt signal-based service wrapping updater.py for non-blocking checks, staged installs, and rollback."""

from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Signal

import updater


class UpdateService(QObject):
    """Background update orchestration with progress, staged apply, and rollback signals."""

    check_finished = Signal(bool, object, str, bool)  # has_update, info, message, is_manual
    progress_changed = Signal(str, int, str)  # stage, pct, message
    stage_finished = Signal(bool, object, str)  # success, staged_result, message
    rollback_finished = Signal(bool, str)  # success, message

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._busy = False

    def is_busy(self) -> bool:
        return self._busy

    @staticmethod
    def get_local_version_info() -> dict:
        return updater.get_local_version_info()

    @staticmethod
    def has_backup() -> bool:
        return updater.has_recoverable_backup()

    def check_updates_async(self, manual: bool = False) -> None:
        if self._busy:
            return

        def _worker() -> None:
            try:
                has_update, info, msg = updater.check_for_updates()
                self.check_finished.emit(has_update, info, msg, manual)
            except Exception as exc:
                self.check_finished.emit(False, None, f"Error checking updates: {exc}", manual)

        threading.Thread(target=_worker, name="RorishperUpdateCheck", daemon=True).start()

    def stage_update_async(self, update_info: dict) -> None:
        if self._busy:
            return
        self._busy = True

        def _progress(stage: str, pct: int, message: str) -> None:
            self.progress_changed.emit(stage, pct, message)

        def _worker() -> None:
            try:
                success, staged_data, msg = updater.stage_update(update_info, progress_callback=_progress)
                self._busy = False
                self.stage_finished.emit(success, staged_data, msg)
            except Exception as exc:
                self._busy = False
                self.stage_finished.emit(False, None, f"Update staging error: {exc}")

        threading.Thread(target=_worker, name="RorishperUpdateStage", daemon=True).start()

    def apply_staged_and_restart(self, staged_data: dict, on_before_quit) -> tuple[bool, str]:
        """Launch external staged installer (or perform git/sync apply) and restart safely."""
        return updater.launch_staged_installer_and_restart(staged_data, on_before_quit=on_before_quit)

    def rollback_async(self) -> None:
        if self._busy:
            return
        self._busy = True

        def _worker() -> None:
            try:
                ok, msg = updater.rollback_from_backup()
                self._busy = False
                self.rollback_finished.emit(ok, msg)
            except Exception as exc:
                self._busy = False
                self.rollback_finished.emit(False, f"Rollback failed: {exc}")

        threading.Thread(target=_worker, name="RorishperUpdateRollback", daemon=True).start()
