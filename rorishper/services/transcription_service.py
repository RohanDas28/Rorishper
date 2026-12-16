"""Serialized Faster-Whisper model manager and transcription worker service."""

from __future__ import annotations

import gc
import logging
import queue
import re
import threading
import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, Signal

from rorishper.constants import DEFAULTS, SAMPLE_RATE
from rorishper.platform.win32 import register_cuda_dll_dirs

_import_lock = threading.Lock()
_WhisperModel = None
_download_model = None
_ct2 = None
_ct2_loaded = False
_fw_utils = None
_hf_hub = None
_tqdm_base = None
_hf_loaded = False


def _ensure_whisper_imports():
    global _WhisperModel, _download_model
    if _WhisperModel is not None:
        return _WhisperModel, _download_model
    with _import_lock:
        if _WhisperModel is None:
            register_cuda_dll_dirs()
            from faster_whisper import WhisperModel, download_model

            _WhisperModel = WhisperModel
            _download_model = download_model
    return _WhisperModel, _download_model


def _ensure_ct2():
    global _ct2, _ct2_loaded
    if _ct2_loaded:
        return _ct2
    with _import_lock:
        if not _ct2_loaded:
            register_cuda_dll_dirs()
            try:
                import ctranslate2 as ct2

                _ct2 = ct2
            except Exception:
                _ct2 = None
            _ct2_loaded = True
    return _ct2


def _ensure_hf_imports():
    global _fw_utils, _hf_hub, _tqdm_base, _hf_loaded
    if _hf_loaded:
        return _fw_utils, _hf_hub, _tqdm_base
    with _import_lock:
        if not _hf_loaded:
            try:
                import faster_whisper.utils as fw_utils
                import huggingface_hub as hf_hub
                from tqdm import tqdm as tqdm_base

                _fw_utils = fw_utils
                _hf_hub = hf_hub
                _tqdm_base = tqdm_base
            except Exception:
                _fw_utils = None
                _hf_hub = None
                _tqdm_base = None
            _hf_loaded = True
    return _fw_utils, _hf_hub, _tqdm_base


