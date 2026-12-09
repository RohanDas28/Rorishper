"""Rorishper: local push-to-talk voice typing for Windows."""

from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import functools
import gc
import io
import json
import math
import os
from pathlib import Path
import queue
import sys
import sysconfig
import threading
import time
import tkinter as tk
import webbrowser

import customtkinter as ctk
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageTk
import pyperclip
import pystray
import sounddevice as sd
import updater

APP_DIR = Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "settings.json"
SAMPLE_RATE = 16_000
APP_NAME = "Rorishper"
IDLE_UNLOAD_SECONDS = 5 * 60
HOTKEY_HOLD_DELAY_SECONDS = 0.15
MUTEX_NAME = "Local\\RorishperSingleInstanceMutex"
WAKE_EVENT_NAME = "Local\\RorishperWakeEvent"

# Set Windows application identity before any UI is initialized.
# This prevents Windows taskbar grouping under generic python.exe and ensures custom app icon displays.
if os.name == "nt":
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("rohandas.rorishper.app.1.0")
    except Exception:
        pass

# ============================================================================
# Midnight Black Theme Palette
# ============================================================================
COLOR_MAIN_BG = "#0A0C12"        # Main background · Midnight Black
COLOR_COMP_BG = "#151727"        # Component background · Deep Navy
COLOR_WAVE_SHADOW = "#332B5D"    # Waveform shadows · Dark Purple
COLOR_BORDER_GLOW = "#5842D2"    # Border and glow · Electric Purple
COLOR_WAVE_HIGHLIGHT = "#666BDF" # Waveform highlights · Neon Blue
COLOR_WAVE_ACCENT = "#AB7EE1"    # Waveform accents · Soft Lavender
COLOR_TEXT_MAIN = "#EAEAF0"      # Text and icons · Cool White
COLOR_TEXT_MUTED = "#8E92AA"     # Secondary labels / captions
COLOR_HERO_BOX = "#10121F"       # Inner visualizer well
COLOR_BUTTON_BG = "#202338"      # Interactive control background
COLOR_BUTTON_HOVER = "#2C304A"   # Interactive control hover

RGB_MAIN_BG = (10, 12, 18)
RGB_COMP_BG = (21, 23, 39)
RGB_WAVE_SHADOW = (51, 43, 93)
RGB_BORDER_GLOW = (88, 66, 210)
RGB_WAVE_HIGHLIGHT = (102, 107, 223)
RGB_WAVE_ACCENT = (171, 126, 225)
RGB_TEXT_MAIN = (234, 234, 240)
RGB_HERO_BOX = (16, 18, 31)

ANIMATION_STYLES = [
    "Waveform (Audio-style)",
    "Glowing Bars (Capsule)",
    "Fluid Ribbon (Neon Wave)",
]

DEFAULTS = {
    "hotkey": ["alt", "shift"],
    "model": "large-v3-turbo",
    "paste": True,
    "idle_unload": True,
    "show_overlay": True,
    "animation_style": "Waveform (Audio-style)",
    "auto_update": True,
}

CUDA_DLL_HANDLES = []


def register_cuda_dll_dirs():
    """Expose NVIDIA runtime wheel DLLs to CTranslate2 on Windows."""
    nvidia_root = Path(sysconfig.get_paths()["purelib"]) / "nvidia"
    if not nvidia_root.is_dir() or not hasattr(os, "add_dll_directory"):
        return
    folders = []
    for folder in nvidia_root.rglob("bin"):
        if folder.is_dir() and any(folder.glob("*.dll")):
            try:
                CUDA_DLL_HANDLES.append(os.add_dll_directory(str(folder)))
                folders.append(str(folder))
            except OSError:
                continue
    # CTranslate2 Windows loader also needs these on PATH
    current = os.environ.get("PATH", "").split(os.pathsep)
    current_lower = {item.casefold() for item in current if item}
    missing = [folder for folder in folders if folder.casefold() not in current_lower]
    if missing:
        os.environ["PATH"] = os.pathsep.join(missing + current)


register_cuda_dll_dirs()
from faster_whisper import WhisperModel, download_model

try:
    import faster_whisper.utils as _fw_utils
    import huggingface_hub as _hf_hub
    from tqdm import tqdm as _tqdm_base
except Exception:
    _fw_utils = None
    _hf_hub = None
    _tqdm_base = None


_FONT_CACHE: dict[tuple[int, bool], ImageFont.ImageFont] = {}


def get_system_font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    """Load Segoe UI or Arial from Windows fonts directory with caching and safe fallback."""
    key = (size, bold)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    names = ["segoeuib.ttf", "segoeui.ttf", "arialbd.ttf", "arial.ttf"] if bold else ["segoeui.ttf", "arial.ttf"]
    win_fonts = Path(os.environ.get("WINDIR", "C:\\Windows")) / "Fonts"
    for name in names:
        p = win_fonts / name
        if p.exists():
            try:
                font = ImageFont.truetype(str(p), size)
                _FONT_CACHE[key] = font
                return font
            except Exception:
                continue
    font = ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font


# ============================================================================
# Single-Instance Mutex & Wake Event (Windows)
# ============================================================================
class SingleInstanceGuard:
    """Enforce a single running Rorishper instance using a Windows named mutex and wake event."""

    def __init__(self, mutex_name: str = MUTEX_NAME, wake_event_name: str = WAKE_EVENT_NAME):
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
        k32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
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
        self._wake_event_handle = k32.CreateEventW(None, False, False, self.wake_event_name)
        return True

    def _signal_existing_instance(self):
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

    def release(self):
        if os.name != "nt":
            return
        k32 = ctypes.windll.kernel32
        k32.CloseHandle.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        for attr in ("_wake_event_handle", "_mutex_handle"):
            handle = getattr(self, attr, None)
            if handle:
                try:
                    k32.CloseHandle(handle)
                except Exception:
                    pass
                setattr(self, attr, None)


# ============================================================================
# Virtual Key Mapping, Normalization & Settings
# ============================================================================
VK_MAP: dict[str, list[int]] = {
    "ctrl": [0x11, 0xA2, 0xA3],
    "ctrl_l": [0xA2], "ctrl_r": [0xA3],
    "shift": [0x10, 0xA0, 0xA1],
    "shift_l": [0xA0], "shift_r": [0xA1],
    "alt": [0x12, 0xA4, 0xA5],
    "alt_l": [0xA4], "alt_r": [0xA5],
    "win": [0x5B, 0x5C],
    "cmd": [0x5B, 0x5C],
    "space": [0x20],
    "caps_lock": [0x14],
    "tab": [0x09],
    "enter": [0x0D],
    "escape": [0x1B], "esc": [0x1B],
    "backspace": [0x08],
    "insert": [0x2D], "delete": [0x2E],
    "home": [0x24], "end": [0x23],
    "page_up": [0x21], "page_down": [0x22],
    "up": [0x26], "down": [0x28], "left": [0x25], "right": [0x27],
    "print_screen": [0x2C],
    "scroll_lock": [0x91],
    "pause": [0x13],
    "menu": [0x5D],
    "num_lock": [0x90],
    "numpad_mul": [0x6A],
    "numpad_add": [0x6B],
    "numpad_sub": [0x6D],
    "numpad_dec": [0x6E],
    "numpad_div": [0x6F],
    "browser_back": [0xA6],
    "browser_forward": [0xA7],
    "browser_refresh": [0xA8],
    "browser_stop": [0xA9],
    "browser_search": [0xAA],
    "browser_favorites": [0xAB],
    "browser_home": [0xAC],
    "volume_mute": [0xAD],
    "volume_down": [0xAE],
    "volume_up": [0xAF],
    "media_next": [0xB0],
    "media_prev": [0xB1],
    "media_stop": [0xB2],
    "media_play_pause": [0xB3],
    ";": [0xBA],
    "=": [0xBB],
    ",": [0xBC],
    "-": [0xBD],
    ".": [0xBE],
    "/": [0xBF],
    "`": [0xC0],
    "[": [0xDB],
    "\\": [0xDC],
    "]": [0xDD],
    "'": [0xDE],
    "oem_102": [0xE2],
}
for _i in range(1, 25):
    VK_MAP[f"f{_i}"] = [0x6F + _i]
for _c in range(ord("a"), ord("z") + 1):
    VK_MAP[chr(_c)] = [0x41 + (_c - ord("a"))]
for _d in range(10):
    VK_MAP[str(_d)] = [0x30 + _d]
    VK_MAP[f"numpad_{_d}"] = [0x60 + _d]

# Specific non-aggregate keyboard VKs polled both for capture and for extra-key detection.
# Generic 0x10 (VK_SHIFT), 0x11 (VK_CONTROL), 0x12 (VK_MENU) are intentionally omitted
# so left/right modifiers do not double-count as extra keys.
CAPTURE_VK_TO_TOKEN: dict[int, str] = {
    0xA2: "ctrl", 0xA3: "ctrl",
    0xA0: "shift", 0xA1: "shift",
    0xA4: "alt", 0xA5: "alt",
    0x5B: "win", 0x5C: "win",
    0x5D: "menu",
    0x08: "backspace", 0x09: "tab", 0x0D: "enter",
    0x13: "pause", 0x14: "caps_lock", 0x1B: "escape",
    0x20: "space", 0x21: "page_up", 0x22: "page_down",
    0x23: "end", 0x24: "home",
    0x25: "left", 0x26: "up", 0x27: "right", 0x28: "down",
    0x2C: "print_screen", 0x2D: "insert", 0x2E: "delete",
    0x6A: "numpad_mul", 0x6B: "numpad_add", 0x6D: "numpad_sub",
    0x6E: "numpad_dec", 0x6F: "numpad_div",
    0x90: "num_lock", 0x91: "scroll_lock",
    0xA6: "browser_back", 0xA7: "browser_forward", 0xA8: "browser_refresh",
    0xA9: "browser_stop", 0xAA: "browser_search", 0xAB: "browser_favorites",
    0xAC: "browser_home",
    0xAD: "volume_mute", 0xAE: "volume_down", 0xAF: "volume_up",
    0xB0: "media_next", 0xB1: "media_prev", 0xB2: "media_stop",
    0xB3: "media_play_pause",
    0xBA: ";", 0xBB: "=", 0xBC: ",", 0xBD: "-", 0xBE: ".",
    0xBF: "/", 0xC0: "`", 0xDB: "[", 0xDC: "\\", 0xDD: "]",
    0xDE: "'", 0xE2: "oem_102",
}
for _i in range(1, 25):
    CAPTURE_VK_TO_TOKEN[0x6F + _i] = f"f{_i}"
for _c in range(ord("a"), ord("z") + 1):
    CAPTURE_VK_TO_TOKEN[0x41 + (_c - ord("a"))] = chr(_c)
for _d in range(10):
    CAPTURE_VK_TO_TOKEN[0x30 + _d] = str(_d)
    CAPTURE_VK_TO_TOKEN[0x60 + _d] = f"numpad_{_d}"


if os.name == "nt":
    try:
        ctypes.windll.user32.GetAsyncKeyState.restype = ctypes.c_short
        ctypes.windll.user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    except Exception:
        pass


def normalize_key_token(token: str) -> str:
    """Normalize persisted or legacy key tokens into canonical VK_MAP keys."""
    tok = str(token).strip()
    if len(tok) >= 3 and ((tok.startswith("'") and tok.endswith("'")) or (tok.startswith('"') and tok.endswith('"'))):
        tok = tok[1:-1]
    tok_low = tok.lower().strip()
    if tok_low.startswith("key."):
        tok_low = tok_low[4:]
    # Repair legacy Ctrl+letter control codes produced by older pynput captures
    if len(tok_low) == 1 and 1 <= ord(tok_low) <= 26:
        return chr(ord("a") + ord(tok_low) - 1)
    if tok_low.startswith("\\x") and len(tok_low) == 4:
        try:
            code = int(tok_low[2:], 16)
            if 1 <= code <= 26:
                return chr(ord("a") + code - 1)
        except ValueError:
            pass
    aliases = {
        "cmd": "win",
        "cmd_l": "win",
        "cmd_r": "win",
        "win_l": "win",
        "win_r": "win",
        "esc": "escape",
        "return": "enter",
    }
    return aliases.get(tok_low, tok_low)


def nice_key(token: str) -> str:
    """Format a key token into a clean user-facing shortcut label."""
    tok = normalize_key_token(token)
    labels = {
        "ctrl": "Ctrl",
        "ctrl_l": "Ctrl Left",
        "ctrl_r": "Ctrl Right",
        "shift": "Shift",
        "shift_l": "Shift Left",
        "shift_r": "Shift Right",
        "alt": "Alt",
        "alt_l": "Alt Left",
        "alt_r": "Alt Right",
        "win": "Win",
        "space": "Space",
        "escape": "Esc",
        "caps_lock": "Caps Lock",
        "num_lock": "Num Lock",
        "scroll_lock": "Scroll Lock",
        "print_screen": "PrtSc",
        "page_up": "Page Up",
        "page_down": "Page Down",
        "backspace": "Backspace",
        "insert": "Insert",
        "delete": "Delete",
        "media_play_pause": "Play/Pause",
        "media_next": "Next Track",
        "media_prev": "Prev Track",
        "media_stop": "Stop Media",
        "volume_mute": "Mute",
        "volume_up": "Vol Up",
        "volume_down": "Vol Down",
        "numpad_mul": "Num *",
        "numpad_add": "Num +",
        "numpad_sub": "Num -",
        "numpad_dec": "Num .",
        "numpad_div": "Num /",
    }
    if tok in labels:
        return labels[tok]
    if tok.startswith("numpad_") and len(tok) == 8 and tok[-1].isdigit():
        return f"Num {tok[-1]}"
    return tok.replace("_", " ").title() if "_" in tok else tok.upper()


def _get_token_vks(token: str) -> list[int]:
    tok = normalize_key_token(token)
    if tok in VK_MAP:
        return VK_MAP[tok]
    if len(tok) == 1 and os.name == "nt":
        vk = ctypes.windll.user32.VkKeyScanW(ord(tok)) & 0xFF
        if vk and vk != 0xFF:
            return [vk]
    return []


def is_key_down(token: str) -> bool:
    """Check whether a key is physically held down using Windows GetAsyncKeyState."""
    if os.name != "nt":
        return False
    vks = _get_token_vks(token)
    return any(bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000) for vk in vks)


