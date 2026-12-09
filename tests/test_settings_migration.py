"""Unit tests for SettingsManager, key normalization, and v1.x -> v2.0 settings migration."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from rorishper.config.settings import (
    SettingsManager,
    nice_key,
    normalize_key_token,
    sort_hotkey_tokens,
)
from rorishper.constants import ANIMATION_STYLES, CONFIG_SCHEMA_VERSION, DEFAULTS


class SettingsMigrationTests(unittest.TestCase):
    def test_v1_settings_migrated_and_backed_up_without_losing_preferences(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path = root / "settings.json"
            bak_path = root / "settings.v1.backup.json"

            v1_payload = {
                "hotkey": ["ctrl", "space"],
                "model": "small",
                "paste": False,
                "idle_unload": False,
                "show_overlay": True,
                "animation_style": "Fluid Ribbon (Neon Wave)",
                "auto_update": False,
                "language": "auto",
                "model_paths": {"small": "C:/custom/models/small"},
                "custom_user_flag": "keep-me",
            }
            cfg_path.write_text(json.dumps(v1_payload, indent=2), encoding="utf-8")

            mgr = SettingsManager(config_path=cfg_path, backup_path=bak_path)
            self.assertTrue(mgr.last_migration.migrated)
            self.assertTrue(mgr.last_migration.backup_created)
            self.assertTrue(bak_path.is_file())

            # Original backup untouched
            bak_data = json.loads(bak_path.read_text(encoding="utf-8"))
            self.assertNotIn("config_version", bak_data)
            self.assertEqual(bak_data["model"], "small")

            # Migrated settings preserved all values + added schema version
            self.assertEqual(mgr.get("config_version"), CONFIG_SCHEMA_VERSION)
            self.assertEqual(mgr.hotkey, ["ctrl", "space"])
            self.assertEqual(mgr.model, "small")
            self.assertFalse(mgr.paste)
            self.assertFalse(mgr.idle_unload)
            self.assertTrue(mgr.show_overlay)
            self.assertEqual(mgr.animation_style, "Fluid Ribbon (Neon Wave)")
            self.assertEqual(mgr.overlay_style, "Aurora Pill")
            self.assertEqual(mgr.overlay_position, "bottom_center")
            self.assertFalse(mgr.auto_update)
            self.assertEqual(mgr.language, "auto")
            self.assertEqual(mgr.model_paths, {"small": "C:/custom/models/small"})
            self.assertEqual(mgr.get("custom_user_flag"), "keep-me")

            # Re-loading does not re-migrate or overwrite backup
            mgr2 = SettingsManager(config_path=cfg_path, backup_path=bak_path)
            self.assertFalse(mgr2.last_migration.migrated)
            self.assertFalse(mgr2.last_migration.backup_created)
            self.assertEqual(mgr2.hotkey, ["ctrl", "space"])

    def test_legacy_string_hotkey_and_corrupt_json_handling(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path = root / "settings.json"
            bak_path = root / "settings.v1.backup.json"

            cfg_path.write_text(json.dumps({"hotkey": "key.ctrl_l", "animation_style": "unknown"}), encoding="utf-8")
            mgr = SettingsManager(config_path=cfg_path, backup_path=bak_path)
            self.assertEqual(mgr.hotkey, ["ctrl"])
            self.assertEqual(mgr.animation_style, ANIMATION_STYLES[0])

            # Corrupt settings file is backed up and falls back cleanly
            corrupt_cfg = root / "corrupt.json"
            corrupt_cfg.write_text("{not valid json", encoding="utf-8")
            mgr_corrupt = SettingsManager(config_path=corrupt_cfg, backup_path=root / "corrupt.v1.bak")
            self.assertEqual(mgr_corrupt.model, DEFAULTS["model"])
            self.assertTrue((root / "settings.corrupt.backup.json").is_file())

    def test_key_normalization_and_formatting(self) -> None:
        self.assertEqual(normalize_key_token("key.alt_l"), "alt_l")
        self.assertEqual(normalize_key_token("'a'"), "a")
        self.assertEqual(normalize_key_token("\x03"), "c")
        self.assertEqual(normalize_key_token("\\x16"), "v")
        self.assertEqual(normalize_key_token("cmd_l"), "win")
        self.assertEqual(normalize_key_token("esc"), "escape")
        self.assertEqual(nice_key("ctrl"), "Ctrl")
        self.assertEqual(nice_key("print_screen"), "PrtSc")
        self.assertEqual(sort_hotkey_tokens({"space", "ctrl", "shift"}), ["ctrl", "shift", "space"])


if __name__ == "__main__":
    unittest.main()
