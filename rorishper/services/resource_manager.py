"""Centralized ResourceManager coordinating Whisper, LLM lifecycle, GPU VRAM, CPU, and battery policy."""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass

from PySide6.QtCore import QObject, QTimer, Signal

from rorishper.config.settings import SettingsManager
from rorishper.constants import LLM_MODELS
from rorishper.platform.gpu_monitor import GpuMonitor, GpuStatus
from rorishper.platform.win32 import get_system_power_status, set_process_priority
from rorishper.services.transcription_service import TranscriptionService

_WHISPER_EST_VRAM_MB: dict[str, int] = {
    "tiny": 450,
    "base": 600,
    "small": 950,
    "medium": 1650,
    "large-v3-turbo": 1900,
    "large-v3": 3200,
}


@dataclass(frozen=True)
class ComputePolicy:
    """Computed resource allocation decision for a dictation cycle."""

    whisper_device: str  # "cuda" | "cpu"
    llm_allowed: bool
    llm_device: str  # "cuda" | "cpu" | "none"
    cpu_threads: int
    resource_constrained: bool
    battery_constrained: bool
    reason: str
    gpu_status: GpuStatus


class ResourceManager(QObject):
    """Controls Faster-Whisper + LLM compute placement, VRAM mutual exclusion, and clean shutdown."""

    policy_changed = Signal(object)  # ComputePolicy
    state_hint = Signal(str)
    _sig_start_idle_timer = Signal(int)
    _sig_stop_idle_timer = Signal()

    def __init__(
        self,
        settings: SettingsManager,
        transcription: TranscriptionService,
        gpu_monitor: GpuMonitor | None = None,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self._settings = settings
        self._transcription = transcription
        self._gpu_monitor = gpu_monitor or GpuMonitor()
        self._llm_backend = None
        self._lock = threading.Lock()
        self._cancelled = threading.Event()
        self._last_policy: ComputePolicy | None = None

        self._llm_idle_timer = QTimer(self)
        self._llm_idle_timer.setSingleShot(True)
        self._llm_idle_timer.timeout.connect(self.unload_llm)
        self._sig_start_idle_timer.connect(self._llm_idle_timer.start)
        self._sig_stop_idle_timer.connect(self._llm_idle_timer.stop)

        # Keep Rorishper as a low-priority background citizen on Windows
        set_process_priority(below_normal=True)

    def attach_llm_backend(self, backend) -> None:
        with self._lock:
            self._llm_backend = backend

    def get_gpu_status(self) -> GpuStatus:
        return self._gpu_monitor.query_status()

    def get_last_policy(self) -> ComputePolicy | None:
        return self._last_policy

    def cancel_active(self) -> None:
        self._cancelled.set()

    def clear_cancel(self) -> None:
        self._cancelled.clear()

    def is_cancelled(self) -> bool:
        return self._cancelled.is_set()

    def evaluate_policy(self, wants_llm: bool) -> ComputePolicy:
        """Evaluate GPU VRAM/utilization, Premiere/Encoder contention, and Windows battery status."""
        gpu = self._gpu_monitor.query_status()
        power = get_system_power_status()

        max_threads = self._settings.max_cpu_threads
        cpu_count = os.cpu_count() or 4
        capped_threads = max(
            1,
            min(
                max_threads,
                max(2, cpu_count // 2) if gpu.creative_app_busy else max_threads,
            ),
        )

        # 1. Battery & Power checks
        battery_constrained = False
        llm_allowed = wants_llm and self._settings.llm_backend != "disabled"
        reason_parts: list[str] = []

        if not power["ac_online"] and power["has_battery"]:
            if self._settings.disable_llm_on_battery_saver and power["battery_saver"]:
                llm_allowed = False
                battery_constrained = True
                reason_parts.append("Battery Saver active")
            elif not self._settings.allow_ai_on_battery:
                llm_allowed = False
                battery_constrained = True
                reason_parts.append("On battery (AI disabled)")
            elif int(power["battery_pct"]) <= self._settings.battery_threshold_pct:
                llm_allowed = False
                battery_constrained = True
                reason_parts.append(
                    f"Battery <= {self._settings.battery_threshold_pct}%"
                )

        # 2. GPU / Premiere Pro / Media Encoder contention checks
        resource_constrained = False
        whisper_est = _WHISPER_EST_VRAM_MB.get(self._settings.model, 1900)
        headroom_mb = 768
        budget_mb = self._settings.gpu_vram_budget_mb
        util_limit = self._settings.gpu_util_threshold_pct

        force_cpu_battery = (
            (not power["ac_online"])
            and power["has_battery"]
            and self._settings.cpu_only_on_battery
        )

        if not gpu.available or force_cpu_battery:
            whisper_device = "cpu"
            if force_cpu_battery:
                reason_parts.append("CPU-only on battery")
        elif gpu.creative_app_busy:
            whisper_device = "cpu"
            resource_constrained = True
            apps = ", ".join(gpu.creative_apps)
            reason_parts.append(f"Creative GPU app busy ({apps})")
        elif gpu.gpu_util_pct >= util_limit:
            whisper_device = "cpu"
            resource_constrained = True
            reason_parts.append(f"GPU utilization {gpu.gpu_util_pct}% >= {util_limit}%")
        elif gpu.free_vram_mb < (whisper_est + headroom_mb) or whisper_est > budget_mb:
            # If Whisper is already loaded on CUDA, don't count its own VRAM against itself
            already_on_cuda = (
                self._transcription.has_model()
                and self._transcription.get_device_used() == "cuda"
            )
            if already_on_cuda:
                whisper_device = "cuda"
            else:
                whisper_device = "cpu"
                resource_constrained = True
                reason_parts.append(f"Low free VRAM ({gpu.free_vram_mb} MB)")
        else:
            whisper_device = "cuda"

        # 3. LLM device selection
        llm_device = "none"
        if llm_allowed:
            backend_name = self._settings.llm_backend
            if backend_name == "cloud":
                llm_device = "cloud"
            elif (
                not gpu.available
                or force_cpu_battery
                or gpu.creative_app_busy
                or gpu.gpu_util_pct >= util_limit
            ):
                llm_device = "cpu"
                if gpu.creative_app_busy:
                    resource_constrained = True
            else:
                model_meta = LLM_MODELS.get(self._settings.llm_model, {})
                llm_est = int(model_meta.get("est_vram_mb", 3200))
                if llm_est <= budget_mb and gpu.free_vram_mb >= (llm_est + headroom_mb):
                    llm_device = "cuda"
                else:
                    # We can still run LLM on CUDA if unloading Whisper frees enough VRAM
                    whisper_loaded_vram = (
                        whisper_est
                        if (
                            self._transcription.has_model()
                            and self._transcription.get_device_used() == "cuda"
                        )
                        else 0
                    )
                    if (gpu.free_vram_mb + whisper_loaded_vram) >= (
                        llm_est + headroom_mb
                    ) and llm_est <= budget_mb:
                        llm_device = "cuda"
                    else:
                        llm_device = "cpu"

        policy = ComputePolicy(
            whisper_device=whisper_device,
            llm_allowed=llm_allowed,
            llm_device=llm_device,
            cpu_threads=capped_threads,
            resource_constrained=resource_constrained,
            battery_constrained=battery_constrained,
            reason="; ".join(reason_parts) if reason_parts else "Normal",
            gpu_status=gpu,
        )
        self._last_policy = policy
        self.policy_changed.emit(policy)
        return policy

    def prepare_for_whisper(self, wants_llm: bool = False) -> ComputePolicy:
        """Apply compute constraints to TranscriptionService before loading/transcribing."""
        policy = self.evaluate_policy(wants_llm=wants_llm)
        # Only unload LLM before Whisper if policy is immediate or GPU is constrained
        if (
            self._settings.llm_unload_policy == "immediate"
            or policy.resource_constrained
            or not wants_llm
        ):
            self.unload_llm()
        else:
            self._sig_stop_idle_timer.emit()

        self._transcription.set_compute_constraints(
            device_preference=policy.whisper_device,
            cpu_threads=policy.cpu_threads,
        )
        # If Whisper is currently on CUDA but policy switched to CPU due to GPU contention, unload CUDA
        if (
            policy.whisper_device == "cpu"
            and self._transcription.has_model()
            and self._transcription.get_device_used() == "cuda"
            and not self._transcription.is_busy()
        ):
            self._transcription.request_unload()
        return policy

    def prewarm_llm_if_safe(self, policy: ComputePolicy, backends: dict) -> None:
        """Pre-warm local LLM in parallel while the user is speaking when VRAM allows co-existence."""
        if not policy.llm_allowed or policy.resource_constrained:
            return
        if self._settings.llm_backend != "llama_cpp":
            return
        backend = backends.get("llama_cpp")
        if backend is None or not hasattr(backend, "prewarm_async"):
            return
        if policy.llm_device == "cuda":
            model_meta = LLM_MODELS.get(self._settings.llm_model, {})
            llm_est = int(model_meta.get("est_vram_mb", 3200))
            if policy.gpu_status.free_vram_mb < (llm_est + 768):
                return
        self.attach_llm_backend(backend)
        backend.prewarm_async(device=policy.llm_device, cpu_threads=policy.cpu_threads)

    def prepare_for_llm(self, policy: ComputePolicy) -> str:
        """Prepare GPU/CPU for LLM refinement; unloads Whisper CUDA first when VRAM is constrained."""
        if not policy.llm_allowed:
            return "none"
        self._sig_stop_idle_timer.emit()

        if policy.llm_device == "cuda":
            model_meta = LLM_MODELS.get(self._settings.llm_model, {})
            llm_est = int(model_meta.get("est_vram_mb", 3200))
            gpu = self._gpu_monitor.query_status()
            if (
                gpu.free_vram_mb < (llm_est + 768)
                and self._transcription.has_model()
                and self._transcription.get_device_used() == "cuda"
            ):
                if not self._transcription.is_busy():
                    self._transcription.request_unload()
                    # Wait briefly (up to 1.5s) for worker to release CUDA memory
                    deadline = time.monotonic() + 1.5
                    while (
                        self._transcription.has_model()
                        and not self._cancelled.is_set()
                        and time.monotonic() < deadline
                    ):
                        time.sleep(0.05)
        return policy.llm_device

    def on_refinement_finished(self, policy: ComputePolicy) -> None:
        """Apply configured LLM unload policy and proactive Whisper unload under GPU pressure."""
        unload_policy = self._settings.llm_unload_policy
        if unload_policy == "immediate" or policy.resource_constrained:
            self.unload_llm()
        elif unload_policy == "idle_60s":
            self._sig_start_idle_timer.emit(60_000)

        # Under creative-app contention, don't keep Whisper resident either
        if (
            policy.resource_constrained
            and self._transcription.has_model()
            and not self._transcription.is_busy()
        ):
            self._transcription.request_unload()

    def unload_llm(self) -> None:
        self._sig_stop_idle_timer.emit()
        with self._lock:
            backend = self._llm_backend
        if backend is not None:
            try:
                backend.stop()
            except Exception as exc:
                logging.getLogger(__name__).debug("LLM backend stop error: %s", exc)

    def shutdown(self) -> None:
        self._cancelled.set()
        self._llm_idle_timer.stop()
        self.unload_llm()
        self._gpu_monitor.shutdown()
