"""Comprehensive unit and UI tests for the Rorishper UI/UX revamp."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from rorishper.config.dictionary import DictionaryEntry, DictionaryManager
from rorishper.config.settings import SettingsManager
from rorishper.constants import CONFIG_SCHEMA_VERSION
from rorishper.platform.gpu_monitor import GpuStatus
from rorishper.services.history_store import HistoryStore
from rorishper.services.hotkey_service import HotkeyService
from rorishper.services.refinement_service import build_refinement_prompts
from rorishper.services.transcription_service import TranscriptionService
from rorishper.ui.pages.dictionary_page import DictionaryPage
from rorishper.ui.styles.theme import Palette, ThemeManager, build_tokens, load_stylesheet
from rorishper.ui.widgets.command_palette import CommandItem, CommandPaletteDialog, fuzzy_score
from rorishper.ui.widgets.floating_overlay import FloatingOverlay, clamp_point_to_screen
from rorishper.ui.widgets.setup_dialog import FirstRunSetupDialog


class RevampFeatureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_v3_to_v4_migration_preserves_overlay_and_creates_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root / "settings.json"
            bak1 = root / "settings.v1.backup.json"
            cfg.write_text(
                json.dumps({
                    "config_version": 3,
                    "model": "medium",
                    "show_overlay": False,
                    "overlay_style": "Halo Orb",
                    "overlay_position": "top_center",
                }),
                encoding="utf-8",
            )
            mgr = SettingsManager(config_path=cfg, backup_path=bak1)
            self.assertTrue(mgr.last_migration.migrated)
            self.assertTrue((root / "settings.v3.backup.json").is_file())
            self.assertEqual(mgr.get("config_version"), CONFIG_SCHEMA_VERSION)
            ind = mgr.get_widget_config("dictation_indicator")
            self.assertFalse(ind["enabled"])
            self.assertEqual(ind["visibility_mode"], "hidden")
            self.assertEqual(ind["style"], "Halo Orb")
            self.assertEqual(ind["position_anchor"], "top_center")

    def test_theme_tokens_and_stylesheet_customization(self) -> None:
        dark_tok = build_tokens(
            theme_mode="dark",
            accent_color="#22C58B",
            ui_density="compact",
            corner_radius="sharp",
            font_size_pt=11.0,
            reduced_motion=True,
        )
        self.assertEqual(dark_tok.mode, "dark")
        self.assertEqual(dark_tok.accent_primary, "#22C58B")
        self.assertEqual(dark_tok.radius_sm, 5)
        self.assertTrue(dark_tok.reduced_motion)

        light_tok = build_tokens(theme_mode="light", accent_color="#4F8EF7", corner_radius="soft")
        self.assertEqual(light_tok.mode, "light")
        self.assertEqual(light_tok.radius_lg, 18)

        qss_dark = load_stylesheet(tokens=dark_tok)
        qss_light = load_stylesheet(tokens=light_tok)
        self.assertIn("#22C58B", qss_dark)
        self.assertIn("#F4F6FB", qss_light)
        self.assertNotIn("{{BG_BASE}}", qss_light)

        with tempfile.TemporaryDirectory() as tmp:
            mgr = SettingsManager(config_path=Path(tmp) / "s.json", backup_path=Path(tmp) / "b.json")
            mgr.update(theme_mode="light", accent_color="#EF647A", reduced_motion=True)
            tm = ThemeManager()
            tm.apply_from_settings(mgr)
            self.assertEqual(Palette.THEME_MODE, "light")
            self.assertTrue(Palette.REDUCED_MOTION)
            # Restore dark defaults for subsequent tests
            mgr.update(theme_mode="dark", accent_color="#7C6CF0", reduced_motion=False)
            tm.apply_from_settings(mgr)

    def test_history_store_persistence_stats_and_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            hpath = Path(tmp) / "history.json"
            store = HistoryStore(path=hpath, retention="7d")
            rec = store.add_entry(
                text="Hello world from Rorishper.",
                language="English",
                device="cuda",
                raw_text="uh hello world from rorishper",
                mode="smart",
                app_context="email",
                duration_sec=3.2,
                was_refined=True,
            )
            self.assertTrue(hpath.is_file())
            stats = store.today_stats()
            self.assertEqual(stats["sessions_today"], 1)
            self.assertEqual(stats["words_today"], 4)

            reloaded = HistoryStore(path=hpath, retention="7d")
            self.assertEqual(len(reloaded.list_entries()), 1)
            reloaded.update_entry_text(rec.id, "Updated refined text", was_refined=True)
            self.assertEqual(reloaded.get_entry(rec.id).text, "Updated refined text")

            self.assertIn("Updated refined text", reloaded.export_content("md"))
            self.assertIn("Updated refined text", reloaded.export_content("txt"))
            self.assertEqual(len(json.loads(reloaded.export_content("json"))), 1)

            # Switching to session-only deletes persisted history file
            reloaded.set_retention("session")
            self.assertFalse(hpath.is_file())

    def test_hotkey_service_modes_conflict_and_palette(self) -> None:
        svc = HotkeyService(
            initial_hotkey=["alt", "shift"],
            is_recording_fn=lambda: False,
            on_start=lambda: None,
            on_stop=lambda: None,
            trigger_mode="toggle_to_talk",
            hold_delay_ms=220,
        )
        try:
            self.assertTrue(HotkeyService.has_hotkey_conflict(["alt", "shift"], ["shift", "alt"]))
            self.assertFalse(HotkeyService.has_hotkey_conflict(["alt", "shift"], ["ctrl", "shift", "space"]))
            svc.set_trigger_mode("push_to_talk")
            svc.set_hold_delay_ms(120)
            svc.set_palette_hotkey(["ctrl", "shift", "space"], True)
            self.assertTrue(svc._palette_enabled)
        finally:
            svc.stop()

    def test_refinement_custom_prompts_and_punctuation_strip(self) -> None:
        sys_p, _ = build_refinement_prompts(
            "um hello",
            "English",
            "general",
            [],
            custom_instructions="Use British spelling.",
            remove_fillers=False,
            fix_backtracking=False,
            auto_format_lists=False,
        )
        self.assertIn("Use British spelling.", sys_p)
        self.assertIn("Keep spoken hesitation/filler words", sys_p)

        sys_ov, _ = build_refinement_prompts(
            "test",
            "English",
            "general",
            [],
            system_prompt_override="Custom base prompt.",
            custom_instructions="Be concise.",
        )
        self.assertTrue(sys_ov.startswith("Custom base prompt."))
        self.assertIn("Be concise.", sys_ov)

        self.assertEqual(TranscriptionService._strip_punctuation("Hello, world! Pi is 3.14."), "Hello world Pi is 3.14")

    def test_floating_widgets_focus_flags_render_and_clamping(self) -> None:
        overlay = FloatingOverlay()
        self.assertTrue(bool(overlay.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus))
        self.assertTrue(overlay.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
        overlay.show_status("Listening…", mode="listening", preview=True)
        img = QImage(overlay.width(), overlay.height(), QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        overlay.render(img)
        self.assertFalse(img.isNull())
        overlay.hide_immediate()
        overlay.close()

        # Out-of-bounds multi-monitor coordinate clamps onto available screen
        clamped, _ = clamp_point_to_screen(QPoint(-50000, -50000), 200, 50, "NonExistentMonitor")
        self.assertGreater(clamped.x(), -50000)
        self.assertGreater(clamped.y(), -50000)

    def test_command_palette_fuzzy_search_and_execution(self) -> None:
        self.assertGreater(fuzzy_score("theme", "Switch to Light Theme"), 0)
        self.assertEqual(fuzzy_score("zzzzz", "Start Dictation"), 0)

        executed: list[str] = []
        cmds = [
            CommandItem("a", "Start Dictation", "Dictation", "mic", lambda: executed.append("a")),
            CommandItem("b", "Switch to Light Theme", "Appearance", "sun", lambda: executed.append("b")),
        ]
        pal = CommandPaletteDialog(cmds)
        pal._search.setText("light")
        self._app.processEvents()
        self.assertEqual(len(pal._filtered), 1)
        self.assertEqual(pal._filtered[0].id, "b")
        pal._execute_item()
        self.assertEqual(executed, ["b"])
        pal.close()

    def test_dictionary_page_and_five_step_setup_wizard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dm = DictionaryManager(path=Path(tmp) / "dict.json")
            page = DictionaryPage(dm)
            page._term_edit.setText("Rorishper")
            page._aliases_edit.setText("rory spur")
            page._on_save_term()
            self.assertEqual(len(dm.list_entries()), 1)
            page._search.setText("rory")
            page.refresh_list()
            exp = Path(tmp) / "exported.json"
            self.assertTrue(dm.export_to_file(exp))
            self.assertTrue(exp.is_file())
            page.close()

        wiz = FirstRunSetupDialog(initial_hotkey=["alt", "shift"], cuda_available=True)
        for _ in range(4):
            wiz._go_next()
        self.assertEqual(wiz._stack.currentIndex(), 4)
        choices = wiz.selected_choices()
        self.assertIn("trigger_mode", choices)
        self.assertIn("theme_mode", choices)
        self.assertIn("overlay_style", choices)
        wiz.close()


if __name__ == "__main__":
    unittest.main()
