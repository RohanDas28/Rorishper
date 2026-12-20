"""Settings layer, key normalization, and v1 -> v2 migration for Rorishper."""

from __future__ import annotations

import json
import logging
import os
import shutil
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from rorishper.constants import (
    ANIMATION_STYLES,
    CONFIG_PATH,
    CONFIG_SCHEMA_VERSION,
    CONFIG_V1_BACKUP_PATH,
    CONFIG_V2_BACKUP_PATH,
    CONFIG_V3_BACKUP_PATH,
    CORNER_RADIUS_PRESETS,
    DEFAULT_COMMAND_PALETTE_HOTKEY,
    DEFAULT_FLOATING_WIDGETS,
    DEFAULT_HOTKEY,
    DEFAULTS,
    GLASS_STYLES,
    HISTORY_RETENTION_OPTIONS,
    LANGUAGE_OPTIONS,
    LLM_BACKENDS,
    LLM_MODELS,
    LLM_UNLOAD_POLICIES,
    OPERATING_MODES,
    OVERLAY_BG_STYLES,
    OVERLAY_POSITIONS,
    OVERLAY_STYLES,
    SIDEBAR_MODES,
    THEME_MODES,
    TRIGGER_MODES,
    UI_DENSITIES,
    WHISPER_MODELS,
)

