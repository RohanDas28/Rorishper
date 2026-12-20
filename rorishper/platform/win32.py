"""Windows platform helpers: AppUserModelID, CUDA DLLs, SingleInstanceGuard, SendInput, UIPI, DWM."""

from __future__ import annotations

import ctypes
import logging
import os
import sysconfig
from ctypes import wintypes
from pathlib import Path

from rorishper.config.settings import VK_MAP, normalize_key_token
from rorishper.constants import APP_USER_MODEL_ID, MUTEX_NAME, WAKE_EVENT_NAME

_logger = logging.getLogger(__name__)


def _close_handle(k32: object, handle: object) -> None:
    try:
        k32.CloseHandle(handle)  # type: ignore[attr-defined]
    except (OSError, ValueError) as exc:
        _logger.debug("CloseHandle failed: %s", exc)


_CUDA_DLL_HANDLES: list[object] = []
_CUDA_REGISTERED = False


def set_windows_app_user_model_id(app_id: str = APP_USER_MODEL_ID) -> None:
    """Register Windows AppUserModelID so taskbar pins & icon grouping belong to Rorishper."""
    if os.name != "nt":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except (AttributeError, OSError) as exc:
        _logger.debug("SetCurrentProcessExplicitAppUserModelID skipped: %s", exc)


def register_cuda_dll_dirs() -> None:
    """Expose NVIDIA runtime wheel DLLs (cuBLAS, cudnn, cudart) to CTranslate2 on Windows."""
    global _CUDA_REGISTERED
    if _CUDA_REGISTERED or os.name != "nt":
        return
    _CUDA_REGISTERED = True

    try:
        nvidia_root = Path(sysconfig.get_paths()["purelib"]) / "nvidia"
    except Exception:
        return
    if not nvidia_root.is_dir() or not hasattr(os, "add_dll_directory"):
        return

    folders: list[str] = []
    for folder in nvidia_root.rglob("bin"):
        if folder.is_dir() and any(folder.glob("*.dll")):
            try:
                _CUDA_DLL_HANDLES.append(os.add_dll_directory(str(folder)))
                folders.append(str(folder))
            except OSError:
                continue

    current = os.environ.get("PATH", "").split(os.pathsep)
    current_lower = {item.casefold() for item in current if item}
    missing = [folder for folder in folders if folder.casefold() not in current_lower]
    if missing:
        os.environ["PATH"] = os.pathsep.join(missing + current)


class SingleInstanceGuard:
    """Enforce a single running Rorishper instance using a Windows named mutex and wake event."""

    def __init__(
        self, mutex_name: str = MUTEX_NAME, wake_event_name: str = WAKE_EVENT_NAME
    ):
        self.mutex_name = mutex_name
        self.wake_event_name = wake_event_name
        self._mutex_handle = None
        self._wake_event_handle = None

    def acquire(self) -> bool:
        if os.name != "nt":
            return True
        k32 = ctypes.windll.kernel32
        k32.CreateMutexW.restype = wintypes.HANDLE
        k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        k32.CreateEventW.restype = wintypes.HANDLE
        k32.CreateEventW.argtypes = [
            ctypes.c_void_p,
            wintypes.BOOL,
            wintypes.BOOL,
            wintypes.LPCWSTR,
        ]
        k32.CloseHandle.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = [wintypes.HANDLE]

        handle = k32.CreateMutexW(None, False, self.mutex_name)
        last_err = k32.GetLastError()
        ERROR_ALREADY_EXISTS = 183
        if handle and last_err == ERROR_ALREADY_EXISTS:
            k32.CloseHandle(handle)
            self._signal_existing_instance()
            return False
        self._mutex_handle = handle
        self._wake_event_handle = k32.CreateEventW(
            None, False, False, self.wake_event_name
        )
        return True

    def _signal_existing_instance(self) -> None:
        if os.name != "nt":
            return
        k32 = ctypes.windll.kernel32
        EVENT_MODIFY_STATE = 0x0002
        k32.OpenEventW.restype = wintypes.HANDLE
        k32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        k32.SetEvent.restype = wintypes.BOOL
        k32.SetEvent.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = [wintypes.HANDLE]

        evt = k32.OpenEventW(EVENT_MODIFY_STATE, False, self.wake_event_name)
        if evt:
            try:
                k32.SetEvent(evt)
            finally:
                k32.CloseHandle(evt)

    def poll_wake_requested(self) -> bool:
        if os.name != "nt" or not self._wake_event_handle:
            return False
        k32 = ctypes.windll.kernel32
        k32.WaitForSingleObject.restype = wintypes.DWORD
        k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        WAIT_OBJECT_0 = 0
        return k32.WaitForSingleObject(self._wake_event_handle, 0) == WAIT_OBJECT_0

    def release(self) -> None:
        if os.name != "nt":
            return
        k32 = ctypes.windll.kernel32
        k32.CloseHandle.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        for attr in ("_wake_event_handle", "_mutex_handle"):
            handle = getattr(self, attr, None)
            if handle:
                _close_handle(k32, handle)
                setattr(self, attr, None)


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