def _is_vk_down(vk: int) -> bool:
    if os.name != "nt":
        return False
    return bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000)


def load_settings():
    try:
        saved = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        settings = {**DEFAULTS, **saved}
        if isinstance(settings["hotkey"], str):
            old = settings["hotkey"].lower()
            if "ctrl" in old:
                settings["hotkey"] = ["ctrl"]
            else:
                settings["hotkey"] = [normalize_key_token(old)]
        elif isinstance(settings["hotkey"], list):
            normalized = [normalize_key_token(k) for k in settings["hotkey"] if str(k).strip()]
            settings["hotkey"] = sorted(set(normalized)) or list(DEFAULTS["hotkey"])
        if settings.get("animation_style") not in ANIMATION_STYLES:
            settings["animation_style"] = "Waveform (Audio-style)"
        return settings
    except (OSError, json.JSONDecodeError):
        return DEFAULTS.copy()


# ============================================================================
# Win32 SendInput, Clipboard Preservation & UIPI Elevation Check
# ============================================================================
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
        _u32.SendInput.restype = wintypes.UINT
        _u32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
        _u32.GetForegroundWindow.restype = wintypes.HWND
        _u32.GetForegroundWindow.argtypes = []
        _u32.GetWindowThreadProcessId.restype = wintypes.DWORD
        _u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        _u32.IsClipboardFormatAvailable.restype = wintypes.BOOL
        _u32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
        _u32.GetClipboardSequenceNumber.restype = wintypes.DWORD
        _u32.GetClipboardSequenceNumber.argtypes = []
    except Exception:
        pass


def _is_process_elevated(pid: int | None = None) -> bool:
    """Return True if the target (or current) process holds an elevated token."""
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
        if not adv.OpenProcessToken(proc_handle, TOKEN_QUERY, ctypes.byref(token_handle)):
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
            try:
                k32.CloseHandle(token_handle)
            except Exception:
                pass
        if own_handle and proc_handle:
            try:
                k32.CloseHandle(proc_handle)
            except Exception:
                pass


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

    ctrl_physically_down = _is_vk_down(VK_CONTROL) or _is_vk_down(0xA2) or _is_vk_down(0xA3)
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
        arr[idx].union.ki = _KEYBDINPUT(wVk=vk, wScan=0, dwFlags=flags, time=0, dwExtraInfo=0)

    sent = ctypes.windll.user32.SendInput(len(events), arr, ctypes.sizeof(_INPUT))
    return sent == len(events)


# ============================================================================
# High-Quality Anti-Aliased Rendering Functions
# ============================================================================
@functools.lru_cache(maxsize=8)
def _get_overlay_base(w: int, h: int, scale: int = 2) -> Image.Image:
    """Precompute translucent glass pill base with clean alpha-composited outer glow."""
    sw, sh = w * scale, h * scale
    pad = 10 * scale
    rx1, ry1, rx2, ry2 = pad, pad, sw - pad, sh - pad
    radius = (ry2 - ry1) // 2
    border_w = max(2, int(1.8 * scale))

    base = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))

    # 1. Soft diffused outer glow via L-channel masks (prevents transparent-black blur fringes)
    glow_mask_1 = Image.new("L", (sw, sh), 0)
    ImageDraw.Draw(glow_mask_1).rounded_rectangle(
        (rx1 - 2 * scale, ry1 - 2 * scale, rx2 + 2 * scale, ry2 + 2 * scale),
        radius=radius + 2 * scale,
        fill=95,
    )
    glow_mask_1 = glow_mask_1.filter(ImageFilter.GaussianBlur(5 * scale))
    glow_layer_1 = Image.new("RGBA", (sw, sh), (*RGB_BORDER_GLOW, 0))
    glow_layer_1.putalpha(glow_mask_1)
    base = Image.alpha_composite(base, glow_layer_1)

    glow_mask_2 = Image.new("L", (sw, sh), 0)
    ImageDraw.Draw(glow_mask_2).rounded_rectangle(
        (rx2 - 120 * scale, ry1 - 2 * scale, rx2 + 2 * scale, ry2 + 2 * scale),
        radius=radius + 2 * scale,
        fill=65,
    )
    glow_mask_2 = glow_mask_2.filter(ImageFilter.GaussianBlur(5 * scale))
    glow_layer_2 = Image.new("RGBA", (sw, sh), (*RGB_WAVE_ACCENT, 0))
    glow_layer_2.putalpha(glow_mask_2)
    base = Image.alpha_composite(base, glow_layer_2)

    d = ImageDraw.Draw(base)

    # 2. Translucent glass pill background: Deep Navy #151727
    d.rounded_rectangle((rx1, ry1, rx2, ry2), radius=radius, fill=(*RGB_COMP_BG, 236))

    # 3. Seamless gradient border: Neon Blue -> Electric Purple -> Soft Lavender
    grad = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    gd_grad = ImageDraw.Draw(grad)
    for x in range(sw):
        t = x / max(1, sw - 1)
        if t < 0.45:
            u = t / 0.45
            r = int(RGB_WAVE_HIGHLIGHT[0] + (RGB_BORDER_GLOW[0] - RGB_WAVE_HIGHLIGHT[0]) * u)
            g = int(RGB_WAVE_HIGHLIGHT[1] + (RGB_BORDER_GLOW[1] - RGB_WAVE_HIGHLIGHT[1]) * u)
            b = int(RGB_WAVE_HIGHLIGHT[2] + (RGB_BORDER_GLOW[2] - RGB_WAVE_HIGHLIGHT[2]) * u)
        else:
            u = (t - 0.45) / 0.55
            r = int(RGB_BORDER_GLOW[0] + (RGB_WAVE_ACCENT[0] - RGB_BORDER_GLOW[0]) * u)
            g = int(RGB_BORDER_GLOW[1] + (RGB_WAVE_ACCENT[1] - RGB_BORDER_GLOW[1]) * u)
            b = int(RGB_BORDER_GLOW[2] + (RGB_WAVE_ACCENT[2] - RGB_BORDER_GLOW[2]) * u)
        gd_grad.line([(x, 0), (x, sh)], fill=(r, g, b, 235))

    mask = Image.new("L", (sw, sh), 0)
    ImageDraw.Draw(mask).rounded_rectangle((rx1, ry1, rx2, ry2), radius=radius, outline=255, width=border_w)
    base.paste(grad, (0, 0), mask)

    # Top specular rim highlight
    d.line([(rx1 + radius, ry1 + 1), (rx2 - radius, ry1 + 1)], fill=(245, 245, 255, 90), width=max(1, int(1.0 * scale)))

    return base


@functools.lru_cache(maxsize=16)
def _get_viz_geometry(vw: int, style: str, num_chunks: int = 24):
    """Precompute sample X coordinates, window envelope, and gradient chunks for fast polyline rendering."""
    num_pts = max(24, min(int(vw), 160))
    xs = np.linspace(0.0, float(vw), num_pts)
    power = 1.2 if style == "ribbon" else 1.3
    env = (0.5 * (1.0 - np.cos(2.0 * np.pi * xs / max(1.0, float(vw))))) ** power

    chunks: list[tuple[int, int, tuple[int, int, int, int]]] = []
    if num_pts >= 2:
        chunk_count = min(num_chunks, num_pts - 1)
        edges = np.linspace(0, num_pts - 1, chunk_count + 1, dtype=int)
        for c in range(chunk_count):
            s_idx = int(edges[c])
            e_idx = int(edges[c + 1])
            if e_idx <= s_idx:
                continue
            t = (c + 0.5) / max(1, chunk_count)
            r = int(RGB_WAVE_HIGHLIGHT[0] + (RGB_WAVE_ACCENT[0] - RGB_WAVE_HIGHLIGHT[0]) * t)
            g = int(RGB_WAVE_HIGHLIGHT[1] + (RGB_WAVE_ACCENT[1] - RGB_WAVE_HIGHLIGHT[1]) * t)
            b = int(RGB_WAVE_HIGHLIGHT[2] + (RGB_WAVE_ACCENT[2] - RGB_WAVE_HIGHLIGHT[2]) * t)
            chunks.append((s_idx, e_idx + 1, (r, g, b, 255)))
    return xs, env, chunks


@functools.lru_cache(maxsize=8)
def _get_bar_colors(num_bars: int) -> tuple[tuple[int, int, int, int], ...]:
    colors = []
    for i in range(num_bars):
        t = i / max(1, num_bars - 1)
        r = int(RGB_WAVE_HIGHLIGHT[0] + (RGB_WAVE_ACCENT[0] - RGB_WAVE_HIGHLIGHT[0]) * t)
        g = int(RGB_WAVE_HIGHLIGHT[1] + (RGB_WAVE_ACCENT[1] - RGB_WAVE_HIGHLIGHT[1]) * t)
        b = int(RGB_WAVE_HIGHLIGHT[2] + (RGB_WAVE_ACCENT[2] - RGB_WAVE_HIGHLIGHT[2]) * t)
        colors.append((r, g, b, 255))
    return tuple(colors)


