"""Shared constants, supported configurations, and file paths for Rorishper."""

from __future__ import annotations

import os
import sys
from pathlib import Path

if getattr(sys, "frozen", False):
    APP_DIR = Path(sys.executable).resolve().parent
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))
else:
    APP_DIR = Path(__file__).resolve().parent.parent
    BUNDLE_DIR = APP_DIR

if os.name == "nt":
    _local_app_data = Path(
        os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")
    )
    APP_DATA_DIR = _local_app_data / "Rorishper"
else:
    APP_DATA_DIR = Path.home() / ".local" / "share" / "rorishper"

LLM_RUNTIME_DIR = APP_DATA_DIR / "runtime" / "llama.cpp"
LLM_MODELS_DIR = APP_DATA_DIR / "models" / "llm"
DOWNLOADS_CACHE_DIR = APP_DATA_DIR / "downloads"

CONFIG_PATH = APP_DIR / "settings.json"
CONFIG_V1_BACKUP_PATH = APP_DIR / "settings.v1.backup.json"
CONFIG_V2_BACKUP_PATH = APP_DIR / "settings.v2.backup.json"
CONFIG_V3_BACKUP_PATH = APP_DIR / "settings.v3.backup.json"
DICTIONARY_PATH = APP_DIR / "dictionary.json"
HISTORY_PATH = APP_DATA_DIR / "history.json"
VERSION_FILE = (
    APP_DIR / "version.json"
    if (APP_DIR / "version.json").exists()
    else BUNDLE_DIR / "version.json"
)
REQUIREMENTS_FILE = APP_DIR / "requirements.txt"
ICONS_DIR = (
    BUNDLE_DIR / "icons" if (BUNDLE_DIR / "icons").is_dir() else APP_DIR / "icons"
)
RESOURCES_DIR = (
    BUNDLE_DIR / "resources"
    if (BUNDLE_DIR / "resources").is_dir()
    else APP_DIR / "resources"
)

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
    "Liquid Prism",
    "Crystal Notch",
    "Pulse Ring",
    "Glass Bar",
)

OVERLAY_BG_STYLES: tuple[tuple[str, str], ...] = (
    ("liquid", "Liquid Crystal"),
    ("acrylic", "Frosted Acrylic"),
    ("frosted", "Frosted Glass"),
    ("translucent", "Translucent"),
    ("solid", "Solid Surface"),
)

GLASS_STYLES: tuple[tuple[str, str], ...] = (
    ("liquid", "Liquid"),
    ("acrylic", "Acrylic"),
    ("crystal", "Crystal"),
    ("solid", "Matte"),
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
    ("dark", "Dark"),
    ("light", "Light"),
    ("system", "System"),
)

TRIGGER_MODES: tuple[tuple[str, str], ...] = (
    ("push_to_talk", "Push-to-Talk"),
    ("toggle_to_talk", "Toggle-to-Talk"),
)

UI_DENSITIES: tuple[tuple[str, str], ...] = (
    ("comfortable", "Comfortable"),
    ("compact", "Compact"),
)

CORNER_RADIUS_PRESETS: tuple[tuple[str, str], ...] = (
    ("sharp", "Sharp (6px)"),
    ("balanced", "Balanced (10px)"),
    ("soft", "Soft (14px)"),
)

SIDEBAR_MODES: tuple[tuple[str, str], ...] = (
    ("expanded", "Expanded"),
    ("compact", "Compact Rail"),
    ("hidden", "Hidden"),
)

HISTORY_RETENTION_OPTIONS: tuple[tuple[str, str], ...] = (
    ("session", "Session Only (Cleared on Exit)"),
    ("7d", "Keep 7 Days Locally"),
    ("30d", "Keep 30 Days Locally"),
    ("forever", "Keep Forever Locally"),
)

ACCENT_PRESETS: tuple[tuple[str, str], ...] = (
    ("Aurora Indigo", "#7C6CF0"),
    ("Prismatic Cyan", "#38BDF8"),
    ("Cobalt Ice", "#4F8EF7"),
    ("Emerald Glass", "#22C58B"),
    ("Violet Quartz", "#A855F7"),
    ("Rose Quartz", "#F472B6"),
    ("Amber Prism", "#F5A623"),
    ("Slate Mono", "#8B95AE"),
)

DEFAULT_COMMAND_PALETTE_HOTKEY: list[str] = ["ctrl", "shift", "space"]

DEFAULT_FLOATING_WIDGETS: dict[str, dict] = {
    "dictation_indicator": {
        "enabled": True,
        "visibility_mode": "active_only",  # "active_only" | "always" | "hidden"
        "style": "Aurora Pill",
        "position_anchor": "bottom_center",
        "custom_pos": None,
        "screen_name": "",
        "scale": 1.0,
        "opacity": 0.96,
        "always_on_top": True,
        "show_border": True,
        "background_style": "liquid",  # "liquid" | "acrylic" | "frosted" | "solid" | "translucent"
        "accent_color": "",  # empty = follow app accent
        "animation_style": "",  # empty = follow app animation style
        "compact_mode": False,
        "click_through": True,
        "elements": {
            "visualizer": True,
            "status_text": True,
            "timer": True,
        },
    },
}

CREATIVE_GPU_APPS: frozenset[str] = frozenset(
    {
        "adobe premiere pro.exe",
        "adobe media encoder.exe",
        "afterfx.exe",
        "resolve.exe",
        "blender.exe",
    }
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
    # Schema v4 additions
    "trigger_mode": "push_to_talk",
    "hold_delay_ms": 150,
    "input_device_index": None,
    "auto_punctuation": True,
    "refinement_enabled": True,
    "refinement_custom_instructions": "",
    "refinement_system_prompt_override": "",
    "refinement_temperature": 0.1,
    "refinement_max_tokens": 512,
    "refinement_remove_fillers": True,
    "refinement_fix_backtracking": True,
    "refinement_auto_format_lists": True,
    "history_retention": "session",
    "accent_color": "#7C6CF0",
    "glass_style": "liquid",
    "glass_intensity": 72,
    "ambient_aurora": True,
    "specular_highlights": True,
    "ui_density": "comfortable",
    "corner_radius": "balanced",
    "font_size_pt": 10.0,
    "font_family": "auto",
    "sidebar_mode": "expanded",
    "reduced_motion": False,
    "command_palette_hotkey": list(DEFAULT_COMMAND_PALETTE_HOTKEY),
    "command_palette_global_enabled": False,
    "floating_widgets": DEFAULT_FLOATING_WIDGETS,
}

CONFIG_SCHEMA_VERSION = 4