if os.name == "nt":
    try:
        _u32 = ctypes.windll.user32
        _u32.GetAsyncKeyState.restype = ctypes.c_short
        _u32.GetAsyncKeyState.argtypes = [ctypes.c_int]
        _u32.VkKeyScanW.restype = ctypes.c_short
        _u32.VkKeyScanW.argtypes = [wintypes.WCHAR]
        _u32.SendInput.restype = wintypes.UINT
        _u32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
        _u32.GetForegroundWindow.restype = wintypes.HWND
        _u32.GetForegroundWindow.argtypes = []
        _u32.GetWindowThreadProcessId.restype = wintypes.DWORD
        _u32.GetWindowThreadProcessId.argtypes = [
            wintypes.HWND,
            ctypes.POINTER(wintypes.DWORD),
        ]
        _u32.IsClipboardFormatAvailable.restype = wintypes.BOOL
        _u32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
        _u32.GetClipboardSequenceNumber.restype = wintypes.DWORD
        _u32.GetClipboardSequenceNumber.argtypes = []
    except (AttributeError, OSError) as exc:
        _logger.debug("GetClipboardSequenceNumber setup skipped: %s", exc)


def get_token_vks(token: str) -> list[int]:
    tok = normalize_key_token(token)
    if tok in VK_MAP:
        return list(VK_MAP[tok])
    if len(tok) == 1 and os.name == "nt":
        vk = ctypes.windll.user32.VkKeyScanW(tok) & 0xFF
        if vk and vk != 0xFF:
            return [vk]
    return []


def is_key_down(token: str) -> bool:
    """Check whether a key token is physically held down using Win32 GetAsyncKeyState."""
    if os.name != "nt":
        return False
    return any(
        bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000)
        for vk in get_token_vks(token)
    )


def is_vk_down(vk: int) -> bool:
    if os.name != "nt":
        return False
    return bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000)


def _is_process_elevated(pid: int | None = None) -> bool:
    if os.name != "nt":
        return False
    k32 = ctypes.windll.kernel32
    adv = ctypes.windll.advapi32
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    TOKEN_QUERY = 0x0008
    TokenElevation = 20

    proc_handle = None
    own_handle = False
    token_handle = wintypes.HANDLE()
    try:
        if pid is None:
            proc_handle = k32.GetCurrentProcess()
        else:
            proc_handle = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            own_handle = True
        if not proc_handle:
            return False
        if not adv.OpenProcessToken(
            proc_handle, TOKEN_QUERY, ctypes.byref(token_handle)
        ):
            return False
        elevation = wintypes.DWORD()
        ret_len = wintypes.DWORD()
        ok = adv.GetTokenInformation(
            token_handle,
            TokenElevation,
            ctypes.byref(elevation),
            ctypes.sizeof(elevation),
            ctypes.byref(ret_len),
        )
        return bool(ok and elevation.value)
    except Exception:
        return False
    finally:
        if token_handle:
            _close_handle(k32, token_handle)
        if own_handle and proc_handle:
            _close_handle(k32, proc_handle)


def is_foreground_blocked_by_uipi() -> bool:
    """Return True when current process is unelevated and the foreground app is elevated."""
    if os.name != "nt":
        return False
    try:
        if _is_process_elevated(None):
            return False
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        if not hwnd:
            return False
        pid = wintypes.DWORD()
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value or pid.value == os.getpid():
            return False
        return _is_process_elevated(pid.value)
    except Exception:
        return False


