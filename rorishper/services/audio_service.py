"""Microphone audio capture service using sounddevice."""

from __future__ import annotations

import threading
from typing import Callable

import numpy as np

from rorishper.constants import SAMPLE_RATE

_sd = None


def _get_sounddevice():
    global _sd
    if _sd is None:
        import sounddevice as sd
        _sd = sd
    return _sd


class AudioCaptureService:
    """Thread-safe mono float32 audio capture with live RMS level tracking."""

    def __init__(self, sample_rate: int = SAMPLE_RATE):
        self.sample_rate = sample_rate
        self._lock = threading.Lock()
        self._recording = False
        self._parts: list[np.ndarray] = []
        self._stream = None
        self._latest_rms: float = 0.0
        self._chunk_callback: Callable[[np.ndarray], None] | None = None

    @staticmethod
    def prewarm() -> None:
        """Import and initialize PortAudio/sounddevice off the UI thread."""
        threading.Thread(target=_get_sounddevice, name="RorishperAudioPrewarm", daemon=True).start()

    def set_chunk_callback(self, callback: Callable[[np.ndarray], None] | None) -> None:
        with self._lock:
            self._chunk_callback = callback

    @property
    def is_recording(self) -> bool:
        return self._recording

    @property
    def latest_rms(self) -> float:
        return self._latest_rms

    def start(self) -> tuple[bool, str | None]:
        """Begin capturing microphone input immediately. Returns (ok, error_message)."""
        with self._lock:
            if self._recording:
                return True, None
            self._recording = True
            self._parts = []
            self._latest_rms = 0.0

        try:
            sd = _get_sounddevice()
            stream = sd.InputStream(
                samplerate=self.sample_rate,
                channels=1,
                dtype="float32",
                callback=self._audio_callback,
            )
            stream.start()
            with self._lock:
                if not self._recording:
                    # Stop was requested while stream was opening
                    try:
                        stream.stop()
                        stream.close()
                    except Exception:
                        pass
                    return False, None
                self._stream = stream
            return True, None
        except Exception as exc:
            with self._lock:
                self._recording = False
                self._stream = None
                self._parts = []
            return False, str(exc)

    def stop(self) -> np.ndarray:
        """Stop capturing and return concatenated mono float32 audio samples."""
        with self._lock:
            self._recording = False
            stream = self._stream
            self._stream = None
            parts = list(self._parts)
            self._parts = []
            self._latest_rms = 0.0

        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

        if not parts:
            return np.array([], dtype=np.float32)
        return np.concatenate(parts).reshape(-1)

    def _audio_callback(self, indata, frames, timing, status) -> None:
        if not self._recording:
            return
        chunk = indata.copy()
        cb = None
        with self._lock:
            if self._recording:
                self._parts.append(chunk)
                cb = self._chunk_callback
        if cb is not None:
            try:
                cb(chunk.reshape(-1))
            except Exception:
                pass
        block_rms = float(np.sqrt(np.mean(np.square(indata, dtype=np.float32))))
        self._latest_rms = max(min(1.0, block_rms * 18.0), self._latest_rms * 0.78)

    @staticmethod
    def list_input_devices() -> list[dict]:
        """Inspect available input audio devices safely."""
        try:
            sd = _get_sounddevice()
            devices = sd.query_devices()
            result = []
            for idx, dev in enumerate(devices):
                if dev.get("max_input_channels", 0) > 0:
                    result.append({"index": idx, "name": dev.get("name", f"Device {idx}")})
            return result
        except Exception:
            return []