# Virtual-key table matching v1.1.1 Windows GetAsyncKeyState semantics
VK_MAP: dict[str, list[int]] = {
    "ctrl": [0x11, 0xA2, 0xA3],
    "ctrl_l": [0xA2],
    "ctrl_r": [0xA3],
    "shift": [0x10, 0xA0, 0xA1],
    "shift_l": [0xA0],
    "shift_r": [0xA1],
    "alt": [0x12, 0xA4, 0xA5],
    "alt_l": [0xA4],
    "alt_r": [0xA5],
    "win": [0x5B, 0x5C],
    "cmd": [0x5B, 0x5C],
    "space": [0x20],
    "caps_lock": [0x14],
    "tab": [0x09],
    "enter": [0x0D],
    "escape": [0x1B],
    "esc": [0x1B],
    "backspace": [0x08],
    "insert": [0x2D],
    "delete": [0x2E],
    "home": [0x24],
    "end": [0x23],
    "page_up": [0x21],
    "page_down": [0x22],
    "up": [0x26],
    "down": [0x28],
    "left": [0x25],
    "right": [0x27],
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
CAPTURE_VK_TO_TOKEN: dict[int, str] = {
    0xA2: "ctrl",
    0xA3: "ctrl",
    0xA0: "shift",
    0xA1: "shift",
    0xA4: "alt",
    0xA5: "alt",
    0x5B: "win",
    0x5C: "win",
    0x5D: "menu",
    0x08: "backspace",
    0x09: "tab",
    0x0D: "enter",
    0x13: "pause",
    0x14: "caps_lock",
    0x1B: "escape",
    0x20: "space",
    0x21: "page_up",
    0x22: "page_down",
    0x23: "end",
    0x24: "home",
    0x25: "left",
    0x26: "up",
    0x27: "right",
    0x28: "down",
    0x2C: "print_screen",
    0x2D: "insert",
    0x2E: "delete",
    0x6A: "numpad_mul",
    0x6B: "numpad_add",
    0x6D: "numpad_sub",
    0x6E: "numpad_dec",
    0x6F: "numpad_div",
    0x90: "num_lock",
    0x91: "scroll_lock",
    0xA6: "browser_back",
    0xA7: "browser_forward",
    0xA8: "browser_refresh",
    0xA9: "browser_stop",
    0xAA: "browser_search",
    0xAB: "browser_favorites",
    0xAC: "browser_home",
    0xAD: "volume_mute",
    0xAE: "volume_down",
    0xAF: "volume_up",
    0xB0: "media_next",
    0xB1: "media_prev",
    0xB2: "media_stop",
    0xB3: "media_play_pause",
    0xBA: ";",
    0xBB: "=",
    0xBC: ",",
    0xBD: "-",
    0xBE: ".",
    0xBF: "/",
    0xC0: "`",
    0xDB: "[",
    0xDC: "\\",
    0xDD: "]",
    0xDE: "'",
    0xE2: "oem_102",
}
for _i in range(1, 25):
    CAPTURE_VK_TO_TOKEN[0x6F + _i] = f"f{_i}"
for _c in range(ord("a"), ord("z") + 1):
    CAPTURE_VK_TO_TOKEN[0x41 + (_c - ord("a"))] = chr(_c)
for _d in range(10):
    CAPTURE_VK_TO_TOKEN[0x30 + _d] = str(_d)
    CAPTURE_VK_TO_TOKEN[0x60 + _d] = f"numpad_{_d}"


def normalize_key_token(token: str) -> str:
    """Normalize persisted or legacy key tokens into canonical VK_MAP keys."""
    tok = str(token).strip()
    if len(tok) >= 3 and (
        (tok.startswith("'") and tok.endswith("'"))
        or (tok.startswith('"') and tok.endswith('"'))
    ):
        tok = tok[1:-1]
    tok_low = tok.lower().strip()
    if tok_low.startswith("key."):
        tok_low = tok_low[4:]
    if len(tok_low) == 1 and 1 <= ord(tok_low) <= 26:
        return chr(ord("a") + ord(tok_low) - 1)
    if tok_low.startswith("\\x") and len(tok_low) == 4:
        try:
            code = int(tok_low[2:], 16)
            if 1 <= code <= 26:
                return chr(ord("a") + code - 1)
        except ValueError as exc:
            logging.getLogger(__name__).debug(
                "Invalid hex escape key token %r: %s", tok_low, exc
            )
    aliases = {
        "cmd": "win",
        "cmd_l": "win",
        "cmd_r": "win",
        "win_l": "win",
        "win_r": "win",
        "esc": "escape",
        "return": "enter",
        "control": "ctrl",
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


def sort_hotkey_tokens(tokens: set[str] | list[str]) -> list[str]:
    """Order shortcut tokens predictably (modifiers first, then alphabetical)."""
    mod_order = {
        "ctrl": 0,
        "ctrl_l": 0,
        "ctrl_r": 0,
        "alt": 1,
        "alt_l": 1,
        "alt_r": 1,
        "shift": 2,
        "shift_l": 2,
        "shift_r": 2,
        "win": 3,
    }
    normalized = {normalize_key_token(k) for k in tokens if str(k).strip()}
    return sorted(normalized, key=lambda k: (mod_order.get(k, 10), k))


def _coerce_bool(val: Any, default: bool) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(val)
    if isinstance(val, str):
        low = val.strip().lower()
        if low in ("true", "1", "yes", "on"):
            return True
        if low in ("false", "0", "no", "off"):
            return False
    return default


def _normalize_hotkey_value(raw_hotkey: Any) -> list[str]:
    if isinstance(raw_hotkey, str):
        parts = [p.strip() for p in raw_hotkey.replace("+", " ").split() if p.strip()]
        if not parts:
            return list(DEFAULT_HOTKEY)
        if (
            len(parts) == 1
            and "ctrl" in parts[0].lower()
            and parts[0].lower() not in ("ctrl", "ctrl_l", "ctrl_r")
        ):
            return ["ctrl"]
        normalized = sort_hotkey_tokens(parts)
        return normalized or list(DEFAULT_HOTKEY)
    if isinstance(raw_hotkey, (list, tuple, set)):
        normalized = sort_hotkey_tokens([str(k) for k in raw_hotkey if str(k).strip()])
        return normalized or list(DEFAULT_HOTKEY)
    return list(DEFAULT_HOTKEY)


def _normalize_animation_style(raw_style: Any) -> str:
    if isinstance(raw_style, str):
        if raw_style in ANIMATION_STYLES:
            return raw_style
        low = raw_style.strip().lower()
        if "bar" in low or "capsule" in low:
            return "Glowing Bars (Capsule)"
        if "ribbon" in low or "neon" in low:
            return "Fluid Ribbon (Neon Wave)"
        if "wave" in low or "audio" in low:
            return "Waveform (Audio-style)"
    return "Waveform (Audio-style)"


def _normalize_language(raw_lang: Any) -> str:
    valid_codes = {code for code, _ in LANGUAGE_OPTIONS}
    if isinstance(raw_lang, str):
        low = raw_lang.strip().lower()
        if low in valid_codes:
            return low
        if low in ("english",):
            return "en"
        if low in ("hindi",):
            return "hi"
    return "auto"


def _normalize_overlay_style(raw_style: Any) -> str:
    if isinstance(raw_style, str):
        if raw_style in OVERLAY_STYLES:
            return raw_style
        low = raw_style.strip().lower()
        if "compact" in low or "micro" in low:
            return "Compact Capsule"
        if "dock" in low or "spectrum" in low:
            return "Spectrum Dock"
        if "orb" in low or "halo" in low:
            return "Halo Orb"
        if "prism" in low or "liquid" in low:
            return "Liquid Prism"
        if "notch" in low or "island" in low:
            return "Crystal Notch"
        if "ring" in low or "pulse" in low:
            return "Pulse Ring"
        if "glass bar" in low or "cinema" in low or "bar" in low:
            return "Glass Bar"
    return "Aurora Pill"


def _normalize_overlay_position(raw_pos: Any) -> str:
    valid = {code for code, _ in OVERLAY_POSITIONS}
    if isinstance(raw_pos, str):
        low = raw_pos.strip().lower()
        if low in valid:
            return low
    return "bottom_center"


def _normalize_choice(raw_val: Any, valid_codes: set[str], default: str) -> str:
    if isinstance(raw_val, str):
        low = raw_val.strip().lower()
        if low in valid_codes:
            return low
    return default


def _coerce_int(val: Any, default: int, min_val: int, max_val: int) -> int:
    try:
        num = int(val)
    except (TypeError, ValueError):
        return default
    return max(min_val, min(max_val, num))


def _coerce_float(val: Any, default: float, min_val: float, max_val: float) -> float:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    return max(min_val, min(max_val, num))


def _normalize_hex_color(val: Any, default: str) -> str:
    if isinstance(val, str):
        s = val.strip()
        if len(s) == 7 and s.startswith("#"):
            try:
                int(s[1:], 16)
                return s.upper()
            except ValueError:
                return default
    return default


def _normalize_floating_widgets(
    raw: Any, legacy_show: bool, legacy_style: str, legacy_pos: str
) -> dict[str, dict[str, Any]]:
    result = deepcopy(DEFAULT_FLOATING_WIDGETS)
    had_dict_cfg = isinstance(raw, dict) and isinstance(
        raw.get("dictation_indicator"), dict
    )
    if isinstance(raw, dict):
        for wid, defaults in DEFAULT_FLOATING_WIDGETS.items():
            src = raw.get(wid)
            if not isinstance(src, dict):
                continue
            dst = result[wid]
            if "enabled" in src:
                dst["enabled"] = _coerce_bool(
                    src.get("enabled"), bool(defaults["enabled"])
                )
            vis = (
                str(src.get("visibility_mode", defaults["visibility_mode"]))
                .strip()
                .lower()
            )
            if vis in ("active_only", "always", "hidden"):
                dst["visibility_mode"] = vis
            if "style" in defaults and "style" in src:
                dst["style"] = _normalize_overlay_style(src.get("style"))
            if "position_anchor" in src:
                dst["position_anchor"] = _normalize_choice(
                    src.get("position_anchor"),
                    {"bottom_center", "top_center", "bottom_right", "custom"},
                    str(defaults["position_anchor"]),
                )
            pos = src.get("custom_pos")
            if isinstance(pos, (list, tuple)) and len(pos) == 2:
                try:
                    dst["custom_pos"] = [int(pos[0]), int(pos[1])]
                except (TypeError, ValueError):
                    dst["custom_pos"] = None
            elif pos is None:
                dst["custom_pos"] = None
            dst["screen_name"] = str(src.get("screen_name", "") or "")
            dst["scale"] = round(
                _coerce_float(src.get("scale"), float(defaults["scale"]), 0.75, 1.5), 2
            )
            dst["opacity"] = round(
                _coerce_float(src.get("opacity"), float(defaults["opacity"]), 0.4, 1.0),
                2,
            )
            dst["always_on_top"] = _coerce_bool(
                src.get("always_on_top"), bool(defaults["always_on_top"])
            )
            dst["show_border"] = _coerce_bool(
                src.get("show_border"), bool(defaults["show_border"])
            )
            bg = (
                str(src.get("background_style", defaults["background_style"]))
                .strip()
                .lower()
            )
            if bg in _VALID_OVERLAY_BGS:
                dst["background_style"] = bg
            accent_raw = str(src.get("accent_color", "") or "").strip()
            dst["accent_color"] = (
                _normalize_hex_color(accent_raw, "") if accent_raw else ""
            )
            if "animation_style" in defaults:
                anim_raw = str(src.get("animation_style", "") or "").strip()
                dst["animation_style"] = (
                    _normalize_animation_style(anim_raw) if anim_raw else ""
                )
            dst["compact_mode"] = _coerce_bool(
                src.get("compact_mode"), bool(defaults["compact_mode"])
            )
            dst["click_through"] = _coerce_bool(
                src.get("click_through"), bool(defaults["click_through"])
            )
            if isinstance(src.get("elements"), dict):
                for ek, ev in defaults["elements"].items():
                    dst["elements"][ek] = _coerce_bool(
                        src["elements"].get(ek), bool(ev)
                    )

    if not had_dict_cfg:
        ind = result["dictation_indicator"]
        ind["enabled"] = legacy_show
        ind["visibility_mode"] = "active_only" if legacy_show else "hidden"
        ind["style"] = legacy_style
        ind["position_anchor"] = legacy_pos
    return result


_VALID_MODES = {code for code, _ in OPERATING_MODES}
_VALID_BACKENDS = {code for code, _ in LLM_BACKENDS}
_VALID_UNLOAD_POLICIES = {code for code, _ in LLM_UNLOAD_POLICIES}
_VALID_LLM_MODELS = set(LLM_MODELS.keys())
_VALID_THEMES = {code for code, _ in THEME_MODES}
_VALID_TRIGGERS = {code for code, _ in TRIGGER_MODES}
_VALID_DENSITIES = {code for code, _ in UI_DENSITIES}
_VALID_RADII = {code for code, _ in CORNER_RADIUS_PRESETS}
_VALID_SIDEBAR_MODES = {code for code, _ in SIDEBAR_MODES}
_VALID_RETENTIONS = {code for code, _ in HISTORY_RETENTION_OPTIONS}
_VALID_GLASS_STYLES = {code for code, _ in GLASS_STYLES}
_VALID_OVERLAY_BGS = {code for code, _ in OVERLAY_BG_STYLES}


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp_path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError as exc:
                logging.getLogger(__name__).debug(
                    "Failed to remove temp file %s: %s", tmp_path, exc
                )


@dataclass
class MigrationReport:
    """Summary of what happened when loading and migrating settings."""

    migrated: bool = False
    backup_created: bool = False
    backup_path: Path | None = None
    warnings: list[str] = field(default_factory=list)


class SettingsManager:
    """Loads, validates, migrates, and atomically persists Rorishper settings."""

    def __init__(
        self, config_path: Path | None = None, backup_path: Path | None = None
    ):
        self.config_path = Path(config_path) if config_path else CONFIG_PATH
        self.backup_path = Path(backup_path) if backup_path else CONFIG_V1_BACKUP_PATH
        self._data: dict[str, Any] = deepcopy(DEFAULTS)
        self.last_migration = MigrationReport()
        self.load()

    def load(self) -> dict[str, Any]:
        """Load settings.json, migrating legacy v1.x files safely with a backup."""
        report = MigrationReport()
        if not self.config_path.is_file():
            self._data = deepcopy(DEFAULTS)
            self._data["config_version"] = CONFIG_SCHEMA_VERSION
            self.last_migration = report
            return self.as_dict()

        try:
            raw_text = self.config_path.read_text(encoding="utf-8")
            saved = json.loads(raw_text)
            if not isinstance(saved, dict):
                raise ValueError("settings.json root must be a JSON object")
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            report.warnings.append(
                f"Could not parse existing settings.json ({exc}); preserving backup and using defaults"
            )
            try:
                corrupt_bak = self.config_path.with_name("settings.corrupt.backup.json")
                if not corrupt_bak.exists() and self.config_path.is_file():
                    shutil.copy2(self.config_path, corrupt_bak)
                    report.backup_created = True
                    report.backup_path = corrupt_bak
            except OSError as exc:
                logging.getLogger(__name__).debug(
                    "Failed to backup corrupt settings %s: %s", corrupt_bak, exc
                )
            self._data = deepcopy(DEFAULTS)
            self._data["config_version"] = CONFIG_SCHEMA_VERSION
            self.last_migration = report
            return self.as_dict()

        prev_schema = saved.get("config_version")
        needs_migration = (
            not isinstance(prev_schema, int) or prev_schema < CONFIG_SCHEMA_VERSION
        )

        if needs_migration:
            try:
                if not isinstance(prev_schema, int) or prev_schema < 2:
                    bak_target = self.backup_path
                elif prev_schema == 2:
                    bak_target = self.config_path.with_name(CONFIG_V2_BACKUP_PATH.name)
                else:
                    bak_target = self.config_path.with_name(CONFIG_V3_BACKUP_PATH.name)
                if not bak_target.exists():
                    shutil.copy2(self.config_path, bak_target)
                    report.backup_created = True
                    report.backup_path = bak_target
            except OSError as exc:
                report.warnings.append(f"Could not back up previous settings: {exc}")

        merged = deepcopy(DEFAULTS)
        # Preserve every user key, including custom or legacy keys like model_paths
        for key, value in saved.items():
            merged[key] = value

        merged["hotkey"] = _normalize_hotkey_value(merged.get("hotkey"))
        model_val = str(merged.get("model", "") or "").strip()
        merged["model"] = model_val or DEFAULTS["model"]
        merged["paste"] = _coerce_bool(merged.get("paste"), DEFAULTS["paste"])
        merged["idle_unload"] = _coerce_bool(
            merged.get("idle_unload"), DEFAULTS["idle_unload"]
        )
        merged["show_overlay"] = _coerce_bool(
            merged.get("show_overlay"), DEFAULTS["show_overlay"]
        )
        merged["animation_style"] = _normalize_animation_style(
            merged.get("animation_style")
        )
        merged["overlay_style"] = _normalize_overlay_style(merged.get("overlay_style"))
        merged["overlay_position"] = _normalize_overlay_position(
            merged.get("overlay_position")
        )
        merged["theme_mode"] = _normalize_choice(
            merged.get("theme_mode"), _VALID_THEMES, DEFAULTS["theme_mode"]
        )
        merged["language"] = _normalize_language(merged.get("language"))

        # Schema v3 fields
        merged["operating_mode"] = _normalize_choice(
            merged.get("operating_mode"), _VALID_MODES, DEFAULTS["operating_mode"]
        )
        merged["live_preview_refine"] = _coerce_bool(
            merged.get("live_preview_refine"), DEFAULTS["live_preview_refine"]
        )
        merged["llm_backend"] = _normalize_choice(
            merged.get("llm_backend"), _VALID_BACKENDS, DEFAULTS["llm_backend"]
        )
        merged["llm_model"] = _normalize_choice(
            merged.get("llm_model"), _VALID_LLM_MODELS, DEFAULTS["llm_model"]
        )
        merged["llm_unload_policy"] = _normalize_choice(
            merged.get("llm_unload_policy"),
            _VALID_UNLOAD_POLICIES,
            DEFAULTS["llm_unload_policy"],
        )
        merged["gpu_vram_budget_mb"] = _coerce_int(
            merged.get("gpu_vram_budget_mb"), DEFAULTS["gpu_vram_budget_mb"], 512, 16384
        )
        merged["gpu_util_threshold_pct"] = _coerce_int(
            merged.get("gpu_util_threshold_pct"),
            DEFAULTS["gpu_util_threshold_pct"],
            25,
            98,
        )
        merged["max_cpu_threads"] = _coerce_int(
            merged.get("max_cpu_threads"), DEFAULTS["max_cpu_threads"], 1, 32
        )
        merged["allow_ai_on_battery"] = _coerce_bool(
            merged.get("allow_ai_on_battery"), DEFAULTS["allow_ai_on_battery"]
        )
        merged["battery_threshold_pct"] = _coerce_int(
            merged.get("battery_threshold_pct"),
            DEFAULTS["battery_threshold_pct"],
            5,
            90,
        )
        merged["disable_llm_on_battery_saver"] = _coerce_bool(
            merged.get("disable_llm_on_battery_saver"),
            DEFAULTS["disable_llm_on_battery_saver"],
        )
        merged["cpu_only_on_battery"] = _coerce_bool(
            merged.get("cpu_only_on_battery"), DEFAULTS["cpu_only_on_battery"]
        )
        merged["context_awareness_enabled"] = _coerce_bool(
            merged.get("context_awareness_enabled"),
            DEFAULTS["context_awareness_enabled"],
        )
        merged["offline_only"] = _coerce_bool(
            merged.get("offline_only"), DEFAULTS["offline_only"]
        )
        merged["onboarding_completed"] = _coerce_bool(
            saved.get("onboarding_completed"),
            True,
        )

        # Schema v4 fields
        merged["trigger_mode"] = _normalize_choice(
            merged.get("trigger_mode"), _VALID_TRIGGERS, DEFAULTS["trigger_mode"]
        )
        merged["hold_delay_ms"] = _coerce_int(
            merged.get("hold_delay_ms"), DEFAULTS["hold_delay_ms"], 30, 600
        )
        dev_idx = merged.get("input_device_index")
        if dev_idx is not None:
            try:
                merged["input_device_index"] = int(dev_idx)
            except (TypeError, ValueError):
                merged["input_device_index"] = None
        merged["auto_punctuation"] = _coerce_bool(
            merged.get("auto_punctuation"), DEFAULTS["auto_punctuation"]
        )

        merged["refinement_enabled"] = _coerce_bool(
            merged.get("refinement_enabled"), DEFAULTS["refinement_enabled"]
        )
        merged["refinement_custom_instructions"] = str(
            merged.get("refinement_custom_instructions", "") or ""
        )
        merged["refinement_system_prompt_override"] = str(
            merged.get("refinement_system_prompt_override", "") or ""
        )
        merged["refinement_temperature"] = round(
            _coerce_float(
                merged.get("refinement_temperature"),
                DEFAULTS["refinement_temperature"],
                0.0,
                1.0,
            ),
            2,
        )
        merged["refinement_max_tokens"] = _coerce_int(
            merged.get("refinement_max_tokens"),
            DEFAULTS["refinement_max_tokens"],
            128,
            2048,
        )
        merged["refinement_remove_fillers"] = _coerce_bool(
            merged.get("refinement_remove_fillers"),
            DEFAULTS["refinement_remove_fillers"],
        )
        merged["refinement_fix_backtracking"] = _coerce_bool(
            merged.get("refinement_fix_backtracking"),
            DEFAULTS["refinement_fix_backtracking"],
        )
        merged["refinement_auto_format_lists"] = _coerce_bool(
            merged.get("refinement_auto_format_lists"),
            DEFAULTS["refinement_auto_format_lists"],
        )

        merged["history_retention"] = _normalize_choice(
            merged.get("history_retention"),
            _VALID_RETENTIONS,
            DEFAULTS["history_retention"],
        )
        merged["accent_color"] = _normalize_hex_color(
            merged.get("accent_color"), DEFAULTS["accent_color"]
        )
        merged["glass_style"] = _normalize_choice(
            merged.get("glass_style"), _VALID_GLASS_STYLES, DEFAULTS["glass_style"]
        )
        merged["glass_intensity"] = _coerce_int(
            merged.get("glass_intensity"), DEFAULTS["glass_intensity"], 20, 100
        )
        merged["ambient_aurora"] = _coerce_bool(
            merged.get("ambient_aurora"), DEFAULTS["ambient_aurora"]
        )
        merged["specular_highlights"] = _coerce_bool(
            merged.get("specular_highlights"), DEFAULTS["specular_highlights"]
        )
        merged["ui_density"] = _normalize_choice(
            merged.get("ui_density"), _VALID_DENSITIES, DEFAULTS["ui_density"]
        )
        merged["corner_radius"] = _normalize_choice(
            merged.get("corner_radius"), _VALID_RADII, DEFAULTS["corner_radius"]
        )
        merged["font_size_pt"] = round(
            _coerce_float(
                merged.get("font_size_pt"), DEFAULTS["font_size_pt"], 8.5, 13.0
            ),
            1,
        )
        merged["font_family"] = (
            str(merged.get("font_family", "auto") or "auto").strip() or "auto"
        )
        merged["sidebar_mode"] = _normalize_choice(
            merged.get("sidebar_mode"), _VALID_SIDEBAR_MODES, DEFAULTS["sidebar_mode"]
        )
        merged["reduced_motion"] = _coerce_bool(
            merged.get("reduced_motion"), DEFAULTS["reduced_motion"]
        )
        merged["command_palette_hotkey"] = _normalize_hotkey_value(
            merged.get("command_palette_hotkey") or DEFAULT_COMMAND_PALETTE_HOTKEY
        )
        merged["command_palette_global_enabled"] = _coerce_bool(
            merged.get("command_palette_global_enabled"),
            DEFAULTS["command_palette_global_enabled"],
        )
        merged["floating_widgets"] = _normalize_floating_widgets(
            saved.get("floating_widgets"),
            legacy_show=merged["show_overlay"],
            legacy_style=merged["overlay_style"],
            legacy_pos=merged["overlay_position"],
        )
        ind = merged["floating_widgets"]["dictation_indicator"]
        merged["show_overlay"] = bool(
            ind["enabled"] and ind["visibility_mode"] != "hidden"
        )
        merged["overlay_style"] = str(ind["style"])
        if ind["position_anchor"] in {c for c, _ in OVERLAY_POSITIONS}:
            merged["overlay_position"] = str(ind["position_anchor"])

        merged["config_version"] = CONFIG_SCHEMA_VERSION

        # Preserve explicit model_paths dict if present in user settings
        if "model_paths" in merged and not isinstance(merged["model_paths"], dict):
            del merged["model_paths"]

        self._data = merged
        if needs_migration:
            report.migrated = True
            self.save()

        self.last_migration = report
        return self.as_dict()

    def save(self) -> bool:
        """Persist current settings atomically without dropping unknown user keys."""
        try:
            payload = deepcopy(self._data)
            payload["config_version"] = CONFIG_SCHEMA_VERSION
            _atomic_write_json(self.config_path, payload)
            return True
        except OSError:
            return False

    def as_dict(self) -> dict[str, Any]:
        return deepcopy(self._data)

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    @staticmethod
    def _coerce_input_device(value: Any) -> int | None:
        if value is None or value == "":
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    _BOOL_FIELDS = frozenset(
        {
            "paste",
            "idle_unload",
            "show_overlay",
            "live_preview_refine",
            "allow_ai_on_battery",
            "disable_llm_on_battery_saver",
            "cpu_only_on_battery",
            "context_awareness_enabled",
            "offline_only",
            "onboarding_completed",
            "auto_punctuation",
            "refinement_enabled",
            "refinement_remove_fillers",
            "refinement_fix_backtracking",
            "refinement_auto_format_lists",
            "reduced_motion",
            "command_palette_global_enabled",
        }
    )

    _CHOICE_FIELDS: dict[str, tuple[set[str] | frozenset[str], str]] = {
        "theme_mode": (_VALID_THEMES, "theme_mode"),
        "operating_mode": (_VALID_MODES, "operating_mode"),
        "llm_backend": (_VALID_BACKENDS, "llm_backend"),
        "llm_model": (_VALID_LLM_MODELS, "llm_model"),
        "llm_unload_policy": (_VALID_UNLOAD_POLICIES, "llm_unload_policy"),
        "trigger_mode": (_VALID_TRIGGERS, "trigger_mode"),
        "history_retention": (_VALID_RETENTIONS, "history_retention"),
        "ui_density": (_VALID_DENSITIES, "ui_density"),
        "corner_radius": (_VALID_RADII, "corner_radius"),
        "sidebar_mode": (_VALID_SIDEBAR_MODES, "sidebar_mode"),
    }

    _INT_RANGES: dict[str, tuple[int, int]] = {
        "gpu_vram_budget_mb": (512, 16384),
        "gpu_util_threshold_pct": (25, 98),
        "max_cpu_threads": (1, 32),
        "battery_threshold_pct": (5, 90),
        "hold_delay_ms": (30, 600),
        "refinement_max_tokens": (128, 2048),
    }

    _CUSTOM_COERCERS: dict[str, Any] = {
        "hotkey": _normalize_hotkey_value,
        "command_palette_hotkey": _normalize_hotkey_value,
        "animation_style": _normalize_animation_style,
        "overlay_style": _normalize_overlay_style,
        "overlay_position": _normalize_overlay_position,
        "language": _normalize_language,
        "input_device_index": _coerce_input_device.__func__,
        "refinement_temperature": lambda v: round(
            _coerce_float(v, DEFAULTS["refinement_temperature"], 0.0, 1.0), 2
        ),
        "refinement_custom_instructions": lambda v: str(v or ""),
        "refinement_system_prompt_override": lambda v: str(v or ""),
        "accent_color": lambda v: _normalize_hex_color(v, DEFAULTS["accent_color"]),
        "font_size_pt": lambda v: round(
            _coerce_float(v, DEFAULTS["font_size_pt"], 8.5, 13.0), 1
        ),
        "font_family": lambda v: str(v or "auto").strip() or "auto",
        "model": lambda v: str(v or "").strip() or DEFAULTS["model"],
    }

    def _sync_indicator_mirror(self, key: str) -> None:
        fw = self._data.setdefault(
            "floating_widgets", deepcopy(DEFAULT_FLOATING_WIDGETS)
        )
        ind = fw.setdefault(
            "dictation_indicator",
            deepcopy(DEFAULT_FLOATING_WIDGETS["dictation_indicator"]),
        )

        def _from_widgets() -> None:
            self._data["show_overlay"] = bool(
                ind["enabled"] and ind["visibility_mode"] != "hidden"
            )
            self._data["overlay_style"] = str(ind["style"])
            if ind["position_anchor"] in {c for c, _ in OVERLAY_POSITIONS}:
                self._data["overlay_position"] = str(ind["position_anchor"])

        def _from_show() -> None:
            ind["enabled"] = self._data["show_overlay"]
            ind["visibility_mode"] = (
                "active_only" if self._data["show_overlay"] else "hidden"
            )

        mirrors = {
            "floating_widgets": _from_widgets,
            "show_overlay": _from_show,
            "overlay_style": lambda: ind.__setitem__(
                "style", self._data["overlay_style"]
            ),
            "overlay_position": lambda: ind.__setitem__(
                "position_anchor", self._data["overlay_position"]
            ),
        }
        fn = mirrors.get(key)
        if fn is not None:
            fn()

    def update(self, **kwargs: Any) -> bool:
        for key, value in kwargs.items():
            if key == "floating_widgets":
                self._data["floating_widgets"] = _normalize_floating_widgets(
                    value,
                    legacy_show=self.show_overlay,
                    legacy_style=self.overlay_style,
                    legacy_pos=self.overlay_position,
                )
            elif key in self._CUSTOM_COERCERS:
                self._data[key] = self._CUSTOM_COERCERS[key](value)
            elif key in self._CHOICE_FIELDS:
                valid, default_key = self._CHOICE_FIELDS[key]
                self._data[key] = _normalize_choice(value, valid, DEFAULTS[default_key])
            elif key in self._INT_RANGES:
                lo, hi = self._INT_RANGES[key]
                self._data[key] = _coerce_int(value, DEFAULTS[key], lo, hi)
            elif key in self._BOOL_FIELDS:
                self._data[key] = _coerce_bool(value, bool(DEFAULTS.get(key, True)))
            else:
                self._data[key] = value

            if key in (
                "floating_widgets",
                "show_overlay",
                "overlay_style",
                "overlay_position",
            ):
                self._sync_indicator_mirror(key)
        return self.save()

    @property
    def hotkey(self) -> list[str]:
        return list(self._data.get("hotkey", DEFAULT_HOTKEY))

    @property
    def model(self) -> str:
        return str(self._data.get("model", DEFAULTS["model"]))

    @property
    def model_paths(self) -> dict[str, str]:
        paths = self._data.get("model_paths")
        return dict(paths) if isinstance(paths, dict) else {}

    @property
    def paste(self) -> bool:
        return bool(self._data.get("paste", True))

    @property
    def idle_unload(self) -> bool:
        return bool(self._data.get("idle_unload", True))

    @property
    def show_overlay(self) -> bool:
        return bool(self._data.get("show_overlay", True))

    @property
    def animation_style(self) -> str:
        return str(self._data.get("animation_style", DEFAULTS["animation_style"]))

    @property
    def overlay_style(self) -> str:
        return str(self._data.get("overlay_style", DEFAULTS["overlay_style"]))

    @property
    def overlay_position(self) -> str:
        return str(self._data.get("overlay_position", DEFAULTS["overlay_position"]))

    @property
    def theme_mode(self) -> str:
        return str(self._data.get("theme_mode", DEFAULTS["theme_mode"]))

    @property
    def language(self) -> str:
        return str(self._data.get("language", "auto"))

    @property
    def operating_mode(self) -> str:
        return str(self._data.get("operating_mode", DEFAULTS["operating_mode"]))

    @property
    def live_preview_refine(self) -> bool:
        return bool(
            self._data.get("live_preview_refine", DEFAULTS["live_preview_refine"])
        )

    @property
    def llm_backend(self) -> str:
        return str(self._data.get("llm_backend", DEFAULTS["llm_backend"]))

    @property
    def llm_model(self) -> str:
        return str(self._data.get("llm_model", DEFAULTS["llm_model"]))

    @property
    def llm_unload_policy(self) -> str:
        return str(self._data.get("llm_unload_policy", DEFAULTS["llm_unload_policy"]))

    @property
    def gpu_vram_budget_mb(self) -> int:
        return int(self._data.get("gpu_vram_budget_mb", DEFAULTS["gpu_vram_budget_mb"]))

    @property
    def gpu_util_threshold_pct(self) -> int:
        return int(
            self._data.get("gpu_util_threshold_pct", DEFAULTS["gpu_util_threshold_pct"])
        )

    @property
    def max_cpu_threads(self) -> int:
        return int(self._data.get("max_cpu_threads", DEFAULTS["max_cpu_threads"]))

    @property
    def allow_ai_on_battery(self) -> bool:
        return bool(
            self._data.get("allow_ai_on_battery", DEFAULTS["allow_ai_on_battery"])
        )

    @property
    def battery_threshold_pct(self) -> int:
        return int(
            self._data.get("battery_threshold_pct", DEFAULTS["battery_threshold_pct"])
        )

    @property
    def disable_llm_on_battery_saver(self) -> bool:
        return bool(
            self._data.get(
                "disable_llm_on_battery_saver", DEFAULTS["disable_llm_on_battery_saver"]
            )
        )

    @property
    def cpu_only_on_battery(self) -> bool:
        return bool(
            self._data.get("cpu_only_on_battery", DEFAULTS["cpu_only_on_battery"])
        )

    @property
    def context_awareness_enabled(self) -> bool:
        return bool(
            self._data.get(
                "context_awareness_enabled", DEFAULTS["context_awareness_enabled"]
            )
        )

    @property
    def offline_only(self) -> bool:
        return bool(self._data.get("offline_only", DEFAULTS["offline_only"]))

    @property
    def onboarding_completed(self) -> bool:
        return bool(self._data.get("onboarding_completed", True))

    @property
    def trigger_mode(self) -> str:
        return str(self._data.get("trigger_mode", DEFAULTS["trigger_mode"]))

    @property
    def hold_delay_ms(self) -> int:
        return int(self._data.get("hold_delay_ms", DEFAULTS["hold_delay_ms"]))

    @property
    def input_device_index(self) -> int | None:
        return self._data.get("input_device_index", None)

    @property
    def auto_punctuation(self) -> bool:
        return bool(self._data.get("auto_punctuation", True))

    @property
    def refinement_enabled(self) -> bool:
        return bool(self._data.get("refinement_enabled", True))

    @property
    def refinement_custom_instructions(self) -> str:
        return str(self._data.get("refinement_custom_instructions", ""))

    @property
    def refinement_system_prompt_override(self) -> str:
        return str(self._data.get("refinement_system_prompt_override", ""))

    @property
    def refinement_temperature(self) -> float:
        return float(
            self._data.get("refinement_temperature", DEFAULTS["refinement_temperature"])
        )

    @property
    def refinement_max_tokens(self) -> int:
        return int(
            self._data.get("refinement_max_tokens", DEFAULTS["refinement_max_tokens"])
        )

    @property
    def refinement_remove_fillers(self) -> bool:
        return bool(self._data.get("refinement_remove_fillers", True))

    @property
    def refinement_fix_backtracking(self) -> bool:
        return bool(self._data.get("refinement_fix_backtracking", True))

    @property
    def refinement_auto_format_lists(self) -> bool:
        return bool(self._data.get("refinement_auto_format_lists", True))

    @property
    def history_retention(self) -> str:
        return str(self._data.get("history_retention", DEFAULTS["history_retention"]))

    @property
    def accent_color(self) -> str:
        return str(self._data.get("accent_color", DEFAULTS["accent_color"]))

    @property
    def glass_style(self) -> str:
        return str(self._data.get("glass_style", DEFAULTS["glass_style"]))

    @property
    def glass_intensity(self) -> int:
        return int(self._data.get("glass_intensity", DEFAULTS["glass_intensity"]))

    @property
    def ambient_aurora(self) -> bool:
        return bool(self._data.get("ambient_aurora", DEFAULTS["ambient_aurora"]))

    @property
    def specular_highlights(self) -> bool:
        return bool(
            self._data.get("specular_highlights", DEFAULTS["specular_highlights"])
        )

    @property
    def ui_density(self) -> str:
        return str(self._data.get("ui_density", DEFAULTS["ui_density"]))

    @property
    def corner_radius(self) -> str:
        return str(self._data.get("corner_radius", DEFAULTS["corner_radius"]))

    @property
    def font_size_pt(self) -> float:
        return float(self._data.get("font_size_pt", DEFAULTS["font_size_pt"]))

    @property
    def font_family(self) -> str:
        return str(self._data.get("font_family", "auto"))

    @property
    def sidebar_mode(self) -> str:
        return str(self._data.get("sidebar_mode", DEFAULTS["sidebar_mode"]))

    @property
    def reduced_motion(self) -> bool:
        return bool(self._data.get("reduced_motion", False))

    @property
    def command_palette_hotkey(self) -> list[str]:
        return list(
            self._data.get("command_palette_hotkey", DEFAULT_COMMAND_PALETTE_HOTKEY)
        )

    @property
    def command_palette_global_enabled(self) -> bool:
        return bool(self._data.get("command_palette_global_enabled", False))

    @property
    def floating_widgets(self) -> dict[str, dict[str, Any]]:
        return deepcopy(self._data.get("floating_widgets", DEFAULT_FLOATING_WIDGETS))

    def get_widget_config(self, widget_id: str) -> dict[str, Any]:
        fw = self._data.get("floating_widgets") or DEFAULT_FLOATING_WIDGETS
        cfg = fw.get(widget_id) or DEFAULT_FLOATING_WIDGETS.get(widget_id, {})
        return deepcopy(cfg)

    def update_widget_config(self, widget_id: str, **updates: Any) -> bool:
        fw = self.floating_widgets
        cur = fw.get(widget_id) or deepcopy(DEFAULT_FLOATING_WIDGETS.get(widget_id, {}))
        for k, v in updates.items():
            if k == "elements" and isinstance(v, dict):
                cur.setdefault("elements", {}).update(v)
            else:
                cur[k] = v
        fw[widget_id] = cur
        return self.update(floating_widgets=fw)

    def get_animation_style_key(self) -> str:
        val = self.animation_style.lower()
        if "bar" in val or "capsule" in val:
            return "bars"
        if "ribbon" in val:
            return "ribbon"
        return "waveform"

    def get_overlay_style_key(self) -> str:
        val = self.overlay_style.lower()
        if "compact" in val:
            return "compact_capsule"
        if "dock" in val or "spectrum" in val:
            return "spectrum_dock"
        if "orb" in val or "halo" in val:
            return "halo_orb"
        if "prism" in val or "liquid" in val:
            return "liquid_prism"
        if "notch" in val or "island" in val:
            return "crystal_notch"
        if "ring" in val or "pulse" in val:
            return "pulse_ring"
        if "glass bar" in val or "cinema" in val:
            return "glass_bar"
        return "aurora_pill"

    @staticmethod
    def available_models(current_model: str | None = None) -> list[str]:
        models = list(WHISPER_MODELS)
        if current_model and current_model not in models:
            models.append(current_model)
        return models
