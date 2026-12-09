"""Push-to-talk hardware hotkey poller and key-capture service."""

from __future__ import annotations

import threading
import time
from typing import Callable

from PySide6.QtCore import QObject, Signal

from rorishper.config.settings import CAPTURE_VK_TO_TOKEN, normalize_key_token
from rorishper.constants import HOTKEY_HOLD_DELAY_SECONDS
from rorishper.platform.win32 import get_token_vks, is_key_down, is_vk_down


class HotkeyService(QObject):
    """Dedicated GetAsyncKeyState poller supporting hold delay, extra-key guard, and live capture."""

    capture_completed = Signal(object)  # set[str]
    capture_cancelled = Signal()

    def __init__(
        self,
        initial_hotkey: set[str] | list[str],
        is_recording_fn: Callable[[], bool],
        on_start: Callable[[], None],
        on_stop: Callable[[], None],
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self._lock = threading.Lock()
        self._hotkey: set[str] = {normalize_key_token(k) for k in initial_hotkey if str(k).strip()}
        self._allowed_vks: set[int] = self._compute_allowed_vks(self._hotkey)
        self._is_recording = is_recording_fn
        self._on_start = on_start
        self._on_stop = on_stop

        self._stop_requested = False
        self.suppress_shortcut = False

        self._hold_start: float | None = None
        self._aborted_until_release = False

        self.capturing = False
        self._capture_cancelling = False
        self._capture_keys: set[str] = set()
        self._capture_was_down = False
        self._capture_ignore_vks: set[int] = set()

        self._thread = threading.Thread(target=self._loop, name="RorishperHotkeyPoller", daemon=True)
        self._thread.start()

    @staticmethod
    def _compute_allowed_vks(hotkey: set[str]) -> set[int]:
        allowed: set[int] = set()
        for tok in hotkey:
            allowed.update(get_token_vks(tok))
            if tok in ("ctrl_l", "ctrl_r"):
                allowed.add(0x11)
            elif tok in ("shift_l", "shift_r"):
                allowed.add(0x10)
            elif tok in ("alt_l", "alt_r"):
                allowed.add(0x12)
        return allowed

    def set_hotkey(self, keys: set[str] | list[str]) -> None:
        with self._lock:
            self._hotkey = {normalize_key_token(k) for k in keys if str(k).strip()}
            self._allowed_vks = self._compute_allowed_vks(self._hotkey)
            self._hold_start = None
            self._aborted_until_release = False

    def get_hotkey(self) -> set[str]:
        with self._lock:
            return set(self._hotkey)

    def begin_capture(self) -> None:
        with self._lock:
            self._capture_ignore_vks = {vk for vk in CAPTURE_VK_TO_TOKEN if is_vk_down(vk)}
            self._capture_keys.clear()
            self._capture_was_down = False
            self._capture_cancelling = False
            self._hold_start = None
            self._aborted_until_release = False
            self.capturing = True

    def cancel_capture(self) -> None:
        with self._lock:
            if self.capturing:
                self.capturing = False
                self._capture_cancelling = False
                self._capture_keys.clear()
                self._capture_was_down = False
                self.capture_cancelled.emit()

    def ensure_alive(self) -> None:
        if not self._stop_requested and not self._thread.is_alive():
            self._thread = threading.Thread(target=self._loop, name="RorishperHotkeyPoller", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop_requested = True
        if self._thread.is_alive():
            self._thread.join(timeout=0.5)

    def _poll_capture_step(self) -> None:
        selected_result: set[str] | None = None
        cancelled = False
        with self._lock:
            if not self.capturing:
                return
            self._capture_ignore_vks = {vk for vk in self._capture_ignore_vks if is_vk_down(vk)}
            down_tokens = {
                tok
                for vk, tok in CAPTURE_VK_TO_TOKEN.items()
                if vk not in self._capture_ignore_vks and is_vk_down(vk)
            }
            if "escape" in down_tokens:
                self._capture_cancelling = True
                return
            if self._capture_cancelling:
                if not down_tokens:
                    self._capture_cancelling = False
                    self.capturing = False
                    self._capture_keys.clear()
                    self._capture_was_down = False
                    cancelled = True
            elif down_tokens:
                self._capture_was_down = True
                self._capture_keys.update(down_tokens)
            elif self._capture_was_down and self._capture_keys:
                selected_result = set(self._capture_keys)
                self.capturing = False
                self._capture_keys.clear()
                self._capture_was_down = False
                self._hold_start = None
                self._aborted_until_release = True

        if cancelled:
            self.capture_cancelled.emit()
        elif selected_result is not None:
            self.capture_completed.emit(selected_result)

    def _loop(self) -> None:
        while not self._stop_requested:
            try:
                time.sleep(0.015)
                if self.capturing:
                    self._poll_capture_step()
                    continue

                if self.suppress_shortcut:
                    self._hold_start = None
                    continue

                with self._lock:
                    hotkey = set(self._hotkey)
                    allowed_vks = set(self._allowed_vks)

                if not hotkey:
                    self._hold_start = None
                    continue

                all_down = all(is_key_down(k) for k in hotkey)
                recording = self._is_recording()

                if recording:
                    if not all_down:
                        self._hold_start = None
                        self._aborted_until_release = False
                        self._on_stop()
                    continue

                if not all_down:
                    self._hold_start = None
                    self._aborted_until_release = False
                    continue

                extra_down = any(
                    vk not in allowed_vks and is_vk_down(vk)
                    for vk in CAPTURE_VK_TO_TOKEN
                )
                if extra_down:
                    self._hold_start = None
                    self._aborted_until_release = True
                    continue

                if self._aborted_until_release:
                    continue

                now = time.monotonic()
                if self._hold_start is None:
                    self._hold_start = now
                elif (now - self._hold_start) >= HOTKEY_HOLD_DELAY_SECONDS:
                    self._hold_start = None
                    self._on_start()
            except Exception:
                time.sleep(0.05)
