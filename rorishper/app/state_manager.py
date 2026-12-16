"""Application runtime state and status management."""

from __future__ import annotations

from enum import Enum

from PySide6.QtCore import QObject, Signal


class AppState(str, Enum):
    """Canonical runtime states for Rorishper."""

    INITIALIZING = "initializing"
    DOWNLOADING = "downloading"
    LOADING = "loading"
    READY = "ready"
    LISTENING = "listening"
    TRANSCRIBING = "transcribing"
    REFINING = "refining"
    PASTING = "pasting"
    RESOURCE_CONSTRAINED = "resource_constrained"
    CPU_FALLBACK = "cpu_fallback"
    UNLOADING = "unloading"
    SLEEPING = "sleeping"
    ERROR = "error"


STATE_LABELS: dict[str, str] = {
    AppState.INITIALIZING.value: "Initializing Model",
    AppState.DOWNLOADING.value: "Downloading Model",
    AppState.LOADING.value: "Loading Model",
    AppState.READY.value: "Ready",
    AppState.LISTENING.value: "Listening",
    AppState.TRANSCRIBING.value: "Transcribing",
    AppState.REFINING.value: "Refining",
    AppState.PASTING.value: "Pasting",
    AppState.RESOURCE_CONSTRAINED.value: "Resource Constrained",
    AppState.CPU_FALLBACK.value: "CPU Fallback",
    AppState.UNLOADING.value: "Unloading Model",
    AppState.SLEEPING.value: "Sleeping",
    AppState.ERROR.value: "Error",
}


class RuntimeStateManager(QObject):
    """Manages runtime state transitions and status messages on the UI thread."""

    state_changed = Signal(str)
    status_changed = Signal(
        str, str
    )  # message, tone ("info", "active", "success", "warning", "error", "muted")

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._state: str = AppState.LOADING.value
        self._status_text: str = "Starting up…"
        self._status_tone: str = "warning"

    @property
    def state(self) -> str:
        return self._state

    @property
    def status_text(self) -> str:
        return self._status_text

    @property
    def status_tone(self) -> str:
        return self._status_tone

    def set_state(self, state: str) -> None:
        normalized = str(state).strip().lower()
        if normalized == "waking":
            normalized = AppState.LOADING.value
        if normalized not in STATE_LABELS:
            normalized = AppState.READY.value
        if normalized != self._state:
            self._state = normalized
            self.state_changed.emit(self._state)

    def set_status(self, message: str, tone: str = "muted") -> None:
        self._status_text = message
        self._status_tone = tone
        self.status_changed.emit(message, tone)