def send_ctrl_v_via_sendinput() -> bool:
    """Simulate Ctrl+V using Win32 SendInput without injecting extraneous modifier key-ups."""
    if os.name != "nt":
        return False
    INPUT_KEYBOARD = 1
    KEYEVENTF_KEYUP = 0x0002
    VK_CONTROL = 0x11
    VK_V = 0x56

    ctrl_physically_down = (
        is_vk_down(VK_CONTROL) or is_vk_down(0xA2) or is_vk_down(0xA3)
    )
    events: list[tuple[int, int]] = []
    if not ctrl_physically_down:
        events.append((VK_CONTROL, 0))
    events.append((VK_V, 0))
    events.append((VK_V, KEYEVENTF_KEYUP))
    if not ctrl_physically_down:
        events.append((VK_CONTROL, KEYEVENTF_KEYUP))

    arr = (_INPUT * len(events))()
    for idx, (vk, flags) in enumerate(events):
        arr[idx].type = INPUT_KEYBOARD
        arr[idx].union.ki = _KEYBDINPUT(
            wVk=vk, wScan=0, dwFlags=flags, time=0, dwExtraInfo=0
        )

    sent = ctypes.windll.user32.SendInput(len(events), arr, ctypes.sizeof(_INPUT))
    return sent == len(events)


def is_clipboard_unicode_available() -> bool:
    if os.name != "nt":
        return False
    try:
        return bool(ctypes.windll.user32.IsClipboardFormatAvailable(13))
    except Exception:
        return False


def get_clipboard_sequence_number() -> int:
    if os.name != "nt":
        return 0
    try:
        return int(ctypes.windll.user32.GetClipboardSequenceNumber())
    except Exception:
        return 0


def apply_dark_rounded_window(
    hwnd: int,
    border_bgr: int | None = None,
    dark: bool = True,
    backdrop_mode: str = "liquid",
) -> None:
    """Apply Windows 11 dark/light title bar, rounded corners, and optional subtle backdrop/border."""
    if os.name != "nt" or not hwnd:
        return
    try:
        dwm = ctypes.windll.dwmapi
        dark_mode = ctypes.c_int(1 if dark else 0)
        dwm.DwmSetWindowAttribute(
            wintypes.HWND(hwnd), 20, ctypes.byref(dark_mode), ctypes.sizeof(dark_mode)
        )
        corner = ctypes.c_int(2)  # DWMWCP_ROUND
        dwm.DwmSetWindowAttribute(
            wintypes.HWND(hwnd), 33, ctypes.byref(corner), ctypes.sizeof(corner)
        )
        # Windows 11 22H2+ DWMWA_SYSTEMBACKDROP_TYPE (38): 1=None, 2=Mica, 3=Acrylic, 4=Tabbed
        backdrop_map = {
            "liquid": 3,   # Transient Acrylic-like translucency depth
            "acrylic": 3,  # Acrylic
            "crystal": 2,  # Mica
            "solid": 1,    # None
        }
        bval = ctypes.c_int(backdrop_map.get(str(backdrop_mode).lower(), 1))
        dwm.DwmSetWindowAttribute(
            wintypes.HWND(hwnd), 38, ctypes.byref(bval), ctypes.sizeof(bval)
        )
        if border_bgr is not None:
            col = ctypes.c_uint(border_bgr)
            dwm.DwmSetWindowAttribute(
                wintypes.HWND(hwnd), 34, ctypes.byref(col), ctypes.sizeof(col)
            )
    except (AttributeError, OSError) as exc:
        _logger.debug("DWM window attribute skipped: %s", exc)


def is_dwm_composition_enabled() -> bool:
    """Check whether Windows DWM transparency composition is active."""
    if os.name != "nt":
        return True
    try:
        enabled = wintypes.BOOL(True)
        hr = ctypes.windll.dwmapi.DwmIsCompositionEnabled(ctypes.byref(enabled))
        if hr == 0:
            return bool(enabled.value)
    except (AttributeError, OSError) as exc:
        _logger.debug("DwmIsCompositionEnabled skipped: %s", exc)
    return True


