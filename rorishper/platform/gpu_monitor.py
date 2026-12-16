"""On-demand NVIDIA GPU telemetry via NVML and creative/encoder contention detection."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field

from rorishper.constants import CREATIVE_GPU_APPS
from rorishper.platform.win32 import get_running_process_names

try:
    import pynvml as _pynvml
except Exception:
    _pynvml = None


@dataclass(frozen=True)
class GpuStatus:
    """Snapshot of GPU memory, utilization, and creative-app contention."""

    available: bool = False
    name: str = ""
    total_vram_mb: int = 0
    free_vram_mb: int = 0
    used_vram_mb: int = 0
    gpu_util_pct: int = 0
    mem_util_pct: int = 0
    creative_apps: tuple[str, ...] = field(default_factory=tuple)
    creative_app_busy: bool = False
    error: str = ""


class GpuMonitor:
    """Zero-polling, on-demand NVML monitor safe for GPU-intensive creative workflows."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._initialized = False
        self._init_failed = False
        self._cached_status: GpuStatus | None = None
        self._cached_at: float = 0.0

    def _ensure_init(self) -> bool:
        if _pynvml is None or self._init_failed:
            return False
        if self._initialized:
            return True
        try:
            _pynvml.nvmlInit()
            self._initialized = True
            return True
        except Exception:
            self._init_failed = True
            return False

    def shutdown(self) -> None:
        with self._lock:
            if self._initialized and _pynvml is not None:
                try:
                    _pynvml.nvmlShutdown()
                except Exception as exc:
                    logging.getLogger(__name__).debug("nvmlShutdown failed: %s", exc)
                self._initialized = False

    def query_status(
        self, device_index: int = 0, force: bool = False, cache_ttl: float = 1.5
    ) -> GpuStatus:
        """Query current VRAM, utilization, and running GPU-heavy creative applications."""
        now = time.monotonic()
        if (
            not force
            and self._cached_status is not None
            and (now - self._cached_at) < cache_ttl
        ):
            return self._cached_status

        running = get_running_process_names()
        creative = tuple(sorted(p for p in running if p in CREATIVE_GPU_APPS))

        with self._lock:
            if not self._ensure_init():
                status = GpuStatus(
                    available=False,
                    creative_apps=creative,
                    creative_app_busy=bool(creative),
                    error="NVML unavailable",
                )
                self._cached_status = status
                self._cached_at = time.monotonic()
                return status
            try:
                count = int(_pynvml.nvmlDeviceGetCount())
                if count <= 0 or device_index >= count:
                    status = GpuStatus(
                        available=False,
                        creative_apps=creative,
                        creative_app_busy=bool(creative),
                        error="No NVIDIA GPU detected",
                    )
                    self._cached_status = status
                    self._cached_at = time.monotonic()
                    return status
                handle = _pynvml.nvmlDeviceGetHandleByIndex(device_index)
                raw_name = _pynvml.nvmlDeviceGetName(handle)
                name = (
                    raw_name.decode("utf-8", errors="replace")
                    if isinstance(raw_name, bytes)
                    else str(raw_name)
                )
                mem = _pynvml.nvmlDeviceGetMemoryInfo(handle)
                total_mb = int(mem.total // (1024 * 1024))
                free_mb = int(mem.free // (1024 * 1024))
                used_mb = int(mem.used // (1024 * 1024))
                try:
                    util = _pynvml.nvmlDeviceGetUtilizationRates(handle)
                    gpu_util = int(util.gpu)
                    mem_util = int(util.memory)
                except Exception:
                    gpu_util = 0
                    mem_util = 0

                # Creative app is considered actively contending when GPU util >= 35% or < 4096 MB free
                creative_busy = bool(creative) and (gpu_util >= 35 or free_mb < 4096)
                status = GpuStatus(
                    available=True,
                    name=name,
                    total_vram_mb=total_mb,
                    free_vram_mb=free_mb,
                    used_vram_mb=used_mb,
                    gpu_util_pct=gpu_util,
                    mem_util_pct=mem_util,
                    creative_apps=creative,
                    creative_app_busy=creative_busy,
                )
                self._cached_status = status
                self._cached_at = time.monotonic()
                return status
            except Exception as exc:
                status = GpuStatus(
                    available=False,
                    creative_apps=creative,
                    creative_app_busy=bool(creative),
                    error=str(exc),
                )
                self._cached_status = status
                self._cached_at = time.monotonic()
                return status
