"""Rorishper: local push-to-talk voice typing for Windows."""

from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import gc
import io
import json
import math
import os
from pathlib import Path
import queue
import sysconfig
import threading
import time
import tkinter as tk
import webbrowser

import customtkinter as ctk
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageTk
import pystray
import sounddevice as sd
from pynput import keyboard
import updater

APP_DIR = Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "settings.json"
SAMPLE_RATE = 16_000
APP_NAME = "Rorishper"
IDLE_UNLOAD_SECONDS = 5 * 60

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


def load_settings():
    try:
        saved = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        settings = {**DEFAULTS, **saved}
        if settings.get("model") == "small":
            settings["model"] = "large-v3-turbo"
        if isinstance(settings["hotkey"], str):
            old = settings["hotkey"].lower()
            if "ctrl" in old:
                settings["hotkey"] = ["ctrl"]
            elif old.startswith("key."):
                settings["hotkey"] = [old]
            else:
                settings["hotkey"] = [old.strip("'")]
        if settings.get("animation_style") not in ANIMATION_STYLES:
            settings["animation_style"] = "Waveform (Audio-style)"
        return settings
    except (OSError, json.JSONDecodeError):
        return DEFAULTS.copy()


def nice_key(token):
    labels = {"ctrl": "Ctrl", "shift": "Shift", "alt": "Alt", "win": "Win", "space": "Space"}
    if token in labels:
        return labels[token]
    if token.startswith("Key."):
        return token[4:].replace("_l", " Left").replace("_r", " Right").title()
    return token.strip("'").upper()


# Direct hardware virtual-key mapping for Windows GetAsyncKeyState.
VK_MAP = {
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
}
for i in range(1, 25):
    VK_MAP[f"f{i}"] = [0x6F + i]

if os.name == "nt":
    try:
        ctypes.windll.user32.GetAsyncKeyState.restype = ctypes.c_short
        ctypes.windll.user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    except Exception:
        pass


def is_key_down(token: str) -> bool:
    """Check whether a key is physically held down using Windows GetAsyncKeyState."""
    tok = str(token).lower().strip()
    if tok.startswith("key."):
        tok = tok[4:]
    tok = tok.strip("'\"")
    if tok in VK_MAP:
        return any(bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000) for vk in VK_MAP[tok])
    if len(tok) == 1:
        vk = ctypes.windll.user32.VkKeyScanW(ord(tok)) & 0xFF
        if vk:
            return bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000)
    return False


# ============================================================================
# High-Quality Anti-Aliased Rendering Functions
# ============================================================================
# Cache for precomputed overlay base pill (gradient border, glow, and dark background)
_OVERLAY_BASE_CACHE: dict[tuple[int, int, int], Image.Image] = {}