def _draw_visualizer(
    d: ImageDraw.ImageDraw,
    vx_start: int,
    cy: int,
    vw: int,
    max_amp: float,
    scale: int,
    style: str,
    state: str,
    phase: float,
    rms: float,
    num_bars: int = 11,
):
    """Draw anti-aliased audio visualizer using continuous phase (seconds) and smoothed RMS."""
    if style == "bars":
        bar_w = int(5.2 * scale)
        gap = (vw - num_bars * bar_w) / max(1, num_bars - 1)
        max_h = max_amp * 1.65
        bar_colors = _get_bar_colors(num_bars)
        for i in range(num_bars):
            bx = int(vx_start + i * (bar_w + gap))
            env = math.sin((i + 1) / (num_bars + 1) * math.pi)
            if state == "listening":
                osc = math.sin(phase * 6.5 + i * 0.72) * 0.28 + 0.72
                h_val = max(int(6 * scale), int(max_h * (0.22 + 0.78 * rms) * env * osc))
            elif state in ("transcribing", "loading", "waking"):
                osc = math.sin(phase * 5.2 - i * 0.52) * 0.35 + 0.65
                h_val = max(int(6 * scale), int(max_h * 0.56 * env * osc))
            elif state == "done":
                h_val = max(int(5 * scale), int(max_h * 0.30 * env))
            else:
                osc = math.sin(phase * 2.4 + i * 0.35) * 0.18 + 0.82
                h_val = max(int(5 * scale), int(max_h * 0.28 * env * osc))

            d.rounded_rectangle(
                (bx, cy - h_val // 2, bx + bar_w, cy + h_val // 2),
                radius=bar_w // 2,
                fill=bar_colors[i],
            )
            highlight_h = max(int(3 * scale), int(h_val * 0.35))
            d.rounded_rectangle(
                (bx + scale, cy - highlight_h // 2, bx + bar_w - scale, cy + highlight_h // 2),
                radius=bar_w // 2,
                fill=(245, 245, 255, 135),
            )

    elif style == "ribbon":
        xs, env, chunks = _get_viz_geometry(vw, "ribbon")
        if state == "listening":
            energy = 0.20 + 0.80 * rms
        elif state in ("transcribing", "loading", "waking"):
            energy = 0.45 + 0.12 * math.sin(phase * 4.5)
        elif state == "done":
            energy = 0.22
        else:
            energy = 0.32

        y_top = cy + np.sin(xs * 0.048 + phase * 4.2) * max_amp * energy * env
        y_bot = cy + np.sin(xs * 0.048 + phase * 4.2 + 1.25) * max_amp * energy * env * 0.72
        xs_int = (vx_start + xs).astype(int).tolist()
        yt_int = y_top.astype(int).tolist()
        yb_int = y_bot.astype(int).tolist()
        pts_top = list(zip(xs_int, yt_int))
        pts_poly = pts_top + list(reversed(list(zip(xs_int, yb_int))))
        if len(pts_poly) > 2:
            d.polygon(pts_poly, fill=(*RGB_WAVE_SHADOW, 165))
        stroke_w = max(1, int(2.5 * scale))
        for s_idx, e_idx, color in chunks:
            d.line(pts_top[s_idx:e_idx], fill=color, width=stroke_w, joint="curve")

    else:  # waveform (Audio-style)
        xs, env, chunks = _get_viz_geometry(vw, "waveform")
        if state == "listening":
            energy = 0.24 + 0.76 * rms
        elif state in ("transcribing", "loading", "waking"):
            energy = 0.42 + 0.16 * math.sin(phase * 4.2)
        elif state == "done":
            energy = 0.22
        else:
            energy = 0.34 + 0.10 * math.sin(phase * 2.4)

        k = 2.0 * np.pi / max(1, vw) * 2.9
        w_fill = np.sin(xs * k + phase * 4.0) * np.cos(xs * k * 0.5 - phase * 2.3)
        y_fill = cy + w_fill * max_amp * energy * env
        xs_int = (vx_start + xs).astype(int).tolist()
        yf_int = y_fill.astype(int).tolist()
        yf_bot = (cy - (y_fill - cy) * 0.65).astype(int).tolist()
        pts_fill = list(zip(xs_int, yf_int)) + list(reversed(list(zip(xs_int, yf_bot))))
        if len(pts_fill) > 2:
            d.polygon(pts_fill, fill=(*RGB_BORDER_GLOW, 85))

        w_acc = np.sin(xs * k * 1.32 + phase * 5.8 + 1.2) * env
        y_acc = (cy + w_acc * max_amp * energy * 0.75).astype(int).tolist()
        pts_acc = list(zip(xs_int, y_acc))
        d.line(pts_acc, fill=(*RGB_WAVE_ACCENT, 215), width=max(1, int(1.9 * scale)), joint="curve")

        w_main = np.sin(xs * k - phase * 4.6) * env
        y_main = (cy + w_main * max_amp * energy * 1.05).astype(int).tolist()
        pts_main = list(zip(xs_int, y_main))
        stroke_w = max(1, int(2.8 * scale))
        for s_idx, e_idx, color in chunks:
            d.line(pts_main[s_idx:e_idx], fill=color, width=stroke_w, joint="curve")


def render_hero_visualizer_image(w: int, h: int, style: str, state: str, phase: float, rms: float) -> Image.Image:
    """Render anti-aliased visualizer for the main window hero container."""
    scale = 2
    sw, sh = int(w * scale), int(h * scale)
    img = Image.new("RGBA", (sw, sh), (*RGB_HERO_BOX, 255))
    d = ImageDraw.Draw(img)
    pad = int(10 * scale)
    vw = sw - 2 * pad
    _draw_visualizer(
        d,
        vx_start=pad,
        cy=sh // 2,
        vw=vw,
        max_amp=(sh - 2 * pad) * 0.52,
        scale=scale,
        style=style,
        state=state,
        phase=phase,
        rms=rms,
        num_bars=13,
    )
    return img.resize((w, h), Image.Resampling.LANCZOS)


def _truncate_text_to_width(text: str, font: ImageFont.ImageFont, max_width: float) -> str:
    """Truncate text with an ellipsis if it exceeds max_width pixels."""
    if not text or max_width <= 0:
        return ""
    if font.getlength(text) <= max_width:
        return text
    ellipsis = "…"
    ellipsis_w = font.getlength(ellipsis)
    if ellipsis_w >= max_width:
        return ellipsis
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if font.getlength(text[:mid]) + ellipsis_w <= max_width:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + ellipsis


def render_overlay_pill_image(w: int, h: int, style: str, state: str, phase: float, rms: float, text: str) -> Image.Image:
    """Render high-end translucent glass pill with neon gradient glow and crisp typography."""
    scale = 2
    sw, sh = int(w * scale), int(h * scale)
    pad = int(10 * scale)

    base = _get_overlay_base(w, h, scale)
    img = base.copy()
    d = ImageDraw.Draw(img)
    cy = sh // 2

    # Visualizer Region
    vx_start = pad + int(18 * scale)
    vx_end = pad + int(110 * scale)
    vw = vx_end - vx_start
    _draw_visualizer(
        d,
        vx_start=vx_start,
        cy=cy,
        vw=vw,
        max_amp=(sh - 2 * pad) * 0.43,
        scale=scale,
        style=style,
        state=state,
        phase=phase,
        rms=rms,
        num_bars=9,
    )

    # Divider: Vertical hairline in Dark Purple (#332B5D)
    div_x = vx_end + int(13 * scale)
    div_h = int(12 * scale)
    d.line((div_x, cy - div_h, div_x, cy + div_h), fill=(*RGB_WAVE_SHADOW, 220), width=max(1, int(1.4 * scale)))

    # State indicator dot + Typography (clamped safely inside pill bounds)
    tx = div_x + int(14 * scale)
    if state == "done":
        dot_r = int(3.5 * scale)
        d.ellipse((tx, cy - dot_r, tx + dot_r * 2, cy + dot_r), fill=(16, 185, 129, 255))
        tx += dot_r * 2 + int(8 * scale)

    font = get_system_font(int(13.0 * scale), bold=False)
    right_margin = pad + int(16 * scale)
    max_text_w = max(24, sw - right_margin - tx)
    display_text = _truncate_text_to_width(text, font, max_text_w)
    bbox = font.getbbox(display_text or "A")
    th = bbox[3] - bbox[1]
    d.text((tx, cy - th // 2 - int(2 * scale)), display_text, font=font, fill=(*RGB_TEXT_MAIN, 255))

    return img.resize((w, h), Image.Resampling.LANCZOS)


# ============================================================================
# Floating Overlay Window (Per-Pixel Alpha Layered Indicator Pill)
# ============================================================================
KEY_COLOR = "#010204"


class _POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class _SIZE(ctypes.Structure):
    _fields_ = [("cx", wintypes.LONG), ("cy", wintypes.LONG)]


class _BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_ubyte),
        ("BlendFlags", ctypes.c_ubyte),
        ("SourceConstantAlpha", ctypes.c_ubyte),
        ("AlphaFormat", ctypes.c_ubyte),
    ]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


def _init_win32_layered_api():
    """Configure 64-bit safe ctypes signatures for UpdateLayeredWindow and GDI."""
    if os.name != "nt":
        return
    u32 = ctypes.windll.user32
    g32 = ctypes.windll.gdi32
    u32.GetAncestor.restype = wintypes.HWND
    u32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    u32.GetDC.restype = wintypes.HDC
    u32.GetDC.argtypes = [wintypes.HWND]
    u32.ReleaseDC.restype = ctypes.c_int
    u32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    u32.SetWindowPos.restype = wintypes.BOOL
    u32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, wintypes.UINT,
    ]
    g32.CreateCompatibleDC.restype = wintypes.HDC
    g32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    g32.DeleteDC.restype = wintypes.BOOL
    g32.DeleteDC.argtypes = [wintypes.HDC]
    g32.CreateDIBSection.restype = wintypes.HBITMAP
    g32.CreateDIBSection.argtypes = [
        wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
    ]
    g32.SelectObject.restype = wintypes.HGDIOBJ
    g32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    g32.DeleteObject.restype = wintypes.BOOL
    g32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    u32.UpdateLayeredWindow.restype = wintypes.BOOL
    u32.UpdateLayeredWindow.argtypes = [
        wintypes.HWND, wintypes.HDC, ctypes.POINTER(_POINT), ctypes.POINTER(_SIZE),
        wintypes.HDC, ctypes.POINTER(_POINT), wintypes.COLORREF,
        ctypes.POINTER(_BLENDFUNCTION), wintypes.DWORD,
    ]


_init_win32_layered_api()


class FloatingOverlay:
    """Floating rounded status pill with true per-pixel alpha and smooth time-based fade/slide."""

    def __init__(self, root, width: int = 400, height: int = 66):
        self.root = root
        self.width = width
        self.height = height
        self.visible = False
        self.fading_out = False
        self.opacity = 0.0
        self.y_offset = 10.0
        self.x = 0
        self.y = 0
        self._last_frame_ts = time.monotonic()
        self._last_args: tuple[str, str, str, float, float] | None = None
        self._use_layered = False

        self.top = tk.Toplevel(root)
        self.top.overrideredirect(True)
        self.top.configure(bg=KEY_COLOR)
        self.top.withdraw()

        self.canvas = None
        self.canvas_img_ref = None
        self.canvas_item = None

        self.root_hwnd = None
        self._init_layered_window()
        if not self._use_layered:
            self._init_fallback_canvas()

    def _init_fallback_canvas(self):
        """Normalize Toplevel state and initialize the Tkinter Canvas fallback cleanly."""
        try:
            self.top.withdraw()
            self.top.attributes("-topmost", True)
            self.top.wm_attributes("-toolwindow", True)
            self.top.wm_attributes("-transparentcolor", KEY_COLOR)
        except Exception:
            pass
        if self.canvas is None:
            self.canvas = tk.Canvas(
                self.top,
                width=self.width,
                height=self.height,
                bg=KEY_COLOR,
                bd=0,
                highlightthickness=0,
                relief="flat",
            )
            self.canvas.pack(fill="both", expand=True)
        self.top.withdraw()

    def _init_layered_window(self):
        if os.name != "nt":
            return
        user32 = ctypes.windll.user32
        GWL_EXSTYLE = -20
        WS_EX_NOACTIVATE = 0x08000000
        WS_EX_LAYERED = 0x00080000
        WS_EX_TRANSPARENT = 0x00000020
        WS_EX_TOOLWINDOW = 0x00000080
        orig_style = None
        hwnd = None
        try:
            self.top.update_idletasks()
            child_hwnd = self.top.winfo_id()
            hwnd = user32.GetAncestor(child_hwnd, 2) or child_hwnd
            self.root_hwnd = hwnd
            orig_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            new_style = orig_style | WS_EX_NOACTIVATE | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_style)
            self.top.deiconify()
            self.opacity = 0.0
            blank = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
            ok = self._blit_layered(blank)
            user32.ShowWindow(hwnd, 0)  # SW_HIDE
            if ok:
                user32.SetWindowPos(hwnd, wintypes.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
                self._use_layered = True
                return
        except Exception:
            pass

        # Cleanly revert partial Win32 state before falling back to Tkinter Canvas
        if hwnd is not None and orig_style is not None:
            try:
                user32.ShowWindow(hwnd, 0)
                user32.SetWindowLongW(hwnd, GWL_EXSTYLE, orig_style)
            except Exception:
                pass
        try:
            self.top.withdraw()
        except Exception:
            pass
        self.root_hwnd = None
        self._use_layered = False

    def update_position(self):
        try:
            class RECT(ctypes.Structure):
                _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG), ("right", wintypes.LONG), ("bottom", wintypes.LONG)]
            rc = RECT()
            SPI_GETWORKAREA = 0x0030
            if ctypes.windll.user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rc), 0):
                sw = rc.right - rc.left
                self.x = rc.left + (sw - self.width) // 2
                self.y = rc.bottom - self.height - 46
                return
        except Exception:
            pass
        sw = self.top.winfo_screenwidth()
        sh = self.top.winfo_screenheight()
        self.x = (sw - self.width) // 2
        self.y = sh - self.height - 72

    def is_visible(self) -> bool:
        return self.visible

    def show(self, text: str, state: str, style: str, phase: float, rms: float):
        was_hidden = not self.visible or self.fading_out
        self.visible = True
        self.fading_out = False
        if was_hidden:
            self._last_frame_ts = time.monotonic()
            self.opacity = 0.08 if self._use_layered else 1.0
            self.y_offset = 10.0 if self._use_layered else 0.0
            self.update_position()
            if self._use_layered and self.root_hwnd:
                self.update_frame(text, state, style, phase, rms)
                ctypes.windll.user32.ShowWindow(self.root_hwnd, 8)  # SW_SHOWNA
                ctypes.windll.user32.SetWindowPos(
                    self.root_hwnd, wintypes.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010
                )
                return
            self.top.geometry(f"{self.width}x{self.height}+{self.x}+{int(self.y + self.y_offset)}")
            self.top.deiconify()
            self.top.lift()
            self.top.attributes("-topmost", True)
        self.update_frame(text, state, style, phase, rms)

    def _blit_layered(self, pill: Image.Image):
        """Composite RGBA PIL image onto the layered window with per-pixel alpha."""
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32

        rgba = np.asarray(pill, dtype=np.uint16)
        alpha = rgba[..., 3:4]
        bgr = (rgba[..., [2, 1, 0]] * alpha + 127) // 255
        bgra = np.concatenate((bgr, alpha), axis=-1).astype(np.uint8)
        bgra = np.ascontiguousarray(bgra)

        bmi = _BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.biWidth = self.width
        bmi.biHeight = -self.height  # top-down DIB
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bmi.biCompression = 0  # BI_RGB

        hdc_screen = user32.GetDC(None)
        hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
        bits_ptr = ctypes.c_void_p()
        hbitmap = gdi32.CreateDIBSection(hdc_screen, ctypes.byref(bmi), 0, ctypes.byref(bits_ptr), None, 0)
        if not hbitmap:
            gdi32.DeleteDC(hdc_mem)
            user32.ReleaseDC(None, hdc_screen)
            return False

        ctypes.memmove(bits_ptr, bgra.ctypes.data, bgra.nbytes)
        old_bmp = gdi32.SelectObject(hdc_mem, hbitmap)

        pt_dst = _POINT(self.x, int(self.y + round(self.y_offset)))
        sz = _SIZE(self.width, self.height)
        pt_src = _POINT(0, 0)
        alpha_byte = max(0, min(255, int(round(self.opacity * 255))))
        blend = _BLENDFUNCTION(0, 0, alpha_byte, 1)  # AC_SRC_OVER, AC_SRC_ALPHA

        ok = bool(
            user32.UpdateLayeredWindow(
                self.root_hwnd,
                hdc_screen,
                ctypes.byref(pt_dst),
                ctypes.byref(sz),
                hdc_mem,
                ctypes.byref(pt_src),
                0,
                ctypes.byref(blend),
                2,  # ULW_ALPHA
            )
        )

        gdi32.SelectObject(hdc_mem, old_bmp)
        gdi32.DeleteObject(hbitmap)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(None, hdc_screen)
        return ok

    def update_frame(self, text: str, state: str, style: str, phase: float, rms: float):
        if not self.visible:
            return

        now = time.monotonic()
        dt = max(0.008, min(0.1, now - self._last_frame_ts))
        self._last_frame_ts = now

        if self.fading_out:
            self.opacity = max(0.0, self.opacity - 7.5 * dt)
            self.y_offset = min(10.0, self.y_offset + 75.0 * dt)
            if self.opacity <= 0.01:
                self.visible = False
                self.fading_out = False
                try:
                    if self._use_layered and self.root_hwnd:
                        ctypes.windll.user32.ShowWindow(self.root_hwnd, 0)  # SW_HIDE
                    else:
                        self.top.withdraw()
                except Exception:
                    pass
                return
        else:
            self.opacity = min(1.0, self.opacity + 9.0 * dt)
            self.y_offset = max(0.0, self.y_offset * math.exp(-18.0 * dt))

        self._last_args = (text, state, style, phase, rms)
        pill = render_overlay_pill_image(self.width, self.height, style, state, phase, rms, text)

        if self._use_layered and self.root_hwnd:
            if self._blit_layered(pill):
                return

        if self.canvas is None:
            return
        bg = Image.new("RGB", (self.width, self.height), (1, 2, 4))
        bg.paste(pill, (0, 0), pill)
        photo = ImageTk.PhotoImage(bg)
        self.canvas_img_ref = photo

        if self.canvas_item is None:
            self.canvas_item = self.canvas.create_image(self.width // 2, self.height // 2, image=photo)
        else:
            self.canvas.itemconfig(self.canvas_item, image=photo)

    def hide(self):
        if not self.visible or self.fading_out:
            return
        if self._use_layered and self.root_hwnd and self._last_args is not None:
            self._last_frame_ts = time.monotonic()
            self.fading_out = True
            return
        self.visible = False
        try:
            if self._use_layered and self.root_hwnd:
                ctypes.windll.user32.ShowWindow(self.root_hwnd, 0)  # SW_HIDE
            else:
                self.top.withdraw()
        except Exception:
            pass

    def destroy(self):
        try:
            self.top.destroy()
        except Exception:
            pass


# ============================================================================
# Hardware Hotkey Poller & Capture Controller (No Global Keyboard Hook)
# ============================================================================
class HotkeyPoller:
    """Dedicated GetAsyncKeyState poller supporting hold delay, extra-key guard, and hotkey capture."""

    def __init__(self, initial_hotkey: set[str], events: queue.Queue, is_recording_fn, on_start, on_stop):
        self._lock = threading.Lock()
        self._hotkey: set[str] = {normalize_key_token(k) for k in initial_hotkey if str(k).strip()}
        self._allowed_vks: set[int] = self._compute_allowed_vks(self._hotkey)
        self._events = events
        self._is_recording = is_recording_fn
        self._on_start = on_start
        self._on_stop = on_stop

        self._stop_requested = False
        self.suppress_shortcut = False

        # Hold-delay & extra-key state
        self._hold_start: float | None = None
        self._aborted_until_release = False

        # Polling-based hotkey capture state
        self.capturing = False
        self._capture_cancelling = False
        self._capture_keys: set[str] = set()
        self._capture_was_down = False
        self._capture_ignore_vks: set[int] = set()

        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    @staticmethod
    def _compute_allowed_vks(hotkey: set[str]) -> set[int]:
        allowed: set[int] = set()
        for tok in hotkey:
            allowed.update(_get_token_vks(tok))
            if tok in ("ctrl_l", "ctrl_r"):
                allowed.add(0x11)
            elif tok in ("shift_l", "shift_r"):
                allowed.add(0x10)
            elif tok in ("alt_l", "alt_r"):
                allowed.add(0x12)
        return allowed

    def set_hotkey(self, keys: set[str]):
        with self._lock:
            self._hotkey = {normalize_key_token(k) for k in keys if str(k).strip()}
            self._allowed_vks = self._compute_allowed_vks(self._hotkey)
            self._hold_start = None
            self._aborted_until_release = False

    def get_hotkey(self) -> set[str]:
        with self._lock:
            return set(self._hotkey)

    def begin_capture(self):
        with self._lock:
            self._capture_ignore_vks = {vk for vk in CAPTURE_VK_TO_TOKEN if _is_vk_down(vk)}
            self._capture_keys.clear()
            self._capture_was_down = False
            self._capture_cancelling = False
            self._hold_start = None
            self._aborted_until_release = False
            self.capturing = True

    def ensure_alive(self):
        if not self._stop_requested and not self._thread.is_alive():
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()

    def stop(self):
        self._stop_requested = True

    def _poll_capture_step(self):
        with self._lock:
            if not self.capturing:
                return
            self._capture_ignore_vks = {vk for vk in self._capture_ignore_vks if _is_vk_down(vk)}
            down_tokens = {
                tok
                for vk, tok in CAPTURE_VK_TO_TOKEN.items()
                if vk not in self._capture_ignore_vks and _is_vk_down(vk)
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
                    self._events.put(("hotkey_cancelled", None))
                return
            if down_tokens:
                self._capture_was_down = True
                self._capture_keys.update(down_tokens)
            elif self._capture_was_down and self._capture_keys:
                selected = set(self._capture_keys)
                self.capturing = False
                self._capture_keys.clear()
                self._capture_was_down = False
                self._hold_start = None
                self._aborted_until_release = True
                self._events.put(("hotkey", selected))

    def _loop(self):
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
                    vk not in allowed_vks and _is_vk_down(vk)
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


# ============================================================================
# Serialized Model & Transcription Worker
# ============================================================================
class TranscriptionWorker:
    """Single-worker queue executing model downloads, CUDA/CPU loads, unloads, and FIFO transcriptions."""

    def __init__(self, events: queue.Queue):
        self._events = events
        self._cmd_queue: queue.Queue = queue.Queue()
        self._state_lock = threading.Lock()
        self._stop_requested = False

        self._model = None
        self._loaded_model_name: str | None = None
        self._device_used: str | None = None
        self._desired_generation = 0
        self._desired_model: str = DEFAULTS["model"]
        self._loading_model_name: str | None = None
        self._model_paths: dict[str, str] = {}
        self._cublas_warmed_up = False
        self._pending_transcriptions = 0
        self._active_transcribing = False

        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def ensure_alive(self):
        if not self._stop_requested and not self._thread.is_alive():
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def is_ready(self) -> bool:
        with self._state_lock:
            return self._model is not None and self._loading_model_name is None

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

    def get_device_used(self) -> str | None:
        with self._state_lock:
            return self._device_used

    def set_desired_model(self, model_name: str):
        with self._state_lock:
            self._desired_model = model_name

    def request_load(self, model_name: str, force: bool = False, quiet_status: bool = False) -> bool:
        with self._state_lock:
            self._desired_model = model_name
            if not force:
                if self._model is not None and self._loaded_model_name == model_name:
                    return False
                if self._loading_model_name == model_name:
                    return False
            self._desired_generation += 1
            gen = self._desired_generation
            if force:
                self._model = None
                self._loaded_model_name = None
                self._device_used = None
            self._loading_model_name = model_name
            busy_ahead = self._active_transcribing or self._pending_transcriptions > 0

        if not quiet_status:
            msg = f"Queued reload for {model_name}…" if busy_ahead else f"Preparing {model_name}…"
            self._events.put(("status", msg, "#F59E0B"))
        self._events.put(("state", "loading"))
        self._cmd_queue.put(("load", gen, model_name))
        return True

    def enqueue_transcription(self, audio: np.ndarray, model_name: str) -> int:
        with self._state_lock:
            self._desired_model = model_name
            queued_ahead = self._pending_transcriptions + (1 if self._active_transcribing else 0)
            self._pending_transcriptions += 1
        self._cmd_queue.put(("transcribe", audio, model_name))
        return queued_ahead

    def request_unload(self):
        with self._state_lock:
            if (
                self._model is None
                or self._loading_model_name is not None
                or self._active_transcribing
                or self._pending_transcriptions > 0
            ):
                return
        self._cmd_queue.put(("unload",))

    def stop(self):
        self._stop_requested = True
        self._cmd_queue.put(("stop",))

    def _download_with_progress(self, model_name: str) -> str:
        if model_name in self._model_paths:
            return self._model_paths[model_name]

        try:
            path = download_model(model_name, local_files_only=True)
            self._model_paths[model_name] = path
            return path
        except Exception:
            pass

        self._events.put(("status", f"Downloading {model_name} model (first time)…", "#F59E0B"))
        self._events.put(("overlay_status", (f"Downloading {model_name}…", "loading")))

        if _hf_hub is not None and _fw_utils is not None and _tqdm_base is not None:
            repo_id = model_name if "/" in model_name else _fw_utils._MODELS.get(model_name)
            if repo_id:
                events = self._events
                last_emit = [0.0]

                class _ProgressTqdm(_tqdm_base):
                    def __init__(self, *args, **kwargs):
                        kwargs["disable"] = True
                        super().__init__(*args, **kwargs)

                    def update(self, n=1):
                        super().update(n)
                        total = getattr(self, "total", None) or 0
                        current = getattr(self, "n", 0) or 0
                        now = time.monotonic()
                        if total >= 1_048_576 and (now - last_emit[0] >= 0.25 or current >= total):
                            last_emit[0] = now
                            pct = min(100, int(round(100.0 * current / total)))
                            mb_done = current / (1024 * 1024)
                            mb_tot = total / (1024 * 1024)
                            events.put(
                                ("status", f"Downloading {model_name}… {pct}% ({mb_done:.0f}/{mb_tot:.0f} MB)", "#F59E0B")
                            )

                try:
                    allow_patterns = [
                        "config.json",
                        "preprocessor_config.json",
                        "model.bin",
                        "tokenizer.json",
                        "vocabulary.*",
                    ]
                    path = _hf_hub.snapshot_download(
                        repo_id,
                        local_files_only=False,
                        allow_patterns=allow_patterns,
                        tqdm_class=_ProgressTqdm,
                    )
                    self._model_paths[model_name] = path
                    return path
                except Exception:
                    pass

        path = download_model(model_name)
        self._model_paths[model_name] = path
        return path

    def _load_model_with_fallback(self, model_name: str, generation: int) -> tuple[object | None, str | None, str | None]:
        """Download if needed, load on CUDA, and fall back cleanly to CPU int8 if CUDA fails."""
        local_path = self._download_with_progress(model_name)

        with self._state_lock:
            if generation != self._desired_generation:
                return None, None, None

        self._events.put(("status", f"Loading {model_name} on GPU…", "#F59E0B"))
        gpu_err_msg = None
        try:
            model = WhisperModel(local_path, device="cuda", compute_type="float16", local_files_only=True)
            if not self._cublas_warmed_up:
                warmup, _ = model.transcribe(
                    np.zeros(SAMPLE_RATE, dtype=np.float32), language="en", vad_filter=False, beam_size=1
                )
                list(warmup)
                self._cublas_warmed_up = True
            return model, "cuda", None
        except Exception as gpu_error:
            gpu_err_msg = str(gpu_error)

        with self._state_lock:
            if generation != self._desired_generation:
                return None, None, None

        self._events.put(("status", f"CUDA unavailable — loading {model_name} on CPU…", "#F59E0B"))
        model = WhisperModel(local_path, device="cpu", compute_type="int8", local_files_only=True)
        return model, "cpu", gpu_err_msg

    def _handle_load(self, generation: int, model_name: str):
        try:
            with self._state_lock:
                if generation != self._desired_generation:
                    return
                self._loading_model_name = model_name

            model, device, fallback_reason = self._load_model_with_fallback(model_name, generation)
            if model is None or device is None:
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

            self._events.put(("model", (model_name, device, fallback_reason)))
        except Exception as exc:
            with self._state_lock:
                if generation == self._desired_generation:
                    self._model = None
                    self._loaded_model_name = None
                    self._device_used = None
                    self._loading_model_name = None
            self._events.put(("model_error", str(exc)))

    def _ensure_model_for_transcription(self, fallback_model_name: str) -> tuple[object | None, str | None]:
        with self._state_lock:
            model = self._model
            device = self._device_used
            target = self._desired_model or fallback_model_name
            gen = self._desired_generation
        if model is not None:
            return model, device

        with self._state_lock:
            self._desired_generation += 1
            gen = self._desired_generation
            self._loading_model_name = target
        self._events.put(("state", "loading"))
        self._handle_load(gen, target)
        with self._state_lock:
            return self._model, self._device_used

    def _handle_transcribe(self, audio: np.ndarray, requested_model: str):
        with self._state_lock:
            self._active_transcribing = True
        handled_accounting = False
        try:
            model, device = self._ensure_model_for_transcription(requested_model)
            if model is None:
                return

            dev_label = "NVIDIA GPU" if device == "cuda" else "CPU"
            self._events.put(("status", f"Transcribing on {dev_label}…", COLOR_WAVE_ACCENT))
            self._events.put(("overlay_status", ("Transcribing…", "transcribing")))
            self._events.put(("state", "transcribing"))

            try:
                segments, info = model.transcribe(
                    audio, language=None, task="transcribe", multilingual=True, vad_filter=True, beam_size=5
                )
                result = "".join(segment.text for segment in segments).strip()
            except Exception as runtime_err:
                if device == "cuda":
                    # Attempt automatic CPU fallback if CUDA failed mid-inference
                    with self._state_lock:
                        target = self._loaded_model_name or self._desired_model
                        local_path = self._model_paths.get(target)
                    if local_path:
                        self._events.put(("status", "GPU error — retrying on CPU…", "#F59E0B"))
                        cpu_model = WhisperModel(local_path, device="cpu", compute_type="int8", local_files_only=True)
                        with self._state_lock:
                            self._model = cpu_model
                            self._device_used = "cpu"
                        device = "cpu"
                        segments, info = cpu_model.transcribe(
                            audio, language=None, task="transcribe", multilingual=True, vad_filter=True, beam_size=5
                        )
                        result = "".join(segment.text for segment in segments).strip()
                    else:
                        raise runtime_err
                else:
                    raise runtime_err

            detected = {"en": "English", "hi": "Hindi"}.get(info.language, (info.language or "auto").upper())
            with self._state_lock:
                self._active_transcribing = False
                self._pending_transcriptions = max(0, self._pending_transcriptions - 1)
                remaining = self._pending_transcriptions
                handled_accounting = True
            self._events.put(("result", (result, detected, device or "cpu", remaining)))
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
            self._events.put(("transcription_error", str(exc), remaining))
        finally:
            if not handled_accounting:
                with self._state_lock:
                    self._active_transcribing = False
                    self._pending_transcriptions = max(0, self._pending_transcriptions - 1)

    def _handle_unload(self):
        with self._state_lock:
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
        self._events.put(("unloaded", None))

    def _run(self):
        while not self._stop_requested:
            try:
                cmd = self._cmd_queue.get(timeout=0.5)
            except queue.Empty:
                continue

            kind = cmd[0]
            if kind == "stop":
                break
            elif kind == "load":
                self._handle_load(cmd[1], cmd[2])
            elif kind == "transcribe":
                self._handle_transcribe(cmd[1], cmd[2])
            elif kind == "unload":
                self._handle_unload()


# ============================================================================
# System Tray Icon Controller (With Cached Base Assets)
# ============================================================================
class TrayController:
    """Renders and updates the system tray icon with cached logo/background images."""

    def __init__(self, on_show, on_quit, status_text_fn):
        self._on_show = on_show
        self._on_quit = on_quit
        self._status_text_fn = status_text_fn
        self._logo_cache: dict[int, Image.Image | None] = {}
        self._fallback_bg_cache: dict[tuple[str, int], Image.Image] = {}
        self._static_icon_cache: dict[tuple[str, int], Image.Image] = {}

        menu = pystray.Menu(
            pystray.MenuItem("Open Rorishper", self._menu_show, default=True),
            pystray.MenuItem(lambda item: self._status_text_fn(), self._menu_noop, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", self._menu_quit),
        )
        self.icon = pystray.Icon(
            "rorishper",
            self.make_icon_image("loading", 0),
            f"{APP_NAME} · {self._status_text_fn()}",
            menu,
        )
        self._thread = threading.Thread(target=self._run_safe, daemon=True)
        self._thread.start()

    def _run_safe(self):
        try:
            self.icon.run()
        except Exception:
            pass

    def _menu_show(self, icon=None, item=None):
        self._on_show()

    def _menu_noop(self, icon=None, item=None):
        return None

    def _menu_quit(self, icon=None, item=None):
        self._on_quit()

    def _get_cached_logo(self, size: int) -> Image.Image | None:
        if size in self._logo_cache:
            cached = self._logo_cache[size]
            return cached.copy() if cached is not None else None

        logo_path = APP_DIR / "icons" / "logo_clean.png"
        if not logo_path.exists():
            logo_path = APP_DIR / "icons" / "logo.png"

        loaded = None
        if logo_path.exists():
            try:
                with Image.open(logo_path) as raw:
                    loaded = raw.convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
            except Exception:
                loaded = None
        self._logo_cache[size] = loaded
        return loaded.copy() if loaded is not None else None

    def _get_fallback_base(self, state: str, size: int) -> Image.Image:
        key = (state, size)
        if key in self._fallback_bg_cache:
            return self._fallback_bg_cache[key].copy()

        s = size / 64.0
        image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        palettes = {
            "ready": {
                "bg": COLOR_MAIN_BG, "border": COLOR_BORDER_GLOW, "mic": COLOR_TEXT_MAIN,
                "cradle": COLOR_WAVE_HIGHLIGHT,
            },
            "listening": {
                "bg": COLOR_MAIN_BG, "border": COLOR_WAVE_HIGHLIGHT, "mic": COLOR_TEXT_MAIN,
                "cradle": COLOR_WAVE_ACCENT,
            },
            "transcribing": {
                "bg": COLOR_MAIN_BG, "border": COLOR_WAVE_ACCENT, "mic": COLOR_TEXT_MAIN,
                "cradle": COLOR_BORDER_GLOW,
            },
            "loading": {
                "bg": COLOR_MAIN_BG, "border": "#F59E0B", "mic": COLOR_TEXT_MAIN,
                "cradle": "#FBBF24",
            },
            "sleeping": {
                "bg": COLOR_MAIN_BG, "border": COLOR_WAVE_SHADOW, "mic": COLOR_TEXT_MUTED,
                "cradle": "#474E68",
            },
            "error": {
                "bg": COLOR_MAIN_BG, "border": "#EF4444", "mic": COLOR_TEXT_MAIN,
                "cradle": "#F87171",
            },
        }
        p = palettes.get(state, palettes["ready"])
        bg_rgb = tuple(int(p["bg"][i:i + 2], 16) for i in (1, 3, 5))
        accent_rgb = tuple(int(p["border"][i:i + 2], 16) for i in (1, 3, 5))
        gradient = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        gd = ImageDraw.Draw(gradient)
        for y in range(size):
            t = 0.24 * (1 - y / max(1, size - 1))
            rgb = tuple(round(a + (b - a) * t) for a, b in zip(bg_rgb, accent_rgb))
            gd.line((0, y, size, y), fill=(*rgb, 255))
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).rounded_rectangle((2 * s, 2 * s, 62 * s, 62 * s), radius=16 * s, fill=255)
        image.paste(gradient, (0, 0), mask)
        draw = ImageDraw.Draw(image)
        border_w = max(2, int(3.5 * s))
        draw.rounded_rectangle((2 * s, 2 * s, 62 * s, 62 * s), radius=16 * s, outline=p["border"], width=border_w)
        draw.rounded_rectangle((25 * s, 11 * s, 39 * s, 34 * s), radius=7 * s, fill=p["mic"])
        draw.arc((17 * s, 19 * s, 47 * s, 41 * s), start=0, end=180, fill=p["cradle"], width=max(2, int(4 * s)))
        draw.line([(32 * s, 41 * s), (32 * s, 49 * s)], fill=p["cradle"], width=max(2, int(4 * s)))
        draw.line([(24 * s, 49 * s), (40 * s, 49 * s)], fill=p["cradle"], width=max(2, int(4 * s)))

        self._fallback_bg_cache[key] = image
        return image.copy()

    def make_icon_image(self, state: str, frame: int = 0, size: int = 64) -> Image.Image:
        """Render tray icon using cached logo/base assets."""
        is_animated = state in ("listening", "transcribing", "loading")
        if not is_animated and (state, size) in self._static_icon_cache:
            return self._static_icon_cache[(state, size)]

        s = size / 64.0
        image = self._get_cached_logo(size)
        if image is None:
            image = self._get_fallback_base(state, size)

        draw = ImageDraw.Draw(image)

        if state == "listening":
            pulse_stage = frame % 3
            wave_color1 = COLOR_WAVE_HIGHLIGHT
            wave_color2 = COLOR_WAVE_ACCENT if pulse_stage == 2 else COLOR_BORDER_GLOW
            draw.arc((10 * s, 16 * s, 22 * s, 36 * s), start=105, end=255, fill=wave_color1, width=max(2, int(3 * s)))
            draw.arc((42 * s, 16 * s, 54 * s, 36 * s), start=285, end=75, fill=wave_color1, width=max(2, int(3 * s)))
            if pulse_stage >= 1:
                draw.arc((4 * s, 11 * s, 18 * s, 41 * s), start=105, end=255, fill=wave_color2, width=max(2, int(3 * s)))
                draw.arc((46 * s, 11 * s, 60 * s, 41 * s), start=285, end=75, fill=wave_color2, width=max(2, int(3 * s)))

        elif state == "transcribing":
            deg = (frame * 40) % 360
            rad = math.radians(deg)
            cx, cy = 32 * s, 32 * s
            orb_r = 25 * s
            x1 = cx + orb_r * math.cos(rad)
            y1 = cy + orb_r * math.sin(rad)
            draw.ellipse(
                (x1 - 4.5 * s, y1 - 4.5 * s, x1 + 4.5 * s, y1 + 4.5 * s),
                fill=COLOR_WAVE_HIGHLIGHT, outline="#ffffff", width=max(1, int(1.5 * s)),
            )
            x2 = cx + orb_r * math.cos(rad + math.pi)
            y2 = cy + orb_r * math.sin(rad + math.pi)
            draw.ellipse(
                (x2 - 4 * s, y2 - 4 * s, x2 + 4 * s, y2 + 4 * s),
                fill=COLOR_WAVE_ACCENT, outline="#ffffff", width=max(1, int(1.5 * s)),
            )

        elif state == "loading":
            start_ang = (frame * 45) % 360
            draw.arc((5 * s, 5 * s, 59 * s, 59 * s), start=start_ang, end=start_ang + 110, fill="#FBBF24", width=max(2, int(4 * s)))

        badge_palettes = {
            "ready": ("#10B981", "#A7F3D0"),
            "listening": (COLOR_WAVE_HIGHLIGHT, COLOR_WAVE_ACCENT),
            "transcribing": (COLOR_WAVE_ACCENT, "#FFFFFF"),
            "loading": ("#F59E0B", "#FEF3C7"),
            "sleeping": (COLOR_BORDER_GLOW, COLOR_WAVE_ACCENT),
            "error": ("#EF4444", "#FEE2E2"),
        }
        b_color, b_hi = badge_palettes.get(state, badge_palettes["ready"])
        bx, by = 50 * s, 50 * s
        badge_r = 10.5 * s
        if state == "listening":
            badge_r += 1.5 * s if (frame % 2 == 0) else 0

        if state == "sleeping":
            draw.ellipse((bx - badge_r - 2 * s, by - badge_r - 2 * s, bx + badge_r + 2 * s, by + badge_r + 2 * s), fill=COLOR_MAIN_BG)
            draw.ellipse((bx - badge_r, by - badge_r, bx + badge_r, by + badge_r), fill="#1E2235", outline="#475569", width=max(1, int(2 * s)))
            draw.arc((bx - 5 * s, by - 5 * s, bx + 5 * s, by + 5 * s), start=50, end=250, fill=COLOR_WAVE_ACCENT, width=max(2, int(2.5 * s)))
        else:
            draw.ellipse((bx - badge_r - 2.5 * s, by - badge_r - 2.5 * s, bx + badge_r + 2.5 * s, by + badge_r + 2.5 * s), fill=COLOR_MAIN_BG)
            draw.ellipse((bx - badge_r, by - badge_r, bx + badge_r, by + badge_r), fill=b_color, outline="#ffffff", width=max(1, int(1.5 * s)))
            draw.ellipse((bx - 3 * s, by - 3 * s, bx + 3 * s, by + 3 * s), fill=b_hi)

        if not is_animated:
            self._static_icon_cache[(state, size)] = image
        return image

    def set_state(self, state: str):
        try:
            self.icon.icon = self.make_icon_image(state, 0)
            self.icon.title = f"{APP_NAME} · {self._status_text_fn()}"
            self.icon.update_menu()
        except Exception:
            pass

    def animate_step(self, state: str, frame: int):
        if state in ("listening", "transcribing", "loading"):
            try:
                self.icon.icon = self.make_icon_image(state, frame)
            except Exception:
                pass

    def stop(self):
        try:
            self.icon.stop()
        except Exception:
            pass


# ============================================================================
# Main RorishperFlow Application
# ============================================================================
class RorishperFlow:
    def __init__(self, root, instance_guard: SingleInstanceGuard | None = None):
        self.root = root
        self._instance_guard = instance_guard
        self.root.title(APP_NAME)
        self.root.geometry("510x750")
        self.root.minsize(470, 700)
        self.root.configure(fg_color=COLOR_MAIN_BG)

        self.settings = load_settings()
        self.hotkey = set(self.settings["hotkey"])
        self._stop_requested = False
        self.recording = False
        self.was_sleeping = False
        self._audio_lock = threading.Lock()
        self.audio_parts: list[np.ndarray] = []
        self.stream = None
        self._paste_lock = threading.Lock()

        self.events: queue.Queue = queue.Queue()
        self.last_activity = time.monotonic()
        self.runtime_state = "loading"
        self.anim_frame = 0
        self._anim_t0 = time.monotonic()
        self.latest_rms = 0.0
        self.smooth_rms = 0.0
        self._overlay_hide_job = None
        self._after_jobs: dict[str, str | None] = {}
        self._hero_dirty = True
        self.last_transcript = ""

        self.selected_model = self.settings["model"]
        self.model_var = ctk.StringVar(value=self.settings["model"])
        self.animation_style_var = ctk.StringVar(value=self.settings.get("animation_style", "Waveform (Audio-style)"))
        self.status_var = ctk.StringVar(value="Starting up…")
        self.paste_var = ctk.BooleanVar(value=self.settings.get("paste", True))
        self.idle_unload_var = ctk.BooleanVar(value=self.settings.get("idle_unload", True))
        self.overlay_var = ctk.BooleanVar(value=self.settings.get("show_overlay", True))
        self.auto_update_var = ctk.BooleanVar(value=self.settings.get("auto_update", True))
        self.update_info = None
        self.update_in_progress = False
        local_info = updater.get_local_version_info()
        commit_str = local_info.get("commit", "")[:7]
        self.update_status_var = ctk.StringVar(
            value=f"v{local_info.get('version', '1.1.1')} ({commit_str})" if commit_str else f"v{local_info.get('version', '1.1.1')}"
        )

        # Floating overlay state
        self.overlay_text = "Listening — release to finish"
        self.overlay_mode = "listening"

        # Serialized transcription & model worker
        self.worker = TranscriptionWorker(self.events)
        self.worker.set_desired_model(self.selected_model)

        # Pure GetAsyncKeyState hotkey poller & capture (no global keyboard hook)
        self.poller = HotkeyPoller(
            initial_hotkey=self.hotkey,
            events=self.events,
            is_recording_fn=lambda: self.recording,
            on_start=self.start_recording,
            on_stop=self.stop_recording,
        )

        self._init_overlay()
        self._build_ui()
        self.tray_controller = TrayController(
            on_show=lambda: self.root.after(0, self.show_window),
            on_quit=lambda: self.root.after(0, self.quit_app),
            status_text_fn=self.tray_status_text,
        )
        self._set_window_icon()
        self._was_hero_visible = False
        self._safe_after(180, self._round_main_window, tag="round")
        self.root.protocol("WM_DELETE_WINDOW", self.hide_to_tray)
        self._safe_after(25, self.process_events, tag="events")
        self._safe_after(33, self.animate_waveforms, tag="waveforms")
        self._safe_after(180, self.animate_tray, tag="tray")
        self._safe_after(10_000, self.check_idle, tag="idle")
        self.request_model_load(force=True)
        if self.auto_update_var.get():
            self._safe_after(3500, self.check_updates_background, tag="update_check")

    def _safe_after(self, delay_ms: int, callback, tag: str | None = None):
        if self._stop_requested:
            return
        try:
            job_id = self.root.after(delay_ms, callback)
            if tag is not None:
                self._after_jobs[tag] = job_id
        except tk.TclError:
            pass

    def _init_overlay(self):
        """Initialize per-pixel alpha translucent glass pill overlay."""
        self.floating_overlay = FloatingOverlay(self.root, width=400, height=66)

    def _cancel_overlay_hide(self):
        if self._overlay_hide_job is not None:
            try:
                self.root.after_cancel(self._overlay_hide_job)
            except Exception:
                pass
            self._overlay_hide_job = None

    def _schedule_overlay_hide(self, delay_ms: int):
        self._cancel_overlay_hide()
        try:
            self._overlay_hide_job = self.root.after(delay_ms, self._hide_overlay)
        except tk.TclError:
            self._overlay_hide_job = None

    def preview_indicator_pill(self):
        """Display the floating indicator pill for 3.5 seconds to preview it."""
        self._show_overlay("Listening — release to finish", mode="listening")
        self._schedule_overlay_hide(3500)

    def _show_overlay(self, text, mode="listening"):
        if not self.overlay_var.get():
            return
        self._cancel_overlay_hide()
        self.overlay_mode = mode
        self.overlay_text = text
        if hasattr(self, "floating_overlay"):
            self.floating_overlay.show(
                text=text,
                state=mode,
                style=self.get_animation_style_key(),
                phase=time.monotonic() - self._anim_t0,
                rms=self.smooth_rms,
            )

    def _hide_overlay(self):
        self._cancel_overlay_hide()
        if hasattr(self, "floating_overlay"):
            self.floating_overlay.hide()

    def get_animation_style_key(self) -> str:
        val = self.animation_style_var.get().lower()
        if "bar" in val or "capsule" in val:
            return "bars"
        if "ribbon" in val:
            return "ribbon"
        return "waveform"

    def _draw_status_icon(self, color):
        if not hasattr(self, "status_dot") or not self.status_dot.winfo_exists():
            return
        self.status_dot.delete("all")
        self.status_dot.create_oval(1, 1, 14, 14, outline=color, width=1.5)
        self.status_dot.create_oval(4, 4, 11, 11, fill=color, outline="")

    @staticmethod
    def _draw_gpu_icon(canvas):
        canvas.create_rectangle(3, 4, 16, 15, outline=COLOR_TEXT_MUTED, width=1.3)
        canvas.create_rectangle(6, 7, 13, 12, outline=COLOR_WAVE_ACCENT, width=1.2)
        for x in (5, 9, 13):
            canvas.create_line(x, 2, x, 4, fill=COLOR_TEXT_MUTED, width=1)
            canvas.create_line(x, 15, x, 18, fill=COLOR_TEXT_MUTED, width=1)
        canvas.create_line(16, 9, 19, 9, fill=COLOR_TEXT_MUTED, width=1)

    def _round_main_window(self):
        """Use Windows 11 rounded native frame with dark mode titlebar."""
        if os.name != "nt":
            return
        try:
            self.root.update_idletasks()
            hwnd = self.root.winfo_id()
            corner = ctypes.c_int(2)  # DWMWCP_ROUND
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(corner), ctypes.sizeof(corner))
            dark_mode = ctypes.c_int(1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark_mode), ctypes.sizeof(dark_mode))
        except Exception:
            pass

    def label(self, parent, text="", **kwargs):
        return ctk.CTkLabel(parent, text=text, **kwargs)

    def _build_ui(self):
        # --------------------------------------------------------------------
        # Main Scrollable Container (with styled scrollbar)
        # --------------------------------------------------------------------
        self.main_scroll = ctk.CTkScrollableFrame(
            self.root,
            fg_color=COLOR_MAIN_BG,
            scrollbar_fg_color=COLOR_COMP_BG,
            scrollbar_button_color=COLOR_WAVE_SHADOW,
            scrollbar_button_hover_color=COLOR_BORDER_GLOW,
            corner_radius=0,
        )
        self.main_scroll.pack(fill="both", expand=True)
        self.main_scroll.grid_columnconfigure(0, weight=1)

        # --------------------------------------------------------------------
        # 1. Header Row
        # --------------------------------------------------------------------
        header = ctk.CTkFrame(self.main_scroll, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=26, pady=(22, 12))

        mark_path = APP_DIR / "icons" / "app_mark.png"
        if not mark_path.exists():
            mark_path = APP_DIR / "icons" / "logo_clean.png"
        if not mark_path.exists():
            mark_path = APP_DIR / "icons" / "logo.png"

        logo_loaded = False
        if mark_path.exists():
            try:
                with Image.open(mark_path) as raw_logo:
                    logo_pil = raw_logo.convert("RGBA")
                self.logo_image = ctk.CTkImage(light_image=logo_pil, dark_image=logo_pil, size=(42, 42))
                mark_label = ctk.CTkLabel(header, image=self.logo_image, text="", width=42, height=42)
                mark_label.pack(side="left")
                logo_loaded = True
            except Exception:
                logo_loaded = False

        if not logo_loaded:
            mark = ctk.CTkFrame(header, width=42, height=42, corner_radius=13, fg_color=COLOR_BORDER_GLOW)
            mark.pack(side="left")
            mark.pack_propagate(False)
            self.label(mark, "R", font=ctk.CTkFont(size=23, weight="bold"), text_color=COLOR_TEXT_MAIN).place(
                relx=0.5, rely=0.47, anchor="center"
            )

        title = ctk.CTkFrame(header, fg_color="transparent")
        title.pack(side="left", padx=12)
        self.label(title, APP_NAME, font=ctk.CTkFont(size=20, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(anchor="w")
        self.label(title, "PRIVATE, LOCAL VOICE TYPING", font=ctk.CTkFont(size=9, weight="bold"), text_color=COLOR_TEXT_MUTED).pack(
            anchor="w", pady=(2, 0)
        )

        site_button = ctk.CTkButton(
            header,
            text="rohandas.is-a.dev",
            height=28,
            corner_radius=8,
            fg_color=COLOR_BUTTON_BG,
            hover_color=COLOR_BUTTON_HOVER,
            border_width=1,
            border_color=COLOR_WAVE_SHADOW,
            text_color=COLOR_WAVE_ACCENT,
            font=ctk.CTkFont(size=11, weight="bold"),
            command=lambda: webbrowser.open("https://rohandas.is-a.dev/"),
            cursor="hand2",
        )
        site_button.pack(side="right")

        # --------------------------------------------------------------------
        # 2. Hero Card (Speech Trigger & Dynamic Visualizer)
        # --------------------------------------------------------------------
        self.update_banner = ctk.CTkFrame(
            self.main_scroll,
            fg_color=COLOR_COMP_BG,
            corner_radius=14,
            border_width=1.5,
            border_color=COLOR_BORDER_GLOW,
        )

        self.hero = ctk.CTkFrame(
            self.main_scroll,
            fg_color=COLOR_COMP_BG,
            corner_radius=22,
            border_width=1.5,
            border_color=COLOR_WAVE_SHADOW,
        )
        self.hero.grid(row=2, column=0, sticky="ew", padx=22, pady=6)
        self.hero.grid_columnconfigure(0, weight=1)

        self.visualizer_frame = ctk.CTkFrame(
            self.hero,
            width=254,
            height=60,
            corner_radius=20,
            fg_color=COLOR_HERO_BOX,
            border_width=1,
            border_color=COLOR_WAVE_SHADOW,
        )
        self.visualizer_frame.grid(row=0, column=0, pady=(17, 7))
        self.visualizer_frame.grid_propagate(False)

        self.wave_canvas = tk.Canvas(
            self.visualizer_frame,
            width=238,
            height=48,
            bg=COLOR_HERO_BOX,
            bd=0,
            highlightthickness=0,
            relief="flat",
        )
        self.wave_canvas.place(relx=0.5, rely=0.5, anchor="center")
        self.wave_canvas_img_ref = None
        self._update_hero_visualizer()

        self.label(self.hero, "HOLD TO SPEAK", font=ctk.CTkFont(size=10, weight="bold"), text_color=COLOR_TEXT_MUTED).grid(
            row=1, column=0
        )
        self.label(self.hero, "Release to transcribe", font=ctk.CTkFont(size=18, weight="bold"), text_color=COLOR_TEXT_MAIN).grid(
            row=2, column=0, pady=(4, 3)
        )

        self._shortcut_font = ctk.CTkFont(size=12, weight="bold")
        self.shortcut_pill = ctk.CTkButton(
            self.hero,
            text="",
            height=34,
            width=148,
            corner_radius=10,
            fg_color=COLOR_BUTTON_BG,
            hover_color=COLOR_BUTTON_HOVER,
            border_width=1,
            border_color=COLOR_WAVE_SHADOW,
            text_color=COLOR_WAVE_ACCENT,
            font=self._shortcut_font,
            command=self.capture_hotkey,
            cursor="hand2",
        )
        self.shortcut_pill.grid(row=3, column=0, pady=(10, 4))
        self._update_shortcut_pill()

        self.label(
            self.hero,
            "Click pill to change shortcut",
            font=ctk.CTkFont(size=10),
            text_color=COLOR_TEXT_MUTED,
        ).grid(row=4, column=0, pady=(0, 14))

        # --------------------------------------------------------------------
        # 3. Status Row (responsive wraplength for long messages)
        # --------------------------------------------------------------------
        status_row = ctk.CTkFrame(self.main_scroll, fg_color="transparent")
        status_row.grid(row=3, column=0, sticky="ew", padx=26, pady=(10, 4))
        status_row.grid_columnconfigure(1, weight=1)

        self.status_dot = tk.Canvas(status_row, width=15, height=15, bg=COLOR_MAIN_BG, bd=0, highlightthickness=0)
        self.status_dot.grid(row=0, column=0, sticky="nw", padx=(0, 8), pady=(2, 0))
        self._draw_status_icon("#F59E0B")

        self.status_label = self.label(
            status_row,
            textvariable=self.status_var,
            text_color=COLOR_TEXT_MAIN,
            font=ctk.CTkFont(size=12),
            justify="left",
            anchor="w",
            wraplength=390,
        )
        self.status_label.grid(row=0, column=1, sticky="ew")
        status_row.bind(
            "<Configure>",
            lambda e: self.status_label.configure(wraplength=max(180, e.width - 30)),
        )

        # --------------------------------------------------------------------
        # 4. Transcript Box
        # --------------------------------------------------------------------
        transcript_card = ctk.CTkFrame(
            self.main_scroll,
            fg_color=COLOR_COMP_BG,
            corner_radius=16,
            border_width=1,
            border_color=COLOR_WAVE_SHADOW,
        )
        transcript_card.grid(row=4, column=0, sticky="ew", padx=22, pady=(4, 6))
        transcript_card.grid_columnconfigure(0, weight=1)

        transcript_hdr = ctk.CTkFrame(transcript_card, fg_color="transparent")
        transcript_hdr.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 2))
        self.label(
            transcript_hdr,
            "LATEST TRANSCRIPT",
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color=COLOR_TEXT_MUTED,
        ).pack(side="left")

        self.copy_button = ctk.CTkButton(
            transcript_hdr,
            text="Copy",
            width=56,
            height=22,
            corner_radius=6,
            fg_color=COLOR_BUTTON_BG,
            hover_color=COLOR_BUTTON_HOVER,
            border_width=1,
            border_color=COLOR_WAVE_SHADOW,
            text_color=COLOR_TEXT_MUTED,
            font=ctk.CTkFont(size=10, weight="bold"),
            command=self.copy_transcript,
            cursor="hand2",
        )
        self.copy_button.pack(side="right")

        self.transcript = ctk.CTkTextbox(
            transcript_card,
            height=96,
            corner_radius=10,
            fg_color=COLOR_HERO_BOX,
            border_width=0,
            text_color=COLOR_TEXT_MAIN,
            font=ctk.CTkFont(size=13),
            wrap="word",
        )
        self.transcript.grid(row=1, column=0, sticky="ew", padx=12, pady=(4, 12))
        self.transcript.insert("1.0", "Your transcription will appear here…")
        self.transcript.configure(state="disabled")

        # --------------------------------------------------------------------
        # 5. Preferences Card
        # --------------------------------------------------------------------
        settings = ctk.CTkFrame(
            self.main_scroll,
            fg_color=COLOR_COMP_BG,
            corner_radius=18,
            border_width=1,
            border_color=COLOR_WAVE_SHADOW,
        )
        settings.grid(row=5, column=0, sticky="ew", padx=22, pady=(8, 8))
        settings.grid_columnconfigure(1, weight=1)

        self.label(settings, "PREFERENCES", font=ctk.CTkFont(size=10, weight="bold"), text_color=COLOR_TEXT_MUTED).grid(
            row=0, column=0, columnspan=2, sticky="w", padx=16, pady=(12, 4)
        )

        # Model row
        self.label(settings, "Model", text_color=COLOR_TEXT_MAIN, font=ctk.CTkFont(size=12)).grid(
            row=1, column=0, sticky="w", padx=16, pady=6
        )
        self.model_menu = ctk.CTkOptionMenu(
            settings,
            variable=self.model_var,
            values=["tiny", "base", "small", "medium", "large-v3-turbo", "large-v3"],
            width=140,
            height=30,
            fg_color=COLOR_BUTTON_BG,
            button_color=COLOR_WAVE_SHADOW,
            button_hover_color=COLOR_BORDER_GLOW,
            text_color=COLOR_TEXT_MAIN,
            command=self.on_model_selected,
        )
        self.model_menu.grid(row=1, column=1, sticky="e", padx=16, pady=6)

        # Animation Style Setting
        self.label(settings, "Animation Style", text_color=COLOR_TEXT_MAIN, font=ctk.CTkFont(size=12)).grid(
            row=2, column=0, sticky="w", padx=16, pady=6
        )
        self.anim_style_menu = ctk.CTkOptionMenu(
            settings,
            variable=self.animation_style_var,
            values=ANIMATION_STYLES,
            width=180,
            height=30,
            fg_color=COLOR_BUTTON_BG,
            button_color=COLOR_WAVE_SHADOW,
            button_hover_color=COLOR_BORDER_GLOW,
            text_color=COLOR_TEXT_MAIN,
            command=self.on_animation_style_selected,
        )
        self.anim_style_menu.grid(row=2, column=1, sticky="e", padx=16, pady=6)

        # Language row
        self.label(settings, "Language", text_color=COLOR_TEXT_MAIN, font=ctk.CTkFont(size=12)).grid(
            row=3, column=0, sticky="w", padx=16, pady=6
        )
        self.label(settings, "Auto · English + Hindi", text_color=COLOR_WAVE_ACCENT, font=ctk.CTkFont(size=12, weight="bold")).grid(
            row=3, column=1, sticky="e", padx=16, pady=6
        )

        # Switches
        ctk.CTkSwitch(
            settings,
            text="Paste into the active app",
            variable=self.paste_var,
            command=self.save_settings,
            progress_color=COLOR_BORDER_GLOW,
            button_color=COLOR_TEXT_MAIN,
            button_hover_color=COLOR_WAVE_ACCENT,
            text_color=COLOR_TEXT_MAIN,
            font=ctk.CTkFont(size=12),
        ).grid(row=4, column=0, columnspan=2, sticky="w", padx=16, pady=(6, 9))

        ctk.CTkSwitch(
            settings,
            text="Release model memory after 5 minutes idle",
            variable=self.idle_unload_var,
            command=self.save_settings,
            progress_color=COLOR_BORDER_GLOW,
            button_color=COLOR_TEXT_MAIN,
            button_hover_color=COLOR_WAVE_ACCENT,
            text_color=COLOR_TEXT_MAIN,
            font=ctk.CTkFont(size=12),
        ).grid(row=5, column=0, columnspan=2, sticky="w", padx=16, pady=(0, 9))

        overlay_row = ctk.CTkFrame(settings, fg_color="transparent")
        overlay_row.grid(row=6, column=0, columnspan=2, sticky="ew", padx=16, pady=(0, 12))
        overlay_row.grid_columnconfigure(0, weight=1)

        ctk.CTkSwitch(
            overlay_row,
            text="Show floating indicator pill when speaking",
            variable=self.overlay_var,
            command=self.save_settings,
            progress_color=COLOR_BORDER_GLOW,
            button_color=COLOR_TEXT_MAIN,
            button_hover_color=COLOR_WAVE_ACCENT,
            text_color=COLOR_TEXT_MAIN,
            font=ctk.CTkFont(size=12),
        ).pack(side="left")

        ctk.CTkButton(
            overlay_row,
            text="Preview Pill",
            width=90,
            height=28,
            corner_radius=8,
            fg_color=COLOR_BUTTON_BG,
            hover_color=COLOR_BUTTON_HOVER,
            border_width=1,
            border_color=COLOR_WAVE_SHADOW,
            text_color=COLOR_WAVE_ACCENT,
            font=ctk.CTkFont(size=11, weight="bold"),
            command=self.preview_indicator_pill,
        ).pack(side="right")

        ctk.CTkSwitch(
            settings,
            text="Automatically check for updates on startup",
            variable=self.auto_update_var,
            command=self.save_settings,
            progress_color=COLOR_BORDER_GLOW,
            button_color=COLOR_TEXT_MAIN,
            button_hover_color=COLOR_WAVE_ACCENT,
            text_color=COLOR_TEXT_MAIN,
            font=ctk.CTkFont(size=12),
        ).grid(row=7, column=0, columnspan=2, sticky="w", padx=16, pady=(0, 9))

        update_row = ctk.CTkFrame(settings, fg_color="transparent")
        update_row.grid(row=8, column=0, columnspan=2, sticky="ew", padx=16, pady=(0, 12))
        update_row.grid_columnconfigure(0, weight=1)

        self.update_status_label = self.label(
            update_row,
            textvariable=self.update_status_var,
            text_color=COLOR_TEXT_MUTED,
            font=ctk.CTkFont(size=11),
        )
        self.update_status_label.pack(side="left")

        self.check_update_btn = ctk.CTkButton(
            update_row,
            text="Check for updates",
            width=125,
            height=28,
            corner_radius=8,
            fg_color=COLOR_BUTTON_BG,
            hover_color=COLOR_BUTTON_HOVER,
            border_width=1,
            border_color=COLOR_WAVE_SHADOW,
            text_color=COLOR_TEXT_MAIN,
            font=ctk.CTkFont(size=11),
            command=self.manual_check_update,
        )
        self.check_update_btn.pack(side="right")

        # --------------------------------------------------------------------
        # 6. Footer & Credits Row
        # --------------------------------------------------------------------
        footer = ctk.CTkFrame(self.main_scroll, fg_color="transparent")
        footer.grid(row=6, column=0, sticky="ew", padx=26, pady=(6, 16))

        gpu_mark = tk.Canvas(footer, width=20, height=20, bg=COLOR_MAIN_BG, bd=0, highlightthickness=0)
        gpu_mark.pack(side="left", padx=(0, 7))
        self._draw_gpu_icon(gpu_mark)

        self.backend_footer_label = self.label(
            footer,
            "NVIDIA CUDA / CPU · Created by Rohan Das",
            text_color=COLOR_TEXT_MUTED,
            font=ctk.CTkFont(size=11),
        )
        self.backend_footer_label.pack(side="left")

        self.reload_button = ctk.CTkButton(
            footer,
            text="Reload model",
            width=105,
            height=30,
            corner_radius=9,
            fg_color=COLOR_BUTTON_BG,
            hover_color=COLOR_BUTTON_HOVER,
            border_width=1,
            border_color=COLOR_WAVE_SHADOW,
            text_color=COLOR_TEXT_MAIN,
            font=ctk.CTkFont(size=11),
            command=self.reload_model,
            cursor="hand2",
        )
        self.reload_button.pack(side="right")

    def copy_transcript(self):
        """Copy the latest transcribed text to clipboard."""
        if not self.last_transcript:
            return
        try:
            pyperclip.copy(self.last_transcript)
            self.copy_button.configure(text="Copied", text_color="#10B981")
            self._safe_after(1200, lambda: self.copy_button.configure(text="Copy", text_color=COLOR_TEXT_MUTED))
        except Exception:
            pass

    def _update_hero_visualizer(self):
        """Update hero visualizer on wave_canvas."""
        if not hasattr(self, "wave_canvas") or not self.wave_canvas.winfo_exists():
            return
        style_key = self.get_animation_style_key()
        phase = time.monotonic() - self._anim_t0
        img = render_hero_visualizer_image(
            238, 48, style_key, self.runtime_state, phase, self.smooth_rms
        )
        photo = ImageTk.PhotoImage(img)
        self.wave_canvas_img_ref = photo
        self.wave_canvas.delete("all")
        self.wave_canvas.create_image(119, 24, image=photo)
        self._hero_dirty = False

    def on_animation_style_selected(self, _choice=None):
        self.save_settings()
        self._hero_dirty = True
        self._update_hero_visualizer()
        if hasattr(self, "floating_overlay") and self.floating_overlay.is_visible():
            self.floating_overlay.update_frame(
                self.overlay_text,
                self.overlay_mode,
                self.get_animation_style_key(),
                time.monotonic() - self._anim_t0,
                self.smooth_rms,
            )

    def _set_window_icon(self):
        """Set high-resolution window and taskbar icons."""
        ico_path = APP_DIR / "icons" / "app.ico"
        png_path = APP_DIR / "icons" / "logo_clean.png"
        if not png_path.exists():
            png_path = APP_DIR / "icons" / "logo.png"

        try:
            if png_path.exists():
                with Image.open(png_path) as raw_icon:
                    img = raw_icon.convert("RGBA").resize((64, 64), Image.Resampling.LANCZOS)
                self.window_icon = ImageTk.PhotoImage(img)
                self.root.iconphoto(True, self.window_icon)
            else:
                buffer = io.BytesIO()
                self.tray_controller.make_icon_image("ready", 0).save(buffer, format="PNG")
                encoded = base64.b64encode(buffer.getvalue())
                self.window_icon = tk.PhotoImage(data=encoded)
                self.root.iconphoto(True, self.window_icon)
        except Exception:
            pass

        if ico_path.exists():
            try:
                self.root.iconbitmap(str(ico_path))
            except Exception:
                pass

        self._apply_win32_icon()
        self._safe_after(80, self._apply_win32_icon, tag="win32_icon")

    def _apply_win32_icon(self):
        if os.name != "nt":
            return
        ico_path = APP_DIR / "icons" / "app.ico"
        if not ico_path.exists():
            return
        try:
            self.root.update_idletasks()
            hwnd = self.root.winfo_id()
            IMAGE_ICON = 1
            LR_LOADFROMFILE = 0x00000010
            WM_SETICON = 0x0080
            ICON_SMALL = 0
            ICON_BIG = 1

            hicon_small = ctypes.windll.user32.LoadImageW(
                None, str(ico_path), IMAGE_ICON, 16, 16, LR_LOADFROMFILE
            )
            hicon_big = ctypes.windll.user32.LoadImageW(
                None, str(ico_path), IMAGE_ICON, 32, 32, LR_LOADFROMFILE
            )
            if hicon_small:
                ctypes.windll.user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, hicon_small)
            if hicon_big:
                ctypes.windll.user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, hicon_big)
        except Exception:
            pass

    def tray_status_text(self):
        dev = self.worker.get_device_used() if hasattr(self, "worker") else None
        dev_name = "CPU" if dev == "cpu" else "GPU"
        return {
            "ready": f"Ready · {dev_name} active",
            "listening": "Listening… (Recording)",
            "transcribing": f"Transcribing on {dev_name}…",
            "loading": "Loading speech model…",
            "sleeping": "Sleeping · model memory released",
            "error": "Model error",
        }.get(self.runtime_state, APP_NAME)

    def set_runtime_state(self, state):
        self.runtime_state = state
        self.anim_frame = 0
        self._hero_dirty = True
        if state == "listening":
            self.hero.configure(border_color=COLOR_BORDER_GLOW)
        elif state == "transcribing":
            self.hero.configure(border_color=COLOR_WAVE_ACCENT)
        else:
            self.hero.configure(border_color=COLOR_WAVE_SHADOW)

        self._update_hero_visualizer()
        if hasattr(self, "tray_controller"):
            self.tray_controller.set_state(state)

    def animate_tray(self):
        try:
            if hasattr(self, "tray_controller"):
                self.tray_controller.animate_step(self.runtime_state, self.anim_frame)
        except Exception:
            pass
        finally:
            self._safe_after(180, self.animate_tray, tag="tray")

    def animate_waveforms(self):
        delay = 150
        try:
            self.anim_frame += 1
            target_rms = self.latest_rms if self.recording else 0.0
            alpha = 0.28 if target_rms > self.smooth_rms else 0.14
            self.smooth_rms += (target_rms - self.smooth_rms) * alpha

            phase = time.monotonic() - self._anim_t0
            try:
                hero_visible = bool(self.root.winfo_viewable()) and self.root.state() != "iconic"
            except Exception:
                hero_visible = False
            overlay_visible = hasattr(self, "floating_overlay") and self.floating_overlay.is_visible()

            is_idle_state = (
                self.runtime_state in ("ready", "sleeping", "error")
                and not self.recording
                and self.smooth_rms < 0.005
            )

            if hero_visible and not self._was_hero_visible:
                self._hero_dirty = True
            self._was_hero_visible = hero_visible

            if hero_visible and (not is_idle_state or self._hero_dirty):
                self._update_hero_visualizer()
            if overlay_visible:
                self.floating_overlay.update_frame(
                    self.overlay_text,
                    self.overlay_mode,
                    self.get_animation_style_key(),
                    phase,
                    self.smooth_rms,
                )

            if overlay_visible or (hero_visible and not is_idle_state):
                delay = 33  # Capped at 30 FPS
            else:
                delay = 150
        except Exception:
            delay = 150
        finally:
            self._safe_after(delay, self.animate_waveforms, tag="waveforms")

    def show_window(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        self._hero_dirty = True
        self._update_hero_visualizer()

    def hide_to_tray(self):
        self.root.withdraw()

    def on_model_selected(self, model_name):
        self.selected_model = model_name
        self.worker.set_desired_model(model_name)
        self.save_settings()
        if self.worker.has_model():
            self.set_status(f"Selected {model_name} · click Reload model to switch", COLOR_WAVE_ACCENT)

    def check_idle(self):
        """Release model memory after 5 minutes of inactivity and keep background threads healthy."""
        try:
            if (
                self.idle_unload_var.get()
                and self.worker.has_model()
                and not self.recording
                and not self.worker.is_busy()
                and (time.monotonic() - self.last_activity) >= IDLE_UNLOAD_SECONDS
            ):
                self.worker.request_unload()

            self.poller.ensure_alive()
            self.worker.ensure_alive()
        except Exception:
            pass
        finally:
            self._safe_after(10_000, self.check_idle, tag="idle")

    def shortcut_text(self):
        return " + ".join(nice_key(key) for key in sorted(self.hotkey)) or "Set shortcut"

    def _update_shortcut_pill(self, override_text: str | None = None):
        if not hasattr(self, "shortcut_pill"):
            return
        text = override_text if override_text is not None else self.shortcut_text()
        try:
            measured_w = self._shortcut_font.measure(text)
        except Exception:
            measured_w = len(text) * 8
        max_pill_w = 380
        target_w = max(148, min(max_pill_w, measured_w + 34))
        if measured_w + 34 > max_pill_w:
            while len(text) > 4:
                try:
                    if self._shortcut_font.measure(text + "…") + 34 <= max_pill_w:
                        text = text + "…"
                        break
                except Exception:
                    break
                text = text[:-1].rstrip()
        self.shortcut_pill.configure(text=text, width=target_w)

    def capture_hotkey(self):
        self.set_status("Press the shortcut keys together, then release · Esc cancels", COLOR_WAVE_HIGHLIGHT)
        self._update_shortcut_pill("Listening…")
        self.shortcut_pill.configure(state="disabled")
        self.poller.begin_capture()

    def start_recording(self):
        """Trigger voice capture immediately from the background hotkey poller."""
        if self.recording:
            return
        self.recording = True
        self.last_activity = time.monotonic()
        is_waking = not self.worker.is_ready()
        self.was_sleeping = is_waking
        with self._audio_lock:
            self.audio_parts = []
        self.events.put(("recording", is_waking))

        if not self.worker.is_ready():
            self.worker.request_load(self.selected_model, force=False, quiet_status=True)
        try:
            stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=self.audio_callback)
            stream.start()
            with self._audio_lock:
                self.stream = stream
        except Exception as exc:
            self.recording = False
            self.events.put(("status", f"Microphone unavailable: {exc}", "#ED8B83"))

    def stop_recording(self):
        """Stop voice capture, assemble audio, and enqueue FIFO transcription."""
        if not self.recording:
            return
        self.recording = False
        self.last_activity = time.monotonic()
        with self._audio_lock:
            stream = self.stream
            self.stream = None
            parts = list(self.audio_parts)
            self.audio_parts = []
        try:
            if stream is not None:
                stream.stop()
                stream.close()
        except Exception:
            pass

        audio = np.concatenate(parts).reshape(-1) if parts else np.array([], dtype=np.float32)
        was_waking = self.was_sleeping or not self.worker.is_ready()

        if len(audio) < SAMPLE_RATE // 4:
            if was_waking:
                self.events.put(("status", "Waking speech model…", COLOR_WAVE_ACCENT))
                self.events.put(("overlay_status", ("Waking model…", "waking")))
                self.events.put(("state", "loading"))
                self.worker.request_load(self.selected_model, force=False, quiet_status=True)
            else:
                self.events.put(("status", "That was too short — hold and speak", "#F59E0B"))
                self.events.put(("hide_overlay", None))
        else:
            queued_ahead = self.worker.enqueue_transcription(audio, self.selected_model)
            if not self.worker.is_ready():
                self.events.put(("status", "Waking model · will transcribe on ready…", COLOR_WAVE_ACCENT))
                self.events.put(("overlay_status", ("Waking — will transcribe…", "transcribing")))
                self.events.put(("state", "transcribing"))
            elif queued_ahead > 0:
                self.events.put(("status", "Recording queued; finishing current phrase…", COLOR_WAVE_ACCENT))
                self.events.put(("overlay_status", ("Transcribing…", "transcribing")))
                self.events.put(("state", "transcribing"))
            else:
                self.events.put(("overlay_status", ("Transcribing…", "transcribing")))
                self.events.put(("state", "transcribing"))

    def audio_callback(self, indata, frames, timing, status):
        if self.recording:
            with self._audio_lock:
                if self.recording:
                    self.audio_parts.append(indata.copy())
            block_rms = float(np.sqrt(np.mean(np.square(indata, dtype=np.float32))))
            self.latest_rms = max(min(1.0, block_rms * 18.0), self.latest_rms * 0.78)

    def request_model_load(self, force: bool = False):
        self.worker.request_load(self.selected_model, force=force, quiet_status=self.recording)

    def reload_model(self, _value=None):
        self.save_settings()
        self.reload_button.configure(state="disabled")
        self.worker.request_load(self.selected_model, force=True)

    def paste_text(self, text: str):
        """Copy and paste text into the active app off the UI thread, preserving clipboard safely."""
        if not self.paste_var.get() or not text:
            return

        def _paste_worker():
            with self._paste_lock:
                if os.name == "nt" and is_foreground_blocked_by_uipi():
                    try:
                        pyperclip.copy(text)
                        self.events.put(("paste_status", "Copied — cannot auto-paste into admin window (UIPI)", "#F59E0B"))
                    except Exception as exc:
                        self.events.put(("paste_status", f"Copy failed: {exc}", "#ED8B83"))
                    return

                prev_text: str | None = None
                seq_after_copy = 0
                try:
                    if os.name == "nt" and ctypes.windll.user32.IsClipboardFormatAvailable(13):
                        prev_text = pyperclip.paste()
                    pyperclip.copy(text)
                    if os.name == "nt":
                        seq_after_copy = ctypes.windll.user32.GetClipboardSequenceNumber()
                except Exception as exc:
                    self.events.put(("paste_status", f"Copied, but paste failed: {exc}", "#ED8B83"))
                    return

                time.sleep(0.08)

                # Wait briefly if user is just lifting non-Ctrl modifiers, but never inject key-ups
                deadline = time.monotonic() + 0.25
                while time.monotonic() < deadline:
                    if self.recording:
                        break
                    non_ctrl_down = any(is_key_down(k) for k in ("alt", "shift", "win"))
                    if not non_ctrl_down:
                        break
                    time.sleep(0.02)

                if self.recording or any(is_key_down(k) for k in ("alt", "shift", "win")):
                    # Leave transcript on clipboard without canceling recording or sending Ctrl+Alt/Shift+V
                    self.events.put(("paste_status", "Copied to clipboard (paste with Ctrl+V)", "#F59E0B"))
                    return

                pasted = False
                try:
                    self.poller.suppress_shortcut = True
                    pasted = send_ctrl_v_via_sendinput()
                    time.sleep(0.04)
                except Exception as exc:
                    self.events.put(("paste_status", f"Copied, but paste failed: {exc}", "#ED8B83"))
                    return
                finally:
                    self.poller.suppress_shortcut = False

                if not pasted:
                    self.events.put(("paste_status", "Copied — paste manually (window blocked SendInput)", "#F59E0B"))
                    return

                # Restore previous clipboard text after target app finishes reading Ctrl+V
                if prev_text is not None:
                    time.sleep(0.30)
                    try:
                        if os.name != "nt" or ctypes.windll.user32.GetClipboardSequenceNumber() == seq_after_copy:
                            pyperclip.copy(prev_text)
                    except Exception:
                        pass

        threading.Thread(target=_paste_worker, daemon=True).start()

    def save_settings(self, _value=None):
        self.settings.update(
            hotkey=sorted(self.hotkey),
            model=self.model_var.get(),
            animation_style=self.animation_style_var.get(),
            paste=self.paste_var.get(),
            idle_unload=self.idle_unload_var.get(),
            show_overlay=self.overlay_var.get(),
            auto_update=self.auto_update_var.get(),
        )
        try:
            CONFIG_PATH.write_text(json.dumps(self.settings, indent=2), encoding="utf-8")
        except OSError:
            pass

    def set_status(self, text, color):
        self.status_var.set(text)
        self._draw_status_icon(color)

    def process_events(self):
        try:
            if self._instance_guard is not None and self._instance_guard.poll_wake_requested():
                self.show_window()

            while not self.events.empty():
                item = self.events.get_nowait()
                kind = item[0]
                payload = item[1] if len(item) > 1 else None
                extra = item[2:] if len(item) > 2 else ()

                if kind == "status":
                    color = extra[0] if extra else COLOR_TEXT_MUTED
                    self.set_status(payload, color)
                    low = str(payload).lower()
                    if "too short" in low:
                        if self.worker.has_model():
                            self.set_runtime_state("ready")
                        self._hide_overlay()
                    elif "microphone unavailable" in low:
                        self.set_runtime_state("ready" if self.worker.has_model() else "error")
                        self._hide_overlay()
                elif kind == "paste_status":
                    msg = payload
                    color = extra[0] if extra else "#F59E0B"
                    if not self.recording:
                        self.set_status(msg, color)
                elif kind == "state":
                    self.set_runtime_state(payload)
                elif kind == "recording":
                    is_waking = payload
                    if is_waking:
                        self.set_status("Listening… (Waking model in background)", COLOR_WAVE_HIGHLIGHT)
                        self._show_overlay("Waking model — listening…", mode="waking")
                    else:
                        self.set_status("Listening… release to finish", COLOR_WAVE_HIGHLIGHT)
                        self._show_overlay("Listening — release to finish", mode="listening")
                    self.set_runtime_state("listening")
                elif kind == "model":
                    model_name, device, fallback_reason = payload
                    self.was_sleeping = False
                    self.last_activity = time.monotonic()
                    dev_label = "CPU (int8)" if device == "cpu" else "NVIDIA GPU"
                    if hasattr(self, "backend_footer_label"):
                        self.backend_footer_label.configure(
                            text=f"{'CPU Mode (int8)' if device == 'cpu' else 'NVIDIA CUDA'} · Created by Rohan Das"
                        )
                    if self.recording:
                        self.set_runtime_state("listening")
                        self.set_status("Listening… release to finish", COLOR_WAVE_HIGHLIGHT)
                    elif not self.worker.is_busy():
                        self.set_runtime_state("ready")
                        if fallback_reason:
                            self.set_status(f"Ready · {model_name} on CPU (CUDA unavailable)", "#10B981")
                        else:
                            self.set_status(f"Ready · {model_name} on {dev_label}", "#10B981")
                        if hasattr(self, "floating_overlay") and self.floating_overlay.is_visible():
                            self._show_overlay(f"Ready · {dev_label}", mode="done")
                            self._schedule_overlay_hide(1400)
                    self.reload_button.configure(state="normal")
                elif kind == "model_error":
                    self.set_status(f"Model unavailable: {payload}", "#ED8B83")
                    self.set_runtime_state("error")
                    self.reload_button.configure(state="normal")
                    self._hide_overlay()
                elif kind == "transcription_error":
                    err_msg = payload
                    remaining = extra[0] if extra else 0
                    self.set_status(f"Transcription error: {err_msg}", "#ED8B83")
                    if remaining == 0 and not self.recording:
                        self.set_runtime_state("error")
                        self._hide_overlay()
                    self.reload_button.configure(state="normal")
                elif kind == "unloaded":
                    self.was_sleeping = False
                    self.set_status("Sleeping · model memory released", COLOR_TEXT_MUTED)
                    self.set_runtime_state("sleeping")
                elif kind == "overlay_status":
                    text, mode = payload
                    self._show_overlay(text, mode=mode)
                elif kind == "hide_overlay":
                    self._hide_overlay()
                elif kind == "hotkey":
                    self.hotkey = payload
                    self.poller.set_hotkey(self.hotkey)
                    self._update_shortcut_pill()
                    self.shortcut_pill.configure(state="normal")
                    self.save_settings()
                    self.set_status("Shortcut updated", "#10B981")
                elif kind == "hotkey_cancelled":
                    self._update_shortcut_pill()
                    self.shortcut_pill.configure(state="normal")
                    self.set_status("Shortcut change cancelled", COLOR_TEXT_MUTED)
                elif kind == "result":
                    result, detected, device, remaining = payload
                    self.last_activity = time.monotonic()
                    dev_name = "CPU" if device == "cpu" else "GPU"
                    if result:
                        self.last_transcript = result
                        self.transcript.configure(state="normal")
                        self.transcript.delete("1.0", "end")
                        self.transcript.insert("1.0", result)
                        self.transcript.configure(state="disabled")
                        if self.recording:
                            self.set_status("Listening… release to finish", COLOR_WAVE_HIGHLIGHT)
                            self.set_runtime_state("listening")
                        elif remaining > 0:
                            self.set_status("Transcribing next phrase…", COLOR_WAVE_ACCENT)
                            self.set_runtime_state("transcribing")
                        else:
                            self.set_status(f"{detected} detected · {dev_name} · Ready", "#10B981")
                            self.set_runtime_state("ready")
                            self._show_overlay("Done", mode="done")
                            self._schedule_overlay_hide(650)
                        if self.paste_var.get():
                            self._safe_after(120, lambda r=result: self.paste_text(r))
                    else:
                        if not self.recording and remaining == 0:
                            self.set_status("No speech detected — try again", "#F59E0B")
                            self.set_runtime_state("ready")
                            self._hide_overlay()
                elif kind == "update_available":
                    info, _msg = payload, extra[0] if extra else ""
                    self.update_info = info
                    remote_commit = info.get("remote_commit", "")
                    self.update_status_var.set(f"Update available: {remote_commit}" if remote_commit else "Update available")
                    self.show_update_banner(
                        f"New version available ({remote_commit})" if remote_commit else "New version available",
                        "Update Now",
                        lambda i=info: self.install_update_async(i),
                    )
                elif kind == "manual_update_result":
                    has_update, info, msg = payload, extra[0] if extra else None, extra[1] if len(extra) > 1 else ""
                    self.update_in_progress = False
                    self.check_update_btn.configure(state="normal")
                    if has_update and info:
                        self.update_info = info
                        self.update_status_var.set(f"Update: {info.get('remote_commit', '')}")
                        self.show_update_banner(
                            f"New version available ({info.get('remote_commit', '')})",
                            "Update Now",
                            lambda i=info: self.install_update_async(i),
                        )
                    else:
                        self.update_status_var.set(msg)
                elif kind == "update_applied":
                    success, msg = payload, extra[0] if extra else ""
                    self.update_in_progress = False
                    self.check_update_btn.configure(state="normal")
                    if success:
                        self.update_status_var.set("Update installed · restart needed")
                        self.show_update_banner(
                            "Update installed! Restart to apply.",
                            "Restart Now",
                            self.restart_app,
                        )
                    else:
                        self.update_status_var.set("Update failed")
                        self.set_status(f"Update failed: {msg}", "#EF4444")
        except Exception:
            pass
        finally:
            self._safe_after(25, self.process_events, tag="events")

    def show_update_banner(self, message: str, button_text: str, button_action):
        """Display a responsive update banner above the Hero card."""
        if not hasattr(self, "update_banner"):
            return
        for child in self.update_banner.winfo_children():
            child.destroy()

        self.update_banner.grid(row=1, column=0, sticky="ew", padx=22, pady=(4, 6))

        inner = ctk.CTkFrame(self.update_banner, fg_color="transparent")
        inner.pack(fill="x", padx=14, pady=10)

        action_btn = ctk.CTkButton(
            inner,
            text=button_text,
            width=110,
            height=28,
            corner_radius=8,
            fg_color=COLOR_BORDER_GLOW,
            hover_color=COLOR_WAVE_HIGHLIGHT,
            text_color=COLOR_TEXT_MAIN,
            font=ctk.CTkFont(size=11, weight="bold"),
            command=button_action,
        )
        action_btn.pack(side="right", padx=(10, 0))

        lbl = self.label(
            inner,
            message,
            text_color=COLOR_TEXT_MAIN,
            font=ctk.CTkFont(size=12, weight="bold"),
            justify="left",
            anchor="w",
            wraplength=260,
        )
        lbl.pack(side="left", fill="x", expand=True)
        inner.bind(
            "<Configure>",
            lambda e: lbl.configure(wraplength=max(140, e.width - 130)),
        )

    def hide_update_banner(self):
        """Hide the update banner."""
        if hasattr(self, "update_banner"):
            self.update_banner.grid_forget()

    def check_updates_background(self):
        """Silently check for updates in a background thread without auto-installing."""
        def _worker():
            try:
                has_update, info, msg = updater.check_for_updates()
                if has_update:
                    self.events.put(("update_available", info, msg))
            except Exception:
                pass
        threading.Thread(target=_worker, daemon=True).start()

    def manual_check_update(self):
        """Trigger manual update check from Preferences."""
        if self.update_in_progress:
            return
        self.update_in_progress = True
        self.update_status_var.set("Checking for updates…")
        self.check_update_btn.configure(state="disabled")

        def _worker():
            try:
                has_update, info, msg = updater.check_for_updates()
                self.events.put(("manual_update_result", has_update, info, msg))
            except Exception as e:
                self.events.put(("manual_update_result", False, None, f"Error: {e}"))
        threading.Thread(target=_worker, daemon=True).start()

    def install_update_async(self, info):
        """Download and install update in background thread."""
        if self.update_in_progress:
            return
        self.update_in_progress = True
        self.update_status_var.set("Downloading update…")

        def _worker():
            try:
                success, msg = updater.apply_update(info)
                self.events.put(("update_applied", success, msg))
            except Exception as e:
                self.events.put(("update_applied", False, str(e)))
        threading.Thread(target=_worker, daemon=True).start()

    def restart_app(self):
        """Cleanly restart Rorishper."""
        updater.restart_application(on_before_quit=self.quit_app)

    def quit_app(self):
        self._stop_requested = True
        self._cancel_overlay_hide()
        for job_id in list(self._after_jobs.values()):
            if job_id:
                try:
                    self.root.after_cancel(job_id)
                except Exception:
                    pass
        self._after_jobs.clear()
        self.save_settings()
        if hasattr(self, "poller"):
            self.poller.stop()
        if hasattr(self, "worker"):
            self.worker.stop()
        self._hide_overlay()
        if hasattr(self, "floating_overlay"):
            self.floating_overlay.destroy()
        if hasattr(self, "tray_controller"):
            self.tray_controller.stop()
        if self._instance_guard is not None:
            self._instance_guard.release()
        try:
            self.root.destroy()
        except Exception:
            pass


if __name__ == "__main__":
    guard = SingleInstanceGuard()
    if not guard.acquire():
        sys.exit(0)
    try:
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        root = ctk.CTk()
        RorishperFlow(root, instance_guard=guard)
        root.mainloop()
    finally:
        guard.release()
