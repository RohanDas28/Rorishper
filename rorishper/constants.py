"""Shared constants, supported configurations, and file paths for Rorishper."""

from __future__ import annotations

import os
from pathlib import Path
import sys

if getattr(sys, "frozen", False):
    APP_DIR = Path(sys.executable).resolve().parent
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))
else:
    APP_DIR = Path(__file__).resolve().parent.parent
    BUNDLE_DIR = APP_DIR

if os.name == "nt":
    _local_app_data = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    APP_DATA_DIR = _local_app_data / "Rorishper"
else:
    APP_DATA_DIR = Path.home() / ".local" / "share" / "rorishper"

LLM_RUNTIME_DIR = APP_DATA_DIR / "runtime" / "llama.cpp"
LLM_MODELS_DIR = APP_DATA_DIR / "models" / "llm"
DOWNLOADS_CACHE_DIR = APP_DATA_DIR / "downloads"

CONFIG_PATH = APP_DIR / "settings.json"
CONFIG_V1_BACKUP_PATH = APP_DIR / "settings.v1.backup.json"
CONFIG_V2_BACKUP_PATH = APP_DIR / "settings.v2.backup.json"
DICTIONARY_PATH = APP_DIR / "dictionary.json"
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

OPERATING_MODES: tuple[tuple[str, str], ...] = (
    ("instant", "Instant Dictation"),
    ("smart", "Smart Dictation"),
)

LLM_BACKENDS: tuple[tuple[str, str], ...] = (
    ("llama_cpp", "Local · Built-in llama.cpp"),
    ("ollama", "Local · Ollama (Optional)"),
    ("cloud", "Cloud · OpenAI-compatible API"),
    ("disabled", "Disabled"),
)

LLM_UNLOAD_POLICIES: tuple[tuple[str, str], ...] = (
    ("immediate", "Unload immediately after paste"),
    ("idle_60s", "Unload after 60s idle"),
    ("keep_if_free", "Keep loaded if VRAM is free"),
)

# Quantized GGUF model catalog curated for 8 GB VRAM GPUs
LLM_MODELS: dict[str, dict] = {
    "qwen3-4b-q4_k_m": {
        "label": "Qwen3 4B (Q4_K_M · Best)",
        "repo_id": "Qwen/Qwen3-4B-GGUF",
        "filename": "Qwen3-4B-Q4_K_M.gguf",
        "size_mb": 2500,
        "est_vram_mb": 3200,
        "description": "Balanced English, Hindi, and Hinglish refinement with strong instruction following.",
    },
    "qwen3-1.7b-q4_k_m": {
        "label": "Qwen3 1.7B (Q8_0 · Fast)",
        "repo_id": "Qwen/Qwen3-1.7B-GGUF",
        "filename": "Qwen3-1.7B-Q8_0.gguf",
        "size_mb": 1830,
        "est_vram_mb": 2300,
        "description": "Fast, lightweight Qwen3 model with lower VRAM footprint.",
    },
    "qwen2.5-3b-q4_k_m": {
        "label": "Qwen2.5 3B (Q4_K_M)",
        "repo_id": "Qwen/Qwen2.5-3B-Instruct-GGUF",
        "filename": "qwen2.5-3b-instruct-q4_k_m.gguf",
        "size_mb": 1930,
        "est_vram_mb": 2600,
        "description": "Compact instruction-tuned alternative model.",
    },
}

THEME_MODES: tuple[tuple[str, str], ...] = (
    ("dark", "Dark Mode"),
    ("light", "Light Mode"),
)

CREATIVE_GPU_APPS: frozenset[str] = frozenset({
    "adobe premiere pro.exe",
    "adobe media encoder.exe",
    "afterfx.exe",
    "resolve.exe",
    "blender.exe",
})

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
    "theme_mode": "dark",
    "language": "auto",
    "operating_mode": "smart",
    "live_preview_refine": True,
    "llm_backend": "llama_cpp",
    "llm_model": "qwen3-4b-q4_k_m",
    "llm_unload_policy": "idle_60s",
    "gpu_vram_budget_mb": 3584,
    "gpu_util_threshold_pct": 75,
    "max_cpu_threads": 4,
    "allow_ai_on_battery": False,
    "battery_threshold_pct": 25,
    "disable_llm_on_battery_saver": True,
    "cpu_only_on_battery": False,
    "context_awareness_enabled": True,
    "offline_only": False,
    "onboarding_completed": False,
    "ollama_url": "http://127.0.0.1:11434",
    "ollama_model": "qwen3:4b",
    "cloud_api_url": "https://api.openai.com/v1",
    "cloud_api_key": "",
    "cloud_model": "gpt-4o-mini",
}

CONFIG_SCHEMA_VERSION = 3
