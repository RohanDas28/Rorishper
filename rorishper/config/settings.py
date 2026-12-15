"""Settings layer, key normalization, and v1 -> v2 migration for Rorishper."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import shutil
from typing import Any

from rorishper.constants import (
    ANIMATION_STYLES,
    CONFIG_PATH,
    CONFIG_SCHEMA_VERSION,
    CONFIG_V1_BACKUP_PATH,
    CONFIG_V2_BACKUP_PATH,
    DEFAULT_HOTKEY,
    DEFAULTS,
    LANGUAGE_OPTIONS,
    LLM_BACKENDS,
    LLM_MODELS,
    LLM_UNLOAD_POLICIES,
    OPERATING_MODES,
    OVERLAY_POSITIONS,
    OVERLAY_STYLES,
    THEME_MODES,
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
    mod_order = {"ctrl": 0, "ctrl_l": 0, "ctrl_r": 0, "alt": 1, "alt_l": 1, "alt_r": 1, "shift": 2, "shift_l": 2, "shift_r": 2, "win": 3}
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
        if len(parts) == 1 and "ctrl" in parts[0].lower() and parts[0].lower() not in ("ctrl", "ctrl_l", "ctrl_r"):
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


_VALID_MODES = {code for code, _ in OPERATING_MODES}
_VALID_BACKENDS = {code for code, _ in LLM_BACKENDS}
_VALID_UNLOAD_POLICIES = {code for code, _ in LLM_UNLOAD_POLICIES}
_VALID_LLM_MODELS = set(LLM_MODELS.keys())
_VALID_THEMES = {code for code, _ in THEME_MODES}


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


@dataclass
class MigrationReport:
    """Summary of what happened when loading and migrating settings."""

    migrated: bool = False
    backup_created: bool = False
    backup_path: Path | None = None
    warnings: list[str] = field(default_factory=list)


class SettingsManager:
    """Loads, validates, migrates, and atomically persists Rorishper settings."""

    def __init__(self, config_path: Path | None = None, backup_path: Path | None = None):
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
            report.warnings.append(f"Could not parse existing settings.json ({exc}); preserving backup and using defaults")
            try:
                corrupt_bak = self.config_path.with_name("settings.corrupt.backup.json")
                if not corrupt_bak.exists() and self.config_path.is_file():
                    shutil.copy2(self.config_path, corrupt_bak)
                    report.backup_created = True
                    report.backup_path = corrupt_bak
            except OSError:
                pass
            self._data = deepcopy(DEFAULTS)
            self._data["config_version"] = CONFIG_SCHEMA_VERSION
            self.last_migration = report
            return self.as_dict()

        prev_schema = saved.get("config_version")
        needs_migration = not isinstance(prev_schema, int) or prev_schema < CONFIG_SCHEMA_VERSION

        if needs_migration:
            try:
                is_v1 = not isinstance(prev_schema, int) or prev_schema < 2
                bak_target = self.backup_path if is_v1 else self.config_path.with_name(CONFIG_V2_BACKUP_PATH.name)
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
        merged["idle_unload"] = _coerce_bool(merged.get("idle_unload"), DEFAULTS["idle_unload"])
        merged["show_overlay"] = _coerce_bool(merged.get("show_overlay"), DEFAULTS["show_overlay"])
        merged["animation_style"] = _normalize_animation_style(merged.get("animation_style"))
        merged["overlay_style"] = _normalize_overlay_style(merged.get("overlay_style"))
        merged["overlay_position"] = _normalize_overlay_position(merged.get("overlay_position"))
        merged["theme_mode"] = _normalize_choice(merged.get("theme_mode"), _VALID_THEMES, DEFAULTS["theme_mode"])
        merged["language"] = _normalize_language(merged.get("language"))

        # Schema v3 fields
        merged["operating_mode"] = _normalize_choice(merged.get("operating_mode"), _VALID_MODES, DEFAULTS["operating_mode"])
        merged["live_preview_refine"] = _coerce_bool(merged.get("live_preview_refine"), DEFAULTS["live_preview_refine"])
        merged["llm_backend"] = _normalize_choice(merged.get("llm_backend"), _VALID_BACKENDS, DEFAULTS["llm_backend"])
        merged["llm_model"] = _normalize_choice(merged.get("llm_model"), _VALID_LLM_MODELS, DEFAULTS["llm_model"])
        merged["llm_unload_policy"] = _normalize_choice(merged.get("llm_unload_policy"), _VALID_UNLOAD_POLICIES, DEFAULTS["llm_unload_policy"])
        merged["gpu_vram_budget_mb"] = _coerce_int(merged.get("gpu_vram_budget_mb"), DEFAULTS["gpu_vram_budget_mb"], 512, 16384)
        merged["gpu_util_threshold_pct"] = _coerce_int(merged.get("gpu_util_threshold_pct"), DEFAULTS["gpu_util_threshold_pct"], 25, 98)
        merged["max_cpu_threads"] = _coerce_int(merged.get("max_cpu_threads"), DEFAULTS["max_cpu_threads"], 1, 32)
        merged["allow_ai_on_battery"] = _coerce_bool(merged.get("allow_ai_on_battery"), DEFAULTS["allow_ai_on_battery"])
        merged["battery_threshold_pct"] = _coerce_int(merged.get("battery_threshold_pct"), DEFAULTS["battery_threshold_pct"], 5, 90)
        merged["disable_llm_on_battery_saver"] = _coerce_bool(merged.get("disable_llm_on_battery_saver"), DEFAULTS["disable_llm_on_battery_saver"])
        merged["cpu_only_on_battery"] = _coerce_bool(merged.get("cpu_only_on_battery"), DEFAULTS["cpu_only_on_battery"])
        merged["context_awareness_enabled"] = _coerce_bool(merged.get("context_awareness_enabled"), DEFAULTS["context_awareness_enabled"])
        merged["offline_only"] = _coerce_bool(merged.get("offline_only"), DEFAULTS["offline_only"])
        merged["onboarding_completed"] = _coerce_bool(
            saved.get("onboarding_completed"),
            True,
        )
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

    def update(self, **kwargs: Any) -> bool:
        for key, value in kwargs.items():
            if key == "hotkey":
                self._data["hotkey"] = _normalize_hotkey_value(value)
            elif key == "animation_style":
                self._data["animation_style"] = _normalize_animation_style(value)
            elif key == "overlay_style":
                self._data["overlay_style"] = _normalize_overlay_style(value)
            elif key == "overlay_position":
                self._data["overlay_position"] = _normalize_overlay_position(value)
            elif key == "theme_mode":
                self._data["theme_mode"] = _normalize_choice(value, _VALID_THEMES, DEFAULTS["theme_mode"])
            elif key == "language":
                self._data["language"] = _normalize_language(value)
            elif key == "operating_mode":
                self._data[key] = _normalize_choice(value, _VALID_MODES, DEFAULTS["operating_mode"])
            elif key == "llm_backend":
                self._data[key] = _normalize_choice(value, _VALID_BACKENDS, DEFAULTS["llm_backend"])
            elif key == "llm_model":
                self._data[key] = _normalize_choice(value, _VALID_LLM_MODELS, DEFAULTS["llm_model"])
            elif key == "llm_unload_policy":
                self._data[key] = _normalize_choice(value, _VALID_UNLOAD_POLICIES, DEFAULTS["llm_unload_policy"])
            elif key == "gpu_vram_budget_mb":
                self._data[key] = _coerce_int(value, DEFAULTS[key], 512, 16384)
            elif key == "gpu_util_threshold_pct":
                self._data[key] = _coerce_int(value, DEFAULTS[key], 25, 98)
            elif key == "max_cpu_threads":
                self._data[key] = _coerce_int(value, DEFAULTS[key], 1, 32)
            elif key == "battery_threshold_pct":
                self._data[key] = _coerce_int(value, DEFAULTS[key], 5, 90)
            elif key in (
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
            ):
                self._data[key] = _coerce_bool(value, bool(DEFAULTS.get(key, True)))
            elif key == "model":
                model_val = str(value or "").strip()
                self._data["model"] = model_val or DEFAULTS["model"]
            else:
                self._data[key] = value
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
        return bool(self._data.get("live_preview_refine", DEFAULTS["live_preview_refine"]))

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
        return int(self._data.get("gpu_util_threshold_pct", DEFAULTS["gpu_util_threshold_pct"]))

    @property
    def max_cpu_threads(self) -> int:
        return int(self._data.get("max_cpu_threads", DEFAULTS["max_cpu_threads"]))

    @property
    def allow_ai_on_battery(self) -> bool:
        return bool(self._data.get("allow_ai_on_battery", DEFAULTS["allow_ai_on_battery"]))

    @property
    def battery_threshold_pct(self) -> int:
        return int(self._data.get("battery_threshold_pct", DEFAULTS["battery_threshold_pct"]))

    @property
    def disable_llm_on_battery_saver(self) -> bool:
        return bool(self._data.get("disable_llm_on_battery_saver", DEFAULTS["disable_llm_on_battery_saver"]))

    @property
    def cpu_only_on_battery(self) -> bool:
        return bool(self._data.get("cpu_only_on_battery", DEFAULTS["cpu_only_on_battery"]))

    @property
    def context_awareness_enabled(self) -> bool:
        return bool(self._data.get("context_awareness_enabled", DEFAULTS["context_awareness_enabled"]))

    @property
    def offline_only(self) -> bool:
        return bool(self._data.get("offline_only", DEFAULTS["offline_only"]))

    @property
    def onboarding_completed(self) -> bool:
        return bool(self._data.get("onboarding_completed", True))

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
        return "aurora_pill"

    @staticmethod
    def available_models(current_model: str | None = None) -> list[str]:
        models = list(WHISPER_MODELS)
        if current_model and current_model not in models:
            models.append(current_model)
        return models