def apply_overlay_window_styles(
    hwnd: int,
    click_through: bool = True,
    always_on_top: bool = True,
) -> bool:
    """Ensure floating widgets never activate/steal keyboard focus on Windows."""
    if os.name != "nt" or not hwnd:
        return False
    try:
        user32 = ctypes.windll.user32
        GWL_EXSTYLE = -20
        WS_EX_NOACTIVATE = 0x08000000
        WS_EX_TRANSPARENT = 0x00000020
        WS_EX_TOOLWINDOW = 0x00000080
        HWND_TOPMOST = wintypes.HWND(-1)
        HWND_NOTOPMOST = wintypes.HWND(-2)
        SWP_NOMOVE = 0x0002
        SWP_NOSIZE = 0x0001
        SWP_NOACTIVATE = 0x0010

        style = user32.GetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE)
        new_style = style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
        if click_through:
            new_style |= WS_EX_TRANSPARENT
        else:
            new_style &= ~WS_EX_TRANSPARENT
        if new_style != style:
            user32.SetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE, new_style)
        user32.SetWindowPos(
            wintypes.HWND(hwnd),
            HWND_TOPMOST if always_on_top else HWND_NOTOPMOST,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
        )
        return True
    except Exception:
        return False


def is_windows_dark_theme() -> bool:
    """Read Windows AppsUseLightTheme preference without extra dependencies."""
    if os.name != "nt":
        return True
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return int(val) == 0
    except Exception:
        return True


def show_native_message_box(title: str, message: str, error: bool = True) -> None:
    """Display a Win32 message box without requiring any GUI toolkit."""
    if os.name != "nt":
        return
    try:
        flags = 0x00000010 if error else 0x00000040  # MB_ICONERROR / MB_ICONINFORMATION
        ctypes.windll.user32.MessageBoxW(None, message, title, flags)
    except (AttributeError, OSError) as exc:
        _logger.debug("MessageBoxW failed: %s", exc)


class _SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_byte),
        ("BatteryFlag", ctypes.c_byte),
        ("BatteryLifePercent", ctypes.c_byte),
        ("SystemStatusFlag", ctypes.c_byte),
        ("BatteryLifeTime", wintypes.DWORD),
        ("BatteryFullLifeTime", wintypes.DWORD),
    ]


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


def get_system_power_status() -> dict[str, object]:
    """Query Windows AC power, battery percentage, and Battery Saver status."""
    default = {
        "ac_online": True,
        "battery_pct": 100,
        "has_battery": False,
        "battery_saver": False,
    }
    if os.name != "nt":
        return default
    try:
        status = _SYSTEM_POWER_STATUS()
        if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
            return default
        ac_raw = int(status.ACLineStatus) & 0xFF
        pct_raw = int(status.BatteryLifePercent) & 0xFF
        flag_raw = int(status.BatteryFlag) & 0xFF
        saver_raw = int(status.SystemStatusFlag) & 0xFF
        has_battery = (flag_raw & 128) == 0 and pct_raw != 255
        return {
            "ac_online": ac_raw != 0,
            "battery_pct": 100 if pct_raw == 255 else max(0, min(100, pct_raw)),
            "has_battery": has_battery,
            "battery_saver": saver_raw == 1,
        }
    except Exception:
        return default


def set_process_priority(below_normal: bool = True) -> bool:
    """Set current process priority class (BELOW_NORMAL_PRIORITY_CLASS or NORMAL_PRIORITY_CLASS)."""
    if os.name != "nt":
        return False
    try:
        BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
        NORMAL_PRIORITY_CLASS = 0x00000020
        k32 = ctypes.windll.kernel32
        handle = k32.GetCurrentProcess()
        prio = BELOW_NORMAL_PRIORITY_CLASS if below_normal else NORMAL_PRIORITY_CLASS
        return bool(k32.SetPriorityClass(handle, prio))
    except Exception:
        return False


