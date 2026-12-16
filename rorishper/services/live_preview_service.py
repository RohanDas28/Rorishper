"""Real-time Live Preview service using Silero VAD, sliding windows, and word reconciliation."""

from __future__ import annotations

import threading
import time
from collections import deque

import numpy as np
from PySide6.QtCore import QObject, Signal

from rorishper.constants import SAMPLE_RATE
from rorishper.services.transcription_service import TranscriptionService

try:
    from faster_whisper.vad import get_vad_model as _get_vad_model
except Exception:
    _get_vad_model = None


def reconcile_transcript_windows(
    committed_words: list[str],
    prev_tail_words: list[str],
    new_window_text: str,
) -> tuple[list[str], str, str]:
    """Reconcile overlapping window transcription into (new_committed_words, committed_str, tail_str)."""
    new_words = [w for w in new_window_text.strip().split() if w]
    if not new_words:
        return committed_words, " ".join(committed_words), " ".join(prev_tail_words)

    # Find overlap between committed/prev_tail and start of new_words
    anchor = committed_words[-6:] + prev_tail_words
    if not anchor:
        # Hold back last 2 words as provisional until next window confirms them
        if len(new_words) > 3:
            commit_more = new_words[:-2]
            tail = new_words[-2:]
            updated = committed_words + commit_more
            return updated, " ".join(updated), " ".join(tail)
        return committed_words, " ".join(committed_words), " ".join(new_words)

    anchor_low = [w.lower().strip(".,!?;:") for w in anchor]
    new_low = [w.lower().strip(".,!?;:") for w in new_words]

    # Longest suffix of anchor matching a prefix of new_words, or direct LCP on tail
    best_overlap = 0
    max_k = min(len(anchor_low), len(new_low))
    for k in range(max_k, 0, -1):
        if anchor_low[-k:] == new_low[:k]:
            best_overlap = k
            break

    if best_overlap > 0:
        confirmed_tail = (
            prev_tail_words
            if best_overlap >= len(prev_tail_words)
            else prev_tail_words[:best_overlap]
        )
        remainder = new_words[best_overlap:]
        if len(remainder) > 2:
            updated = committed_words + confirmed_tail + remainder[:-2]
            tail = remainder[-2:]
        else:
            updated = committed_words + confirmed_tail
            tail = remainder
        return updated, " ".join(updated), " ".join(tail)

    # If no exact overlap, keep existing committed words and treat new_words as provisional tail
    if len(new_words) > 4:
        return committed_words, " ".join(committed_words), " ".join(new_words[-6:])
    return committed_words, " ".join(committed_words), " ".join(new_words)


class LivePreviewService(QObject):
    """Silero VAD-gated sliding-window live transcription preview worker."""

    preview_updated = Signal(str, str)  # committed_text, provisional_text

    def __init__(
        self,
        transcription: TranscriptionService,
        sample_rate: int = SAMPLE_RATE,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self._transcription = transcription
        self._sample_rate = sample_rate
        self._lock = threading.Lock()
        self._active = False
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._ring: deque[np.ndarray] = deque()
        self._ring_samples = 0
        self._max_ring_samples = sample_rate * 7  # 7-second sliding window
        self._vad_buf = np.array([], dtype=np.float32)
        self._speech_detected_since_pass = False
        self._vad_model = None
        self._vad_failed = False

        self._interval_sec = 1.35
        self._initial_prompt: str | None = None
        self._hotwords: str | None = None

    def _ensure_vad(self):
        if self._vad_failed or self._vad_model is not None:
            return self._vad_model
        if _get_vad_model is None:
            self._vad_failed = True
            return None
        try:
            self._vad_model = _get_vad_model()
            return self._vad_model
        except Exception:
            self._vad_failed = True
            return None

    def start(
        self,
        resource_constrained: bool = False,
        initial_prompt: str | None = None,
        hotwords: str | None = None,
    ) -> None:
        self.stop()
        with self._lock:
            self._ring.clear()
            self._ring_samples = 0
            self._vad_buf = np.array([], dtype=np.float32)
            self._speech_detected_since_pass = False
            self._interval_sec = 2.4 if resource_constrained else 1.35
            self._initial_prompt = initial_prompt
            self._hotwords = hotwords
            self._active = True
            self._stop_event.clear()

        self._thread = threading.Thread(
            target=self._loop, name="RorishperLivePreview", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        with self._lock:
            self._active = False
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=0.5)
        self._thread = None

    def push_audio_chunk(self, chunk: np.ndarray) -> None:
        """Non-blocking audio callback consumer."""
        if not self._active or len(chunk) == 0:
            return
        with self._lock:
            if not self._active:
                return
            self._ring.append(chunk)
            self._ring_samples += len(chunk)
            while self._ring_samples > self._max_ring_samples and self._ring:
                dropped = self._ring.popleft()
                self._ring_samples -= len(dropped)

            # Accumulate for 512-sample Silero VAD frames
            self._vad_buf = (
                np.concatenate((self._vad_buf, chunk)) if len(self._vad_buf) else chunk
            )
            if len(self._vad_buf) >= 512:
                vad_ready = self._vad_buf
                self._vad_buf = np.array([], dtype=np.float32)
            else:
                vad_ready = None

        if vad_ready is not None:
            if self._check_vad_speech(vad_ready):
                with self._lock:
                    self._speech_detected_since_pass = True

    def _check_vad_speech(self, samples: np.ndarray) -> bool:
        vad = self._ensure_vad()
        if vad is None:
            # Energy fallback if VAD model unavailable
            rms = float(np.sqrt(np.mean(np.square(samples, dtype=np.float32))))
            return rms > 0.012
        try:
            # SileroVADModel expects 512-sample chunks at 16kHz
            n_frames = len(samples) // 512
            if n_frames <= 0:
                return False
            trimmed = samples[: n_frames * 512].reshape(n_frames, 512)
            probs = vad(trimmed)
            return float(np.max(probs)) >= 0.45
        except Exception:
            rms = float(np.sqrt(np.mean(np.square(samples, dtype=np.float32))))
            return rms > 0.012

    def _loop(self) -> None:
        committed_words: list[str] = []
        tail_words: list[str] = []
        last_pass = time.monotonic()

        while not self._stop_event.is_set():
            time.sleep(0.12)
            if self._stop_event.is_set():
                break

            now = time.monotonic()
            with self._lock:
                due = (now - last_pass) >= self._interval_sec
                has_speech = self._speech_detected_since_pass
                enough_audio = self._ring_samples >= (self._sample_rate // 2)
                if not (due and has_speech and enough_audio):
                    continue
                if not self._transcription.is_ready():
                    continue
                window = np.concatenate(list(self._ring)).reshape(-1)
                self._speech_detected_since_pass = False
                prompt = self._initial_prompt
                hotwords = self._hotwords

            last_pass = time.monotonic()
            try:
                text = self._transcription.transcribe_window(
                    window,
                    initial_prompt=prompt,
                    hotwords=hotwords,
                )
            except Exception:
                continue

            if self._stop_event.is_set() or not text:
                continue

            committed_words, committed_str, tail_str = reconcile_transcript_windows(
                committed_words,
                tail_words,
                text,
            )
            tail_words = [w for w in tail_str.split() if w]
            self.preview_updated.emit(committed_str, tail_str)