def _get_overlay_base(w: int, h: int, scale: int = 2) -> Image.Image:
    key = (w, h, scale)
    if key in _OVERLAY_BASE_CACHE:
        return _OVERLAY_BASE_CACHE[key]

    sw, sh = w * scale, h * scale
    pad = 10 * scale
    rx1, ry1, rx2, ry2 = pad, pad, sw - pad, sh - pad
    radius = (ry2 - ry1) // 2
    border_w = max(2, int(1.8 * scale))

    base = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))

    # 1. Soft diffused outer glow in Electric Purple (#5842D2) with Soft Lavender accent
    glow = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.rounded_rectangle(
        (rx1 - 2 * scale, ry1 - 2 * scale, rx2 + 2 * scale, ry2 + 2 * scale),
        radius=radius + 2 * scale,
        fill=(*RGB_BORDER_GLOW, 95),
    )
    gd.rounded_rectangle(
        (rx2 - 120 * scale, ry1 - 2 * scale, rx2 + 2 * scale, ry2 + 2 * scale),
        radius=radius + 2 * scale,
        fill=(*RGB_WAVE_ACCENT, 65),
    )
    glow = glow.filter(ImageFilter.GaussianBlur(5 * scale))
    base.paste(glow, (0, 0), glow)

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
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle((rx1, ry1, rx2, ry2), radius=radius, outline=255, width=border_w)
    base.paste(grad, (0, 0), mask)

    # Top specular rim highlight
    d.line([(rx1 + radius, ry1 + 1), (rx2 - radius, ry1 + 1)], fill=(245, 245, 255, 90), width=max(1, int(1.0 * scale)))

    _OVERLAY_BASE_CACHE[key] = base
    return base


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

            t = i / max(1, num_bars - 1)
            r = int(RGB_WAVE_HIGHLIGHT[0] + (RGB_WAVE_ACCENT[0] - RGB_WAVE_HIGHLIGHT[0]) * t)
            g = int(RGB_WAVE_HIGHLIGHT[1] + (RGB_WAVE_ACCENT[1] - RGB_WAVE_HIGHLIGHT[1]) * t)
            b = int(RGB_WAVE_HIGHLIGHT[2] + (RGB_WAVE_ACCENT[2] - RGB_WAVE_HIGHLIGHT[2]) * t)
            d.rounded_rectangle(
                (bx, cy - h_val // 2, bx + bar_w, cy + h_val // 2),
                radius=bar_w // 2,
                fill=(r, g, b, 255),
            )
            highlight_h = max(int(3 * scale), int(h_val * 0.35))
            d.rounded_rectangle(
                (bx + scale, cy - highlight_h // 2, bx + bar_w - scale, cy + highlight_h // 2),
                radius=bar_w // 2,
                fill=(245, 245, 255, 135),
            )

    elif style == "ribbon":
        xs = np.linspace(0, vw, int(vw))
        env = (0.5 * (1.0 - np.cos(2.0 * np.pi * xs / max(1, vw)))) ** 1.2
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
        pts = [(vx_start + int(x), int(yt)) for x, yt in zip(xs, y_top)]
        pts += [(vx_start + int(x), int(yb)) for x, yb in reversed(list(zip(xs, y_bot)))]
        if len(pts) > 2:
            d.polygon(pts, fill=(*RGB_WAVE_SHADOW, 165))
        for i in range(len(xs) - 1):
            t = i / max(1, len(xs) - 1)
            r = int(RGB_WAVE_HIGHLIGHT[0] + (RGB_WAVE_ACCENT[0] - RGB_WAVE_HIGHLIGHT[0]) * t)
            g = int(RGB_WAVE_HIGHLIGHT[1] + (RGB_WAVE_ACCENT[1] - RGB_WAVE_HIGHLIGHT[1]) * t)
            b = int(RGB_WAVE_HIGHLIGHT[2] + (RGB_WAVE_ACCENT[2] - RGB_WAVE_HIGHLIGHT[2]) * t)
            d.line(
                [(vx_start + int(xs[i]), int(y_top[i])), (vx_start + int(xs[i + 1]), int(y_top[i + 1]))],
                fill=(r, g, b, 255),
                width=max(1, int(2.5 * scale)),
            )

    else:  # waveform (Audio-style)
        xs = np.linspace(0, vw, int(vw))
        env = (0.5 * (1.0 - np.cos(2.0 * np.pi * xs / max(1, vw)))) ** 1.3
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
        pts_fill = [(vx_start + int(x), int(y)) for x, y in zip(xs, y_fill)]
        pts_fill += [(vx_start + int(x), int(cy - (y - cy) * 0.65)) for x, y in reversed(list(zip(xs, y_fill)))]
        if len(pts_fill) > 2:
            d.polygon(pts_fill, fill=(*RGB_BORDER_GLOW, 85))

        w_acc = np.sin(xs * k * 1.32 + phase * 5.8 + 1.2) * env
        y_acc = cy + w_acc * max_amp * energy * 0.75
        pts_acc = [(vx_start + int(x), int(y)) for x, y in zip(xs, y_acc)]
        for i in range(len(pts_acc) - 1):
            d.line([pts_acc[i], pts_acc[i + 1]], fill=(*RGB_WAVE_ACCENT, 215), width=max(1, int(1.9 * scale)))

        w_main = np.sin(xs * k - phase * 4.6) * env
        y_main = cy + w_main * max_amp * energy * 1.05
        pts_main = [(vx_start + int(x), int(y)) for x, y in zip(xs, y_main)]
        for i in range(len(pts_main) - 1):
            t = i / max(1, len(pts_main) - 1)
            r = int(RGB_WAVE_HIGHLIGHT[0] + (RGB_WAVE_ACCENT[0] - RGB_WAVE_HIGHLIGHT[0]) * t)
            g = int(RGB_WAVE_HIGHLIGHT[1] + (RGB_WAVE_ACCENT[1] - RGB_WAVE_HIGHLIGHT[1]) * t)
            b = int(RGB_WAVE_HIGHLIGHT[2] + (RGB_WAVE_ACCENT[2] - RGB_WAVE_HIGHLIGHT[2]) * t)
            d.line([pts_main[i], pts_main[i + 1]], fill=(r, g, b, 255), width=max(1, int(2.8 * scale)))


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

    # State indicator dot + Typography
    tx = div_x + int(14 * scale)
    if state == "done":
        dot_r = int(3.5 * scale)
        d.ellipse((tx, cy - dot_r, tx + dot_r * 2, cy + dot_r), fill=(16, 185, 129, 255))
        tx += dot_r * 2 + int(8 * scale)

    font = get_system_font(int(13.0 * scale), bold=False)
    bbox = font.getbbox(text)
    th = bbox[3] - bbox[1]
    d.text((tx, cy - th // 2 - int(2 * scale)), text, font=font, fill=(*RGB_TEXT_MAIN, 255))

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
        ("BlendOp", ctypes.c_byte),
        ("BlendFlags", ctypes.c_byte),
        ("SourceConstantAlpha", ctypes.c_byte),
        ("AlphaFormat", ctypes.c_byte),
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
    """Floating rounded status pill with true per-pixel alpha and smooth fade/slide animations."""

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
        self._last_args: tuple[str, str, str, float, float] | None = None
        self._use_layered = False

        self.top = tk.Toplevel(root)
        self.top.overrideredirect(True)
        self.top.configure(bg=KEY_COLOR)

        self.canvas = None
        self.canvas_img_ref = None
        self.canvas_item = None

        # Configure Win32 extended styles: no focus steal, click-through, topmost, and true per-pixel alpha
        self.root_hwnd = None
        self._use_layered = False
        self._init_layered_window()
        if not self._use_layered:
            try:
                self.top.attributes("-topmost", True)
                self.top.wm_attributes("-toolwindow", True)
                self.top.wm_attributes("-transparentcolor", KEY_COLOR)
            except Exception:
                pass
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
        try:
            self.top.update_idletasks()
            user32 = ctypes.windll.user32
            child_hwnd = self.top.winfo_id()
            self.root_hwnd = user32.GetAncestor(child_hwnd, 2) or child_hwnd
            GWL_EXSTYLE = -20
            WS_EX_NOACTIVATE = 0x08000000
            WS_EX_LAYERED = 0x00080000
            WS_EX_TRANSPARENT = 0x00000020
            WS_EX_TOOLWINDOW = 0x00000080
            style = user32.GetWindowLongW(self.root_hwnd, GWL_EXSTYLE)
            new_style = style | WS_EX_NOACTIVATE | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW
            user32.SetWindowLongW(self.root_hwnd, GWL_EXSTYLE, new_style)
            self.top.deiconify()
            # Commit UpdateLayeredWindow mode with an invisible 0-alpha frame, then hide via SW_HIDE
            self.opacity = 0.0
            blank = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
            ok = self._blit_layered(blank)
            user32.ShowWindow(self.root_hwnd, 0)  # SW_HIDE
            if ok:
                user32.SetWindowPos(self.root_hwnd, wintypes.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
                self._use_layered = True
            else:
                self.root_hwnd = None
                self._use_layered = False
        except Exception:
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

        if self.fading_out:
            self.opacity = max(0.0, self.opacity - 0.14)
            self.y_offset = min(10.0, self.y_offset + 1.4)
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
            self.opacity = min(1.0, self.opacity + 0.16)
            self.y_offset = max(0.0, self.y_offset * 0.72)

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
# Main RorishperFlow Application
# ============================================================================
class RorishperFlow:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_NAME)
        self.root.geometry("510x750")
        self.root.minsize(470, 700)
        self.root.configure(fg_color=COLOR_MAIN_BG)
        self.settings = load_settings()
        self.hotkey = set(self.settings["hotkey"])
        self.held_keys = set()
        self.capture_keys = set()
        self.capture_down = set()
        self.capturing = False
        self.recording = False
        self.sleeping = False
        self.was_sleeping = False
        self.suppress_shortcut = False
        self._stop_requested = False
        self.audio_parts = []
        self.events = queue.Queue()
        self.model = None
        self.device_used = None
        self.model_loading = False
        self.cublas_warmed_up = False
        self.model_paths = {}
        self.transcribing = False
        self.pending_audios = []
        self.model_lock = threading.Lock()
        self.last_activity = time.monotonic()
        self.runtime_state = "loading"
        self.anim_frame = 0
        self._anim_t0 = time.monotonic()
        self.latest_rms = 0.0
        self.smooth_rms = 0.0
        self._overlay_hide_job = None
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
            value=f"v{local_info.get('version', '1.0.1')} ({commit_str})" if commit_str else f"v{local_info.get('version', '1.0.1')}"
        )

        # Floating overlay state
        self.overlay_text = "Listening — release to finish"
        self.overlay_mode = "listening"

        # Start pynput keyboard listener (for hotkey capture in UI)
        self.listener = keyboard.Listener(on_press=self.on_key_down, on_release=self.on_key_up)
        self.listener.start()

        # Start dedicated background hardware hotkey poller via GetAsyncKeyState
        self.poller_thread = threading.Thread(target=self._poll_hotkeys_loop, daemon=True)
        self.poller_thread.start()

        self._init_overlay()
        self._build_ui()
        self._set_window_icon()
        self._start_tray()
        self.root.after(180, self._round_main_window)
        self.root.protocol("WM_DELETE_WINDOW", self.hide_to_tray)
        self.root.after(25, self.process_events)
        self.root.after(10_000, self.check_idle)
        self.request_model_load()
        if self.auto_update_var.get():
            self.root.after(3500, self.check_updates_background)

    def _poll_hotkeys_loop(self):
        """Dedicated background poller using Windows GetAsyncKeyState.
        Ensures global hotkey detection works 100% reliably even after hours of background sleep."""
        while not self._stop_requested:
            try:
                time.sleep(0.02)
                if self.capturing or self.suppress_shortcut or not self.hotkey:
                    continue
                all_down = all(is_key_down(k) for k in self.hotkey)

                if all_down and not self.recording:
                    self.start_recording()
                elif not all_down and self.recording:
                    self.stop_recording()
            except Exception:
                time.sleep(0.05)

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
        self._overlay_hide_job = self.root.after(delay_ms, self._hide_overlay)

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
        elif "ribbon" in val:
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
            # Set dark mode title bar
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
                logo_pil = Image.open(mark_path).convert("RGBA")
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
        # Update Banner (hidden by default, displayed when update is available or installed)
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

        self.shortcut_pill = ctk.CTkButton(
            self.hero,
            text=self.shortcut_text(),
            height=34,
            width=148,
            corner_radius=10,
            fg_color=COLOR_BUTTON_BG,
            hover_color=COLOR_BUTTON_HOVER,
            border_width=1,
            border_color=COLOR_WAVE_SHADOW,
            text_color=COLOR_WAVE_ACCENT,
            font=ctk.CTkFont(size=12, weight="bold"),
            command=self.capture_hotkey,
            cursor="hand2",
        )
        self.shortcut_pill.grid(row=3, column=0, pady=(10, 4))

        self.label(
            self.hero,
            "Click pill to change shortcut",
            font=ctk.CTkFont(size=10),
            text_color=COLOR_TEXT_MUTED,
        ).grid(row=4, column=0, pady=(0, 14))

        # --------------------------------------------------------------------
        # 3. Status Row
        # --------------------------------------------------------------------
        status_row = ctk.CTkFrame(self.main_scroll, fg_color="transparent")
        status_row.grid(row=3, column=0, sticky="ew", padx=26, pady=(10, 4))

        self.status_dot = tk.Canvas(status_row, width=15, height=15, bg=COLOR_MAIN_BG, bd=0, highlightthickness=0)
        self.status_dot.pack(side="left", padx=(0, 8))
        self._draw_status_icon("#F59E0B")

        self.status_label = self.label(
            status_row, textvariable=self.status_var, text_color=COLOR_TEXT_MAIN, font=ctk.CTkFont(size=12)
        )
        self.status_label.pack(side="left")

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
            text="Release GPU memory after 5 minutes idle",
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

        self.label(footer, "NVIDIA CUDA · Created by Rohan Das", text_color=COLOR_TEXT_MUTED, font=ctk.CTkFont(size=11)).pack(
            side="left"
        )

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
            import pyperclip
            pyperclip.copy(self.last_transcript)
            self.copy_button.configure(text="Copied", text_color="#10B981")
            self.root.after(1200, lambda: self.copy_button.configure(text="Copy", text_color=COLOR_TEXT_MUTED))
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

    def on_animation_style_selected(self, _choice=None):
        self.save_settings()
        self._update_hero_visualizer()
        if hasattr(self, "floating_overlay") and self.floating_overlay.is_visible():
            self.floating_overlay.update_frame(
                self.overlay_text,
                self.overlay_mode,
                self.get_animation_style_key(),
                time.monotonic() - self._anim_t0,
                self.smooth_rms,
            )

    def make_icon_image(self, state, frame=0, size=64):
        """Render high-contrast, visually prominent tray icon with active animations and clear indicators."""
        s = size / 64.0
        logo_path = APP_DIR / "icons" / "logo_clean.png"
        if not logo_path.exists():
            logo_path = APP_DIR / "icons" / "logo.png"

        image = None
        if logo_path.exists():
            try:
                base_img = Image.open(logo_path).convert("RGBA")
                image = base_img.resize((size, size), Image.Resampling.LANCZOS)
            except Exception:
                image = None

        if image is None:
            image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
            draw = ImageDraw.Draw(image)
            palettes = {
                "ready": {
                    "bg": COLOR_MAIN_BG, "border": COLOR_BORDER_GLOW, "mic": COLOR_TEXT_MAIN,
                    "cradle": COLOR_WAVE_HIGHLIGHT, "badge": "#10B981", "badge_hi": "#A7F3D0"
                },
                "listening": {
                    "bg": COLOR_MAIN_BG, "border": COLOR_WAVE_HIGHLIGHT, "mic": COLOR_TEXT_MAIN,
                    "cradle": COLOR_WAVE_ACCENT, "badge": COLOR_WAVE_HIGHLIGHT, "badge_hi": COLOR_WAVE_ACCENT
                },
                "transcribing": {
                    "bg": COLOR_MAIN_BG, "border": COLOR_WAVE_ACCENT, "mic": COLOR_TEXT_MAIN,
                    "cradle": COLOR_BORDER_GLOW, "badge": COLOR_WAVE_ACCENT, "badge_hi": COLOR_TEXT_MAIN
                },
                "loading": {
                    "bg": COLOR_MAIN_BG, "border": "#F59E0B", "mic": COLOR_TEXT_MAIN,
                    "cradle": "#FBBF24", "badge": "#F59E0B", "badge_hi": "#FEF3C7"
                },
                "sleeping": {
                    "bg": COLOR_MAIN_BG, "border": COLOR_WAVE_SHADOW, "mic": COLOR_TEXT_MUTED,
                    "cradle": "#474E68", "badge": COLOR_BORDER_GLOW, "badge_hi": COLOR_WAVE_ACCENT
                },
                "error": {
                    "bg": COLOR_MAIN_BG, "border": "#EF4444", "mic": COLOR_TEXT_MAIN,
                    "cradle": "#F87171", "badge": "#EF4444", "badge_hi": "#FEE2E2"
                },
            }
            p = palettes.get(state, palettes["ready"])
            bg_rgb = tuple(int(p["bg"][i:i+2], 16) for i in (1, 3, 5))
            accent_rgb = tuple(int(p["border"][i:i+2], 16) for i in (1, 3, 5))
            gradient = Image.new("RGBA", (size, size), (0, 0, 0, 0))
            gd = ImageDraw.Draw(gradient)
            for y in range(size):
                t = 0.24 * (1 - y / max(1, size - 1))
                rgb = tuple(round(a + (b - a) * t) for a, b in zip(bg_rgb, accent_rgb))
                gd.line((0, y, size, y), fill=(*rgb, 255))
            mask = Image.new("L", (size, size), 0)
            ImageDraw.Draw(mask).rounded_rectangle((2*s, 2*s, 62*s, 62*s), radius=16*s, fill=255)
            image.paste(gradient, (0, 0), mask)
            draw = ImageDraw.Draw(image)
            border_w = max(2, int(3.5 * s))
            draw.rounded_rectangle((2*s, 2*s, 62*s, 62*s), radius=16*s, outline=p["border"], width=border_w)
            draw.rounded_rectangle((25*s, 11*s, 39*s, 34*s), radius=7*s, fill=p["mic"])
            draw.arc((17*s, 19*s, 47*s, 41*s), start=0, end=180, fill=p["cradle"], width=max(2, int(4*s)))
            draw.line([(32*s, 41*s), (32*s, 49*s)], fill=p["cradle"], width=max(2, int(4*s)))
            draw.line([(24*s, 49*s), (40*s, 49*s)], fill=p["cradle"], width=max(2, int(4*s)))

        draw = ImageDraw.Draw(image)

        # Animated visual effects
        if state == "listening":
            pulse_stage = frame % 3
            wave_color1 = COLOR_WAVE_HIGHLIGHT
            wave_color2 = COLOR_WAVE_ACCENT if pulse_stage == 2 else COLOR_BORDER_GLOW
            draw.arc((10*s, 16*s, 22*s, 36*s), start=105, end=255, fill=wave_color1, width=max(2, int(3*s)))
            draw.arc((42*s, 16*s, 54*s, 36*s), start=285, end=75, fill=wave_color1, width=max(2, int(3*s)))
            if pulse_stage >= 1:
                draw.arc((4*s, 11*s, 18*s, 41*s), start=105, end=255, fill=wave_color2, width=max(2, int(3*s)))
                draw.arc((46*s, 11*s, 60*s, 41*s), start=285, end=75, fill=wave_color2, width=max(2, int(3*s)))

        elif state == "transcribing":
            deg = (frame * 40) % 360
            rad = math.radians(deg)
            cx, cy = 32*s, 32*s
            orb_r = 25*s
            x1 = cx + orb_r * math.cos(rad)
            y1 = cy + orb_r * math.sin(rad)
            draw.ellipse((x1-4.5*s, y1-4.5*s, x1+4.5*s, y1+4.5*s), fill=COLOR_WAVE_HIGHLIGHT, outline="#ffffff", width=max(1, int(1.5*s)))
            x2 = cx + orb_r * math.cos(rad + math.pi)
            y2 = cy + orb_r * math.sin(rad + math.pi)
            draw.ellipse((x2-4*s, y2-4*s, x2+4*s, y2+4*s), fill=COLOR_WAVE_ACCENT, outline="#ffffff", width=max(1, int(1.5*s)))

        elif state == "loading":
            start_ang = (frame * 45) % 360
            draw.arc((5*s, 5*s, 59*s, 59*s), start=start_ang, end=start_ang+110, fill="#FBBF24", width=max(2, int(4*s)))

        badge_palettes = {
            "ready": ("#10B981", "#A7F3D0"),
            "listening": (COLOR_WAVE_HIGHLIGHT, COLOR_WAVE_ACCENT),
            "transcribing": (COLOR_WAVE_ACCENT, "#FFFFFF"),
            "loading": ("#F59E0B", "#FEF3C7"),
            "sleeping": (COLOR_BORDER_GLOW, COLOR_WAVE_ACCENT),
            "error": ("#EF4444", "#FEE2E2"),
        }
        b_color, b_hi = badge_palettes.get(state, badge_palettes["ready"])
        bx, by = 50*s, 50*s
        badge_r = 10.5*s
        if state == "listening":
            badge_r += (1.5 * s if (frame % 2 == 0) else 0)

        if state == "sleeping":
            draw.ellipse((bx-badge_r-2*s, by-badge_r-2*s, bx+badge_r+2*s, by+badge_r+2*s), fill=COLOR_MAIN_BG)
            draw.ellipse((bx-badge_r, by-badge_r, bx+badge_r, by+badge_r), fill="#1E2235", outline="#475569", width=max(1, int(2*s)))
            draw.arc((bx-5*s, by-5*s, bx+5*s, by+5*s), start=50, end=250, fill=COLOR_WAVE_ACCENT, width=max(2, int(2.5*s)))
        else:
            draw.ellipse((bx-badge_r-2.5*s, by-badge_r-2.5*s, bx+badge_r+2.5*s, by+badge_r+2.5*s), fill=COLOR_MAIN_BG)
            draw.ellipse((bx-badge_r, by-badge_r, bx+badge_r, by+badge_r), fill=b_color, outline="#ffffff", width=max(1, int(1.5*s)))
            draw.ellipse((bx-3*s, by-3*s, bx+3*s, by+3*s), fill=b_hi)

        return image

    def _set_window_icon(self):
        """Set high-resolution window and taskbar icons."""
        ico_path = APP_DIR / "icons" / "app.ico"
        png_path = APP_DIR / "icons" / "logo_clean.png"
        if not png_path.exists():
            png_path = APP_DIR / "icons" / "logo.png"

        # 1. Tkinter iconphoto (PNG alpha transparency)
        try:
            if png_path.exists():
                img = Image.open(png_path).resize((64, 64), Image.Resampling.LANCZOS)
                self.window_icon = ImageTk.PhotoImage(img)
                self.root.iconphoto(True, self.window_icon)
            else:
                buffer = io.BytesIO()
                self.make_icon_image("ready", 0).save(buffer, format="PNG")
                encoded = base64.b64encode(buffer.getvalue())
                self.window_icon = tk.PhotoImage(data=encoded)
                self.root.iconphoto(True, self.window_icon)
        except Exception:
            pass

        # 2. Native Windows multi-resolution .ico
        if ico_path.exists():
            try:
                self.root.iconbitmap(str(ico_path))
            except Exception:
                pass

        # 3. Direct Win32 WM_SETICON for immediate taskbar update
        self._apply_win32_icon()
        self.root.after(80, self._apply_win32_icon)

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

    def _start_tray(self):
        menu = pystray.Menu(
            pystray.MenuItem("Open Rorishper", self._tray_show, default=True),
            pystray.MenuItem(lambda item: self.tray_status_text(), self._tray_noop, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", self._tray_quit),
        )
        self.tray = pystray.Icon("rorishper", self.make_icon_image("loading", 0), f"Rorishper · {self.tray_status_text()}", menu)
        threading.Thread(target=self._run_tray_safe, daemon=True).start()
        self.root.after(33, self.animate_waveforms)
        self.root.after(180, self.animate_tray)

    def _run_tray_safe(self):
        try:
            self.tray.run()
        except Exception:
            pass

    def tray_status_text(self):
        return {
            "ready": "Ready · GPU active",
            "listening": "Listening… (Recording)",
            "transcribing": "Transcribing on GPU…",
            "loading": "Waking GPU model…",
            "sleeping": "Sleeping · GPU memory released",
            "error": "GPU error",
        }.get(self.runtime_state, "Rorishper")

    def set_runtime_state(self, state):
        self.runtime_state = state
        self.anim_frame = 0
        if state == "listening":
            self.hero.configure(border_color=COLOR_BORDER_GLOW)
        elif state == "transcribing":
            self.hero.configure(border_color=COLOR_WAVE_ACCENT)
        else:
            self.hero.configure(border_color=COLOR_WAVE_SHADOW)

        self._update_hero_visualizer()
        if hasattr(self, "tray"):
            try:
                self.tray.icon = self.make_icon_image(state, 0)
                self.tray.title = f"Rorishper · {self.tray_status_text()}"
                self.tray.update_menu()
            except Exception:
                pass

    def animate_tray(self):
        if hasattr(self, "tray"):
            if self.runtime_state in ("listening", "transcribing", "loading"):
                try:
                    self.tray.icon = self.make_icon_image(self.runtime_state, self.anim_frame)
                except Exception:
                    pass
        self.root.after(180, self.animate_tray)

    def animate_waveforms(self):
        self.anim_frame += 1
        target_rms = self.latest_rms if self.recording else 0.0
        alpha = 0.28 if target_rms > self.smooth_rms else 0.14
        self.smooth_rms += (target_rms - self.smooth_rms) * alpha

        phase = time.monotonic() - self._anim_t0
        hero_visible = bool(self.root.winfo_viewable())
        overlay_visible = hasattr(self, "floating_overlay") and self.floating_overlay.is_visible()

        if hero_visible:
            self._update_hero_visualizer()
        if overlay_visible:
            self.floating_overlay.update_frame(
                self.overlay_text,
                self.overlay_mode,
                self.get_animation_style_key(),
                phase,
                self.smooth_rms,
            )

        delay = 16 if (hero_visible or overlay_visible) else 150
        self.root.after(delay, self.animate_waveforms)

    def _tray_show(self, icon=None, item=None):
        self.root.after(0, self.show_window)

    def _tray_noop(self, icon=None, item=None):
        return None

    def _tray_quit(self, icon=None, item=None):
        self.root.after(0, self.quit_app)

    def show_window(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def hide_to_tray(self):
        self.root.withdraw()

    def on_model_selected(self, model_name):
        self.selected_model = model_name
        self.save_settings()

    def check_idle(self):
        """Release GPU memory completely after 5 minutes of inactivity."""
        if (self.idle_unload_var.get() and self.model is not None and not self.recording
                and not self.transcribing and not self.model_loading
                and time.monotonic() - self.last_activity >= IDLE_UNLOAD_SECONDS):
            self.model = None
            self.device_used = None
            self.sleeping = True
            self.was_sleeping = False
            gc.collect()
            self.set_status("Sleeping · GPU memory released", COLOR_TEXT_MUTED)
            self.set_runtime_state("sleeping")

        # Self-heal worker threads if ever interrupted by OS power-saving
        if not hasattr(self, "poller_thread") or not self.poller_thread.is_alive():
            self.poller_thread = threading.Thread(target=self._poll_hotkeys_loop, daemon=True)
            self.poller_thread.start()
        if not hasattr(self, "listener") or not self.listener.is_alive():
            try:
                self.listener = keyboard.Listener(on_press=self.on_key_down, on_release=self.on_key_up)
                self.listener.start()
            except Exception:
                pass

        self.root.after(10_000, self.check_idle)

    def shortcut_text(self):
        return " + ".join(nice_key(key) for key in sorted(self.hotkey)) or "Set shortcut"

    @staticmethod
    def token(key):
        name = getattr(key, "name", None)
        if name:
            if name.startswith("ctrl"):
                return "ctrl"
            if name.startswith("shift"):
                return "shift"
            if name.startswith("alt"):
                return "alt"
            if name.startswith("cmd"):
                return "win"
            return f"Key.{name}"
        return str(key)

    def capture_hotkey(self):
        self.capturing = True
        self.capture_keys.clear()
        self.capture_down.clear()
        self.held_keys.clear()
        self.set_status("Press the shortcut keys together, then release · Esc cancels", COLOR_WAVE_HIGHLIGHT)
        self.shortcut_pill.configure(text="Listening…")
        self.shortcut_pill.configure(state="disabled")

    def on_key_down(self, key):
        token = self.token(key)
        self.held_keys.add(token)
        if self.capturing:
            if token == "Key.esc":
                self.capturing = False
                self.events.put(("hotkey_cancelled", None))
                return
            self.capture_keys.add(token)
            self.capture_down.add(token)

    def on_key_up(self, key):
        token = self.token(key)
        self.held_keys.discard(token)
        if self.capturing:
            self.capture_down.discard(token)
            if not self.capture_down and self.capture_keys:
                self.capturing = False
                selected = set(self.capture_keys)
                self.events.put(("hotkey", selected))

    def start_recording(self):
        """Trigger voice capture immediately. Runs seamlessly from background poller."""
        if self.recording:
            return
        self.recording = True
        self.last_activity = time.monotonic()
        is_waking = (self.model is None or self.sleeping or self.model_loading)
        self.was_sleeping = is_waking
        self.sleeping = False
        self.audio_parts = []
        self.events.put(("recording", is_waking))

        if self.model is None:
            self.request_model_load()
        try:
            self.stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=self.audio_callback)
            self.stream.start()
        except Exception as exc:
            self.recording = False
            self.events.put(("status", f"Microphone unavailable: {exc}", "#ED8B83"))

    def stop_recording(self):
        """Stop voice capture, assemble audio and trigger GPU transcription."""
        if not self.recording:
            return
        self.recording = False
        self.last_activity = time.monotonic()
        try:
            if hasattr(self, "stream"):
                self.stream.stop()
                self.stream.close()
        except Exception:
            pass

        audio = np.concatenate(self.audio_parts).reshape(-1) if self.audio_parts else np.array([], dtype=np.float32)
        was_waking = getattr(self, "was_sleeping", False) or (self.model is None) or self.model_loading

        if len(audio) < SAMPLE_RATE // 4:
            if was_waking:
                # User pressed shortcut while sleeping/unloaded to wake up and load the model
                self.events.put(("status", "Waking GPU model…", COLOR_WAVE_ACCENT))
                self.events.put(("overlay_status", ("Waking GPU model…", "waking")))
                self.events.put(("state", "loading"))
                self.request_model_load()
            else:
                self.events.put(("status", "That was too short — hold and speak", "#F59E0B"))
                self.events.put(("hide_overlay", None))
        else:
            if self.model is None or self.transcribing or self.model_loading:
                self.pending_audios.append(audio)
                if self.model is None or self.model_loading:
                    self.events.put(("status", "Waking GPU · will transcribe immediately on ready…", COLOR_WAVE_ACCENT))
                    self.events.put(("overlay_status", ("Waking GPU — transcribing on ready…", "transcribing")))
                    self.events.put(("state", "transcribing"))
                    self.request_model_load()
                else:
                    self.events.put(("status", "Recording queued; finishing current phrase…", COLOR_WAVE_ACCENT))
                    self.events.put(("overlay_status", ("Transcribing…", "transcribing")))
                    self.events.put(("state", "transcribing"))
            else:
                self.events.put(("overlay_status", ("Transcribing…", "transcribing")))
                self.start_transcription(audio)

    def audio_callback(self, indata, frames, timing, status):
        if self.recording:
            self.audio_parts.append(indata.copy())
            block_rms = float(np.sqrt(np.mean(np.square(indata, dtype=np.float32))))
            self.latest_rms = max(min(1.0, block_rms * 18.0), self.latest_rms * 0.78)

    def request_model_load(self):
        with self.model_lock:
            if self.model_loading:
                return
            self.model_loading = True
        if not self.recording:
            self.events.put(("status", "Loading model on GPU…", "#F59E0B"))
        self.events.put(("state", "loading"))
        threading.Thread(target=self.load_model, args=(self.selected_model,), daemon=True).start()

    def load_model(self, model_name):
        try:
            if model_name not in self.model_paths:
                try:
                    self.model_paths[model_name] = download_model(model_name, local_files_only=True)
                except Exception:
                    self.model_paths[model_name] = download_model(model_name)
            local_path = self.model_paths[model_name]

            model = WhisperModel(local_path, device="cuda", compute_type="float16", local_files_only=True)

            if not self.cublas_warmed_up:
                warmup, _ = model.transcribe(np.zeros(SAMPLE_RATE, dtype=np.float32), language="en",
                                             vad_filter=False, beam_size=1)
                list(warmup)
                self.cublas_warmed_up = True

            self.model = model
            self.sleeping = False
            self.was_sleeping = False
            self.events.put(("model", (model, "cuda")))
        except Exception as gpu_error:
            self.model = None
            self.events.put(("status", f"GPU unavailable: {gpu_error}", "#ED8B83"))
        finally:
            with self.model_lock:
                self.model_loading = False

    def reload_model(self, _value=None):
        if self.transcribing:
            self.set_status("Wait for the current transcription to finish before reloading", "#F59E0B")
            return
        self.save_settings()
        self.model = None
        self.device_used = None
        self.reload_button.configure(state="disabled")
        self.request_model_load()

    def start_transcription(self, audio):
        self.transcribing = True
        self.last_activity = time.monotonic()
        self.events.put(("status", "Transcribing on NVIDIA GPU…", COLOR_WAVE_ACCENT))
        self.events.put(("overlay_status", ("Transcribing…", "transcribing")))
        self.events.put(("state", "transcribing"))
        threading.Thread(target=self.transcribe, args=(audio, self.model), daemon=True).start()

    def transcribe(self, audio, model):
        try:
            segments, info = model.transcribe(audio, language=None, task="transcribe", multilingual=True,
                                              vad_filter=True, beam_size=5)
            result = "".join(segment.text for segment in segments).strip()
            detected = {"en": "English", "hi": "Hindi"}.get(info.language, info.language.upper())
            self.events.put(("result", (result, detected, "cuda")))
        except Exception as exc:
            self.model = None
            self.device_used = None
            self.sleeping = True
            self.events.put(("status", f"GPU transcription error: {exc}", "#ED8B83"))
        finally:
            self.transcribing = False

    def paste_text(self, text):
        """Simulate Ctrl+V directly via Windows keybd_event to paste into the active app."""
        if not self.paste_var.get() or not text:
            return
        try:
            import pyperclip
            pyperclip.copy(text)
            time.sleep(0.08)
            user32 = ctypes.windll.user32
            # Explicitly release any physical modifier keys before sending Ctrl+V
            user32.keybd_event(0x11, 0, 0x0002, 0)  # VK_CONTROL up
            user32.keybd_event(0x10, 0, 0x0002, 0)  # VK_SHIFT up
            user32.keybd_event(0x12, 0, 0x0002, 0)  # VK_MENU (Alt) up
            time.sleep(0.02)
            self.suppress_shortcut = True
            # Send Ctrl+V
            user32.keybd_event(0x11, 0, 0, 0)       # Ctrl down
            user32.keybd_event(0x56, 0, 0, 0)       # 'V' down
            user32.keybd_event(0x56, 0, 0x0002, 0)  # 'V' up
            user32.keybd_event(0x11, 0, 0x0002, 0)  # Ctrl up
            time.sleep(0.05)
            self.suppress_shortcut = False
        except Exception as exc:
            self.suppress_shortcut = False
            self.set_status(f"Copied, but paste failed: {exc}", "#ED8B83")
        finally:
            self.suppress_shortcut = False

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
        while not self.events.empty():
            item = self.events.get()
            kind = item[0]
            payload = item[1] if len(item) > 1 else None
            extra = item[2:] if len(item) > 2 else ()

            if kind == "status":
                color = extra[0] if extra else COLOR_TEXT_MUTED
                self.set_status(payload, color)
                if "GPU unavailable" in payload or "GPU transcription error" in payload:
                    self.model_loading = False
                    if self.model is None:
                        self.sleeping = True
                    self.set_runtime_state("error")
                    self.reload_button.configure(state="normal")
                    self._hide_overlay()
                elif "too short" in payload.lower():
                    if self.model is not None:
                        self.set_runtime_state("ready")
                    self._hide_overlay()
                elif "microphone unavailable" in payload.lower():
                    if self.model is not None:
                        self.set_runtime_state("ready")
                    else:
                        self.set_runtime_state("error")
                    self._hide_overlay()
            elif kind == "state":
                self.set_runtime_state(payload)
            elif kind == "recording":
                is_waking = payload
                if is_waking:
                    self.set_status("Listening… (Waking GPU in background)", COLOR_WAVE_HIGHLIGHT)
                    self._show_overlay("Waking GPU — listening…", mode="waking")
                else:
                    self.set_status("Listening… release to finish", COLOR_WAVE_HIGHLIGHT)
                    self._show_overlay("Listening — release to finish", mode="listening")
                self.set_runtime_state("listening")
            elif kind == "model":
                self.model, self.device_used = payload
                self.model_loading = False
                self.sleeping = False
                self.was_sleeping = False
                self.last_activity = time.monotonic()
                if self.recording:
                    self.set_runtime_state("listening")
                    self.set_status("Listening… release to finish", COLOR_WAVE_HIGHLIGHT)
                elif self.pending_audios:
                    self.set_runtime_state("transcribing")
                    self.start_transcription(self.pending_audios.pop(0))
                else:
                    self.set_runtime_state("ready")
                    self.set_status("Ready · NVIDIA GPU active", "#10B981")
                    if hasattr(self, "floating_overlay") and self.floating_overlay.is_visible():
                        self._show_overlay("Ready · GPU active", mode="done")
                        self._schedule_overlay_hide(1400)
                self.reload_button.configure(state="normal")
            elif kind == "overlay_status":
                text, mode = payload
                self._show_overlay(text, mode=mode)
            elif kind == "hide_overlay":
                self._hide_overlay()
            elif kind == "hotkey":
                self.hotkey = payload
                self.shortcut_pill.configure(text=self.shortcut_text())
                self.shortcut_pill.configure(state="normal")
                self.save_settings()
                self.set_status("Shortcut updated", "#10B981")
            elif kind == "hotkey_cancelled":
                self.shortcut_pill.configure(text=self.shortcut_text())
                self.shortcut_pill.configure(state="normal")
                self.set_status("Shortcut change cancelled", COLOR_TEXT_MUTED)
            elif kind == "result":
                result, detected, device = payload
                self.last_activity = time.monotonic()
                if result:
                    self.last_transcript = result
                    self.transcript.configure(state="normal")
                    self.transcript.delete("1.0", "end")
                    self.transcript.insert("1.0", result)
                    self.transcript.configure(state="disabled")
                    if self.recording:
                        self.set_status("Listening… release to finish", COLOR_WAVE_HIGHLIGHT)
                        self.set_runtime_state("listening")
                    else:
                        dev_name = device.upper() if device else "GPU"
                        self.set_status(f"{detected} detected · {dev_name} · Ready", "#10B981")
                        self.set_runtime_state("ready")
                        self._show_overlay("Done", mode="done")
                        self._schedule_overlay_hide(650)
                    if self.paste_var.get():
                        self.root.after(120, self.paste_text, result)
                else:
                    if not self.recording:
                        self.set_status("No speech detected — try again", "#F59E0B")
                        self.set_runtime_state("ready")
                        self._hide_overlay()
                if self.pending_audios and self.model is not None and not self.transcribing:
                    self.start_transcription(self.pending_audios.pop(0))
            elif kind == "update_available":
                info, msg = payload, extra[0] if extra else ""
                self.update_info = info
                self.install_update_async(info)
            elif kind == "manual_update_result":
                has_update, info, msg = payload, extra[0] if extra else None, extra[1] if len(extra) > 1 else ""
                self.update_in_progress = False
                self.check_update_btn.configure(state="normal")
                if has_update:
                    self.update_info = info
                    self.update_status_var.set(f"Update: {info.get('remote_commit', '')}")
                    self.show_update_banner(
                        f"✨ New version available ({info.get('remote_commit', '')})",
                        "Update Now",
                        lambda: self.install_update_async(info),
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
                        "✨ Update installed! Restart to apply.",
                        "Restart Now",
                        self.restart_app,
                    )
                else:
                    self.update_status_var.set("Update failed")
                    self.set_status(f"Update failed: {msg}", "#EF4444")

        self.root.after(25, self.process_events)

    def show_update_banner(self, message: str, button_text: str, button_action):
        """Display an eye-catching update banner above the Hero card."""
        if not hasattr(self, "update_banner"):
            return
        for child in self.update_banner.winfo_children():
            child.destroy()

        self.update_banner.grid(row=1, column=0, sticky="ew", padx=22, pady=(4, 6))

        inner = ctk.CTkFrame(self.update_banner, fg_color="transparent")
        inner.pack(fill="x", padx=14, pady=10)

        lbl = self.label(
            inner,
            message,
            text_color=COLOR_TEXT_MAIN,
            font=ctk.CTkFont(size=12, weight="bold"),
        )
        lbl.pack(side="left")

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
        action_btn.pack(side="right")

    def hide_update_banner(self):
        """Hide the update banner."""
        if hasattr(self, "update_banner"):
            self.update_banner.grid_forget()

    def check_updates_background(self):
        """Silently check for updates in a background thread without blocking startup."""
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
        self.save_settings()
        self.listener.stop()
        self._hide_overlay()
        if hasattr(self, "floating_overlay"):
            self.floating_overlay.destroy()
        if hasattr(self, "tray"):
            self.tray.stop()
        self.root.destroy()


if __name__ == "__main__":
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")
    root = ctk.CTk()
    RorishperFlow(root)
    root.mainloop()
