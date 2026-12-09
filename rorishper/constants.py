"""Shared constants, supported configurations, and file paths for Rorishper."""

from __future__ import annotations

from pathlib import Path
import sys

if getattr(sys, "frozen", False):
    APP_DIR = Path(sys.executable).resolve().parent
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))
else:
    APP_DIR = Path(__file__).resolve().parent.parent
    BUNDLE_DIR = APP_DIR

CONFIG_PATH = APP_DIR / "settings.json"
CONFIG_V1_BACKUP_PATH = APP_DIR / "settings.v1.backup.json"
VERSION_FILE = APP_DIR / "version.json" if (APP_DIR / "version.json").exists() else BUNDLE_DIR / "version.json"
REQUIREMENTS_FILE = APP_DIR / "requirements.txt"
ICONS_DIR = BUNDLE_DIR / "icons" if (BUNDLE_DIR / "icons").is_dir() else APP_DIR / "icons"
RESOURCES_DIR = BUNDLE_DIR / "resources" if (BUNDLE_DIR / "resources").is_dir() else APP_DIR / "resources"

APP_NAME = "Rorishper"
APP_TAGLINE = "Private, local push-to-talk voice typing"
AUTHOR_NAME = "Rohan Das"
AUTHOR_URL = "https://rohandas.is-a.dev/"
APP_USER_MODEL_ID = "rohandas.rorishper.app.1.0"

SAMPLE_RATE = 16_000
IDLE_UNLOAD_SECONDS = 5 * 60
HOTKEY_HOLD_DELAY_SECONDS = 0.15

MUTEX_NAME = "Local\\RorishperSingleInstanceMutex"
WAKE_EVENT_NAME = "Local\\RorishperWakeEvent"

WHISPER_MODELS: tuple[str, ...] = (
    "tiny",
    "base",
    "small",
    "medium",
    "large-v3-turbo",
    "large-v3",
)

ANIMATION_STYLES: tuple[str, ...] = (
    "Waveform (Audio-style)",
    "Glowing Bars (Capsule)",
    "Fluid Ribbon (Neon Wave)",
)

OVERLAY_STYLES: tuple[str, ...] = (
    "Aurora Pill",
    "Compact Capsule",
    "Spectrum Dock",
    "Halo Orb",
)

OVERLAY_POSITIONS: tuple[tuple[str, str], ...] = (
    ("bottom_center", "Bottom Center"),
    ("top_center", "Top Center"),
    ("bottom_right", "Bottom Right"),
)

LANGUAGE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("auto", "Auto · English + Hindi"),
    ("en", "English"),
    ("hi", "Hindi"),
)

DEFAULT_HOTKEY: list[str] = ["alt", "shift"]

DEFAULTS: dict = {
    "hotkey": list(DEFAULT_HOTKEY),
    "model": "large-v3-turbo",
    "paste": True,
    "idle_unload": True,
    "show_overlay": True,
    "animation_style": "Waveform (Audio-style)",
    "overlay_style": "Aurora Pill",
    "overlay_position": "bottom_center",
    "auto_update": True,
    "language": "auto",
}

CONFIG_SCHEMA_VERSION = 2