def get_foreground_app_info() -> dict[str, str]:
    """Return executable name (lowercase) and window title of the active foreground window."""
    if os.name != "nt":
        return {"process_name": "", "window_title": "", "exe_path": ""}
    k32 = ctypes.windll.kernel32
    u32 = ctypes.windll.user32
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    proc_handle = None
    try:
        hwnd = u32.GetForegroundWindow()
        if not hwnd:
            return {"process_name": "", "window_title": "", "exe_path": ""}

        title_len = u32.GetWindowTextLengthW(hwnd)
        title = ""
        if title_len > 0:
            buf = ctypes.create_unicode_buffer(title_len + 1)
            u32.GetWindowTextW(hwnd, buf, title_len + 1)
            title = buf.value

        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        exe_path = ""
        proc_name = ""
        if pid.value:
            proc_handle = k32.OpenProcess(
                PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value
            )
            if proc_handle:
                size = wintypes.DWORD(1024)
                pbuf = ctypes.create_unicode_buffer(1024)
                if k32.QueryFullProcessImageNameW(
                    proc_handle, 0, pbuf, ctypes.byref(size)
                ):
                    exe_path = pbuf.value
                    proc_name = Path(exe_path).name.lower()
        return {
            "process_name": proc_name,
            "window_title": title,
            "exe_path": exe_path,
        }
    except Exception:
        return {"process_name": "", "window_title": "", "exe_path": ""}
    finally:
        if proc_handle:
            _close_handle(k32, proc_handle)


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


def get_system_memory_status() -> dict[str, int]:
    """Return total, used, free RAM (MB) and load percentage via Win32 GlobalMemoryStatusEx."""
    default = {"total_mb": 0, "used_mb": 0, "free_mb": 0, "pct": 0}
    if os.name != "nt":
        return default
    try:
        stat = _MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            return default
        total_mb = int(stat.ullTotalPhys // (1024 * 1024))
        free_mb = int(stat.ullAvailPhys // (1024 * 1024))
        used_mb = max(0, total_mb - free_mb)
        return {
            "total_mb": total_mb,
            "used_mb": used_mb,
            "free_mb": free_mb,
            "pct": max(0, min(100, int(stat.dwMemoryLoad))),
        }
    except Exception:
        return default


class CpuUsageSampler:
    """Lightweight, non-blocking Windows system CPU percentage sampler via GetSystemTimes."""

    def __init__(self) -> None:
        self._prev_idle: int | None = None
        self._prev_total: int | None = None

    @staticmethod
    def _ft_to_int(ft: wintypes.FILETIME) -> int:
        return (int(ft.dwHighDateTime) << 32) | int(ft.dwLowDateTime)

    def sample_pct(self) -> float:
        if os.name != "nt":
            return 0.0
        try:
            idle = wintypes.FILETIME()
            kernel = wintypes.FILETIME()
            user = wintypes.FILETIME()
            if not ctypes.windll.kernel32.GetSystemTimes(
                ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
            ):
                return 0.0
            idle_val = self._ft_to_int(idle)
            total_val = self._ft_to_int(kernel) + self._ft_to_int(user)
            if self._prev_idle is None or self._prev_total is None:
                self._prev_idle = idle_val
                self._prev_total = total_val
                return 0.0
            d_idle = idle_val - self._prev_idle
            d_total = total_val - self._prev_total
            self._prev_idle = idle_val
            self._prev_total = total_val
            if d_total <= 0:
                return 0.0
            busy = max(0.0, float(d_total - d_idle))
            return round(min(100.0, (busy / float(d_total)) * 100.0), 1)
        except Exception:
            return 0.0


def get_running_process_names() -> set[str]:
    """Return lowercase executable names of currently running processes on Windows."""
    if os.name != "nt":
        return set()
    k32 = ctypes.windll.kernel32
    TH32CS_SNAPPROCESS = 0x00000002
    INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value
    snap = None
    names: set[str] = set()
    try:
        snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if not snap or snap == INVALID_HANDLE_VALUE:
            return names
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        if k32.Process32FirstW(snap, ctypes.byref(entry)):
            while True:
                if entry.szExeFile:
                    names.add(str(entry.szExeFile).lower())
                if not k32.Process32NextW(snap, ctypes.byref(entry)):
                    break
        return names
    except Exception:
        return names
    finally:
        if snap and snap != INVALID_HANDLE_VALUE:
            _close_handle(k32, snap)
