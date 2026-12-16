"""Clipboard preservation and Win32 SendInput auto-paste service."""

from __future__ import annotations

import logging
import os
import threading
import time
from typing import Callable

import pyperclip
from PySide6.QtCore import QObject, Signal

from rorishper.platform.win32 import (
    get_clipboard_sequence_number,
    is_clipboard_unicode_available,
    is_foreground_blocked_by_uipi,
    is_key_down,
    send_ctrl_v_via_sendinput,
)


class PasteService(QObject):
    """Copies transcribed text and pastes via SendInput off the GUI thread."""

    paste_status = Signal(str, str)  # message, tone

    def __init__(
        self,
        is_recording_fn: Callable[[], bool],
        set_suppress_fn: Callable[[bool], None],
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self._is_recording = is_recording_fn
        self._set_suppress = set_suppress_fn
        self._paste_lock = threading.Lock()

    def copy_to_clipboard(self, text: str) -> bool:
        if not text:
            return False
        try:
            pyperclip.copy(text)
            return True
        except Exception:
            return False

    def paste_async(self, text: str) -> None:
        """Copy text and paste into active foreground application safely off the UI thread."""
        if not text:
            return

        def _worker() -> None:
            with self._paste_lock:
                if os.name == "nt" and is_foreground_blocked_by_uipi():
                    try:
                        pyperclip.copy(text)
                        self.paste_status.emit(
                            "Copied · cannot auto-paste into admin window (UIPI)",
                            "warning",
                        )
                    except Exception as exc:
                        self.paste_status.emit(f"Copy failed: {exc}", "error")
                    return

                prev_text: str | None = None
                seq_after_copy = 0
                try:
                    if os.name == "nt" and is_clipboard_unicode_available():
                        prev_text = pyperclip.paste()
                    pyperclip.copy(text)
                    if os.name == "nt":
                        seq_after_copy = get_clipboard_sequence_number()
                except Exception as exc:
                    self.paste_status.emit(f"Copied, but paste failed: {exc}", "error")
                    return

                time.sleep(0.08)

                deadline = time.monotonic() + 0.25
                while time.monotonic() < deadline:
                    if self._is_recording():
                        break
                    non_ctrl_down = any(is_key_down(k) for k in ("alt", "shift", "win"))
                    if not non_ctrl_down:
                        break
                    time.sleep(0.02)

                if self._is_recording() or any(
                    is_key_down(k) for k in ("alt", "shift", "win")
                ):
                    self.paste_status.emit(
                        "Copied to clipboard (paste with Ctrl+V)", "warning"
                    )
                    return

                pasted = False
                try:
                    self._set_suppress(True)
                    pasted = send_ctrl_v_via_sendinput()
                    time.sleep(0.04)
                except Exception as exc:
                    self.paste_status.emit(f"Copied, but paste failed: {exc}", "error")
                    return
                finally:
                    self._set_suppress(False)

                if not pasted:
                    self.paste_status.emit(
                        "Copied · paste manually (window blocked SendInput)",
                        "warning",
                    )
                    return

                if prev_text is not None:
                    time.sleep(0.30)
                    try:
                        if (
                            os.name != "nt"
                            or get_clipboard_sequence_number() == seq_after_copy
                        ):
                            pyperclip.copy(prev_text)
                    except Exception as exc:
                        logging.getLogger(__name__).debug(
                            "Clipboard restore skipped: %s", exc
                        )

        threading.Thread(
            target=_worker, name="RorishperPasteWorker", daemon=True
        ).start()