class TranscriptionService(QObject):
    """Single-worker queue executing model downloads, CUDA/CPU loads, unloads, and FIFO transcriptions."""

    status_changed = Signal(str, str)  # message, tone
    state_changed = Signal(str)  # AppState value
    overlay_status = Signal(str, str)  # text, mode
    download_progress = Signal(str, int, str)  # model_name, pct, detail
    model_loaded = Signal(
        str, str, str
    )  # model_name, device ("cuda"|"cpu"), fallback_reason
    model_error = Signal(str)
    model_unloaded = Signal()
    transcription_ready = Signal(
        str, str, str, int
    )  # text, detected_lang, device, remaining
    transcription_error = Signal(str, int)  # error_msg, remaining

    def __init__(
        self,
        initial_model_paths: dict[str, str] | None = None,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self._cmd_queue: queue.Queue = queue.Queue()
        self._state_lock = threading.Lock()
        self._stop_requested = False

        self._model = None
        self._loaded_model_name: str | None = None
        self._device_used: str | None = None
        self._desired_generation = 0
        self._desired_model: str = DEFAULTS["model"]
        self._desired_language: str = DEFAULTS["language"]
        self._device_preference: str = "auto"  # "auto" | "cuda" | "cpu"
        self._cpu_threads: int = int(DEFAULTS.get("max_cpu_threads", 4))
        self._loading_model_name: str | None = None
        self._model_paths: dict[str, str] = dict(initial_model_paths or {})
        self._cublas_warmed_up = False
        self._pending_transcriptions = 0
        self._active_transcribing = False
        self._unload_pending = False
        self._auto_punctuation = True

        self._thread = threading.Thread(
            target=self._run, name="RorishperTranscriptionWorker", daemon=True
        )
        self._thread.start()

    def ensure_alive(self) -> None:
        if not self._stop_requested and not self._thread.is_alive():
            self._thread = threading.Thread(
                target=self._run, name="RorishperTranscriptionWorker", daemon=True
            )
            self._thread.start()

    def is_ready(self) -> bool:
        with self._state_lock:
            return (
                self._model is not None
                and self._loading_model_name is None
                and not self._unload_pending
            )

    def is_unloading(self) -> bool:
        with self._state_lock:
            return self._unload_pending

    def is_busy(self) -> bool:
        with self._state_lock:
            return (
                self._loading_model_name is not None
                or self._active_transcribing
                or self._pending_transcriptions > 0
            )

    def has_model(self) -> bool:
        with self._state_lock:
            return self._model is not None

    def get_loaded_model_name(self) -> str | None:
        with self._state_lock:
            return self._loaded_model_name

    def get_device_used(self) -> str | None:
        with self._state_lock:
            return self._device_used

    def get_model_paths(self) -> dict[str, str]:
        with self._state_lock:
            return dict(self._model_paths)

    @staticmethod
    def is_cuda_available() -> bool:
        ct2 = _ensure_ct2()
        if ct2 is None:
            return False
        try:
            return int(ct2.get_cuda_device_count()) > 0
        except Exception:
            return False

    @staticmethod
    def get_cache_root() -> str:
        _, hf_hub, _ = _ensure_hf_imports()
        if hf_hub is not None:
            try:
                return str(
                    getattr(
                        hf_hub.constants,
                        "HF_HUB_CACHE",
                        Path.home() / ".cache" / "huggingface" / "hub",
                    )
                )
            except (AttributeError, OSError) as exc:
                logging.getLogger(__name__).debug("HF cache lookup fallback: %s", exc)
        return str(Path.home() / ".cache" / "huggingface" / "hub")

    def set_desired_model(self, model_name: str) -> None:
        with self._state_lock:
            self._desired_model = model_name

    def set_language(self, language: str) -> None:
        with self._state_lock:
            self._desired_language = language or "auto"

    def set_auto_punctuation(self, enabled: bool) -> None:
        with self._state_lock:
            self._auto_punctuation = bool(enabled)

    @staticmethod
    def _strip_punctuation(text: str) -> str:
        # Remove sentence punctuation while preserving decimals like 3.14
        cleaned = re.sub(r"(?<!\d)[.,!?;:]+|[.,!?;:]+(?!\d)", "", text)
        return re.sub(r"\s{2,}", " ", cleaned).strip()

    def set_compute_constraints(
        self, device_preference: str = "auto", cpu_threads: int = 4
    ) -> None:
        """Apply compute constraints from ResourceManager (device='auto'|'cuda'|'cpu', cpu_threads)."""
        pref = (
            device_preference
            if device_preference in ("auto", "cuda", "cpu")
            else "auto"
        )
        threads = max(1, min(32, int(cpu_threads)))
        with self._state_lock:
            self._device_preference = pref
            self._cpu_threads = threads

    def request_load(
        self, model_name: str, force: bool = False, quiet_status: bool = False
    ) -> bool:
        with self._state_lock:
            self._desired_model = model_name
            had_pending_unload = self._unload_pending
            if not force and not had_pending_unload:
                if self._model is not None and self._loaded_model_name == model_name:
                    return False
                if self._loading_model_name == model_name:
                    return False
            self._unload_pending = False
            self._desired_generation += 1
            gen = self._desired_generation
            if force or had_pending_unload:
                self._model = None
                self._loaded_model_name = None
                self._device_used = None
            self._loading_model_name = model_name
            busy_ahead = self._active_transcribing or self._pending_transcriptions > 0

        if not quiet_status:
            msg = (
                f"Queued reload for {model_name}…"
                if busy_ahead
                else f"Preparing {model_name}…"
            )
            self.status_changed.emit(msg, "warning")
        self.state_changed.emit("loading")
        self._cmd_queue.put(("load", gen, model_name))
        return True

    def enqueue_transcription(
        self,
        audio: np.ndarray,
        model_name: str,
        initial_prompt: str | None = None,
        hotwords: str | None = None,
    ) -> int:
        with self._state_lock:
            self._desired_model = model_name
            queued_ahead = self._pending_transcriptions + (
                1 if self._active_transcribing else 0
            )
            self._pending_transcriptions += 1
            lang = self._desired_language
        self._cmd_queue.put(
            ("transcribe", audio, model_name, lang, initial_prompt, hotwords)
        )
        return queued_ahead

    def transcribe_window(
        self,
        audio: np.ndarray,
        language_mode: str | None = None,
        initial_prompt: str | None = None,
        hotwords: str | None = None,
    ) -> str:
        """Run fast provisional transcription on a sliding audio window if a model is ready."""
        with self._state_lock:
            model = self._model
            lang = language_mode or self._desired_language
        if model is None or len(audio) < SAMPLE_RATE // 4:
            return ""
        use_auto = not lang or lang == "auto"
        kwargs: dict = {
            "language": None if use_auto else lang,
            "task": "transcribe",
            "vad_filter": False,
            "beam_size": 1,
            "condition_on_previous_text": False,
        }
        if use_auto:
            kwargs["multilingual"] = True
        if initial_prompt:
            kwargs["initial_prompt"] = initial_prompt
        if hotwords:
            kwargs["hotwords"] = hotwords
        segments, _ = model.transcribe(audio, **kwargs)
        return "".join(seg.text for seg in segments).strip()

    def request_unload(self) -> None:
        with self._state_lock:
            if (
                self._model is None
                or self._unload_pending
                or self._loading_model_name is not None
                or self._active_transcribing
                or self._pending_transcriptions > 0
            ):
                return
            self._unload_pending = True
        self._cmd_queue.put(("unload",))

    def stop(self) -> None:
        self._stop_requested = True
        self._cmd_queue.put(("stop",))
        if self._thread.is_alive():
            self._thread.join(timeout=1.5)
        with self._state_lock:
            self._model = None
            self._loaded_model_name = None
            self._device_used = None
            self._unload_pending = False
        gc.collect()

    def _download_with_progress(self, model_name: str) -> str:
        with self._state_lock:
            cached = self._model_paths.get(model_name)
        if cached and Path(cached).exists():
            return cached

        # Support direct local model directories saved by users
        candidate = Path(model_name)
        if candidate.is_dir():
            with self._state_lock:
                self._model_paths[model_name] = str(candidate)
            return str(candidate)

        _, download_model = _ensure_whisper_imports()
        try:
            path = download_model(model_name, local_files_only=True)
            with self._state_lock:
                self._model_paths[model_name] = path
            return path
        except Exception as exc:
            logging.getLogger(__name__).debug(
                "Local Whisper model lookup miss (%s): %s", model_name, exc
            )

        self.status_changed.emit(
            f"Downloading {model_name} model (first time)…", "warning"
        )
        self.overlay_status.emit(f"Downloading {model_name}…", "loading")

        fw_utils, hf_hub, tqdm_base = _ensure_hf_imports()
        if hf_hub is not None and fw_utils is not None and tqdm_base is not None:
            repo_id = (
                model_name if "/" in model_name else fw_utils._MODELS.get(model_name)
            )
            if repo_id:
                service = self
                last_emit = [0.0]

                class _ProgressTqdm(tqdm_base):
                    def __init__(self, *args, **kwargs):
                        kwargs["disable"] = True
                        super().__init__(*args, **kwargs)
                        self._bytes_done = int(getattr(self, "initial", 0) or 0)

                    def update(self, n=1):
                        if n:
                            self._bytes_done += int(n)
                        total = getattr(self, "total", None) or 0
                        current = self._bytes_done
                        now = time.monotonic()
                        if total >= 1_048_576 and (
                            now - last_emit[0] >= 0.20 or current >= total
                        ):
                            last_emit[0] = now
                            pct = min(100, int(round(100.0 * current / total)))
                            mb_done = current / (1024 * 1024)
                            mb_tot = total / (1024 * 1024)
                            detail = f"{pct}% ({mb_done:.0f}/{mb_tot:.0f} MB)"
                            service.status_changed.emit(
                                f"Downloading {model_name}… {detail}",
                                "warning",
                            )
                            service.download_progress.emit(model_name, pct, detail)

                try:
                    allow_patterns = [
                        "config.json",
                        "preprocessor_config.json",
                        "model.bin",
                        "tokenizer.json",
                        "vocabulary.*",
                    ]
                    path = hf_hub.snapshot_download(
                        repo_id,
                        local_files_only=False,
                        allow_patterns=allow_patterns,
                        tqdm_class=_ProgressTqdm,
                    )
                    with self._state_lock:
                        self._model_paths[model_name] = path
                    return path
                except Exception as exc:
                    logging.getLogger(__name__).debug(
                        "HF snapshot_download progress path failed: %s", exc
                    )

        path = download_model(model_name)
        with self._state_lock:
            self._model_paths[model_name] = path
        return path

    def _load_model_with_fallback(
        self, model_name: str, generation: int
    ) -> tuple[object | None, str | None, str | None]:
        local_path = self._download_with_progress(model_name)

        with self._state_lock:
            if generation != self._desired_generation:
                return None, None, None
            pref = self._device_preference
            cpu_threads = self._cpu_threads

        WhisperModel, _ = _ensure_whisper_imports()
        gpu_err_msg = None
        if pref != "cpu":
            self.status_changed.emit(f"Loading {model_name} on GPU…", "warning")
            try:
                model = WhisperModel(
                    local_path,
                    device="cuda",
                    compute_type="float16",
                    local_files_only=True,
                )
                return model, "cuda", None
            except Exception as gpu_error:
                gpu_err_msg = str(gpu_error)
        else:
            gpu_err_msg = "Resource policy selected CPU fallback"

        with self._state_lock:
            if generation != self._desired_generation:
                return None, None, None

        self.status_changed.emit(
            f"Loading {model_name} on CPU ({cpu_threads} threads)…", "warning"
        )
        model = WhisperModel(
            local_path,
            device="cpu",
            compute_type="int8",
            cpu_threads=cpu_threads,
            local_files_only=True,
        )
        return model, "cpu", gpu_err_msg

    def _handle_load(self, generation: int, model_name: str) -> None:
        try:
            with self._state_lock:
                if generation != self._desired_generation:
                    return
                self._loading_model_name = model_name

            model, device, fallback_reason = self._load_model_with_fallback(
                model_name, generation
            )
            if model is None or device is None:
                with self._state_lock:
                    if generation == self._desired_generation:
                        self._loading_model_name = None
                return

            with self._state_lock:
                if generation != self._desired_generation:
                    del model
                    gc.collect()
                    return
                self._model = model
                self._loaded_model_name = model_name
                self._device_used = device
                self._loading_model_name = None
                needs_warmup = device == "cuda" and not self._cublas_warmed_up

            self.model_loaded.emit(model_name, device, fallback_reason or "")
            if needs_warmup:
                self._cmd_queue.put(("warmup", generation))
        except Exception as exc:
            with self._state_lock:
                if generation == self._desired_generation:
                    self._model = None
                    self._loaded_model_name = None
                    self._device_used = None
                    self._loading_model_name = None
            self.model_error.emit(str(exc))

    def _handle_warmup(self, generation: int) -> None:
        with self._state_lock:
            if (
                self._cublas_warmed_up
                or generation != self._desired_generation
                or self._model is None
                or self._device_used != "cuda"
                or self._pending_transcriptions > 0
            ):
                return
            model = self._model
        try:
            warmup, _ = model.transcribe(
                np.zeros(SAMPLE_RATE // 4, dtype=np.float32),
                language="en",
                vad_filter=False,
                beam_size=1,
            )
            list(warmup)
            with self._state_lock:
                self._cublas_warmed_up = True
        except Exception as exc:
            logging.getLogger(__name__).debug("cuBLAS warmup skipped: %s", exc)

    def _ensure_model_for_transcription(
        self, fallback_model_name: str
    ) -> tuple[object | None, str | None]:
        with self._state_lock:
            model = self._model
            device = self._device_used
            target = self._desired_model or fallback_model_name
        if model is not None:
            return model, device

        with self._state_lock:
            self._desired_generation += 1
            gen = self._desired_generation
            self._loading_model_name = target
        self.state_changed.emit("loading")
        self._handle_load(gen, target)
        with self._state_lock:
            return self._model, self._device_used

    def _handle_transcribe(
        self,
        audio: np.ndarray,
        requested_model: str,
        language_mode: str,
        initial_prompt: str | None = None,
        hotwords: str | None = None,
    ) -> None:
        with self._state_lock:
            self._active_transcribing = True
        handled_accounting = False
        try:
            model, device = self._ensure_model_for_transcription(requested_model)
            if model is None:
                with self._state_lock:
                    self._active_transcribing = False
                    self._pending_transcriptions = max(
                        0, self._pending_transcriptions - 1
                    )
                    handled_accounting = True
                return

            dev_label = "NVIDIA GPU" if device == "cuda" else "CPU"
            self.status_changed.emit(f"Transcribing on {dev_label}…", "transcribing")
            self.overlay_status.emit("Transcribing…", "transcribing")
            self.state_changed.emit("transcribing")

            use_auto = not language_mode or language_mode == "auto"
            transcribe_kwargs = {
                "language": None if use_auto else language_mode,
                "task": "transcribe",
                "vad_filter": True,
                "beam_size": 5,
            }
            if use_auto:
                transcribe_kwargs["multilingual"] = True
            if initial_prompt:
                transcribe_kwargs["initial_prompt"] = initial_prompt
            if hotwords:
                transcribe_kwargs["hotwords"] = hotwords

            try:
                segments, info = model.transcribe(audio, **transcribe_kwargs)
                result = "".join(segment.text for segment in segments).strip()
            except Exception as runtime_err:
                if device == "cuda":
                    with self._state_lock:
                        target = self._loaded_model_name or self._desired_model
                        local_path = self._model_paths.get(target)
                        cpu_threads = self._cpu_threads
                    if local_path:
                        self.status_changed.emit(
                            "GPU error · retrying on CPU…", "warning"
                        )
                        with self._state_lock:
                            self._model = None
                        del model
                        gc.collect()
                        WhisperModel, _ = _ensure_whisper_imports()
                        cpu_model = WhisperModel(
                            local_path,
                            device="cpu",
                            compute_type="int8",
                            cpu_threads=cpu_threads,
                            local_files_only=True,
                        )
                        with self._state_lock:
                            self._model = cpu_model
                            self._device_used = "cpu"
                        device = "cpu"
                        self.model_loaded.emit(target, "cpu", str(runtime_err))
                        segments, info = cpu_model.transcribe(
                            audio, **transcribe_kwargs
                        )
                        result = "".join(segment.text for segment in segments).strip()
                    else:
                        raise runtime_err
                else:
                    raise runtime_err

            with self._state_lock:
                auto_punct = self._auto_punctuation
            if result and not auto_punct:
                result = self._strip_punctuation(result)

            detected_code = getattr(info, "language", None) or (
                None if use_auto else language_mode
            )
            detected = {"en": "English", "hi": "Hindi"}.get(
                detected_code, (detected_code or "auto").upper()
            )
            with self._state_lock:
                self._active_transcribing = False
                self._pending_transcriptions = max(0, self._pending_transcriptions - 1)
                remaining = self._pending_transcriptions
                handled_accounting = True
            self.transcription_ready.emit(result, detected, device or "cpu", remaining)
        except Exception as exc:
            with self._state_lock:
                self._model = None
                self._loaded_model_name = None
                self._device_used = None
                self._active_transcribing = False
                self._pending_transcriptions = max(0, self._pending_transcriptions - 1)
                remaining = self._pending_transcriptions
                handled_accounting = True
            gc.collect()
            self.transcription_error.emit(str(exc), remaining)
        finally:
            if not handled_accounting:
                with self._state_lock:
                    self._active_transcribing = False
                    self._pending_transcriptions = max(
                        0, self._pending_transcriptions - 1
                    )

    def _handle_unload(self) -> None:
        with self._state_lock:
            self._unload_pending = False
            if (
                self._model is None
                or self._loading_model_name is not None
                or self._active_transcribing
                or self._pending_transcriptions > 0
            ):
                return
            self._model = None
            self._loaded_model_name = None
            self._device_used = None
        gc.collect()
        self.model_unloaded.emit()

    def _run(self) -> None:
        handlers = {
            "load": lambda c: self._handle_load(c[1], c[2]),
            "transcribe": lambda c: self._handle_transcribe(
                c[1],
                c[2],
                c[3] if len(c) > 3 else "auto",
                c[4] if len(c) > 4 else None,
                c[5] if len(c) > 5 else None,
            ),
            "unload": lambda _c: self._handle_unload(),
            "warmup": lambda c: self._handle_warmup(c[1]),
        }
        while not self._stop_requested:
            try:
                cmd = self._cmd_queue.get(timeout=0.5)
            except queue.Empty:
                continue

            kind = cmd[0]
            if kind == "stop":
                break
            handler = handlers.get(kind)
            if handler is not None:
                handler(cmd)
