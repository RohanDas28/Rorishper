"""Unit tests for key mapping tables, HotkeyService state logic, and RuntimeStateManager."""

from __future__ import annotations

import unittest

from PySide6.QtWidgets import QApplication

from rorishper.app.state_manager import AppState, RuntimeStateManager
from rorishper.config.settings import CAPTURE_VK_TO_TOKEN, VK_MAP
from rorishper.services.hotkey_service import HotkeyService


class HotkeyAndStateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_vk_map_and_capture_tables_exclude_aggregate_modifiers(self) -> None:
        # Aggregate VK_SHIFT (0x10), VK_CONTROL (0x11), VK_MENU (0x12) must not be in CAPTURE_VK_TO_TOKEN
        self.assertNotIn(0x10, CAPTURE_VK_TO_TOKEN)
        self.assertNotIn(0x11, CAPTURE_VK_TO_TOKEN)
        self.assertNotIn(0x12, CAPTURE_VK_TO_TOKEN)
        self.assertIn("alt", VK_MAP)
        self.assertIn("f12", VK_MAP)

    def test_hotkey_service_allowed_vks_and_lifecycle(self) -> None:
        service = HotkeyService(
            initial_hotkey={"alt", "shift"},
            is_recording_fn=lambda: False,
            on_start=lambda: None,
            on_stop=lambda: None,
        )
        try:
            self.assertEqual(service.get_hotkey(), {"alt", "shift"})
            allowed = HotkeyService._compute_allowed_vks({"ctrl_l", "space"})
            self.assertIn(0x11, allowed)
            self.assertIn(0xA2, allowed)
            self.assertIn(0x20, allowed)

            service.set_hotkey({"ctrl", "f9"})
            self.assertEqual(service.get_hotkey(), {"ctrl", "f9"})
        finally:
            service.stop()

    def test_runtime_state_manager_transitions(self) -> None:
        mgr = RuntimeStateManager()
        seen_states: list[str] = []
        seen_statuses: list[tuple[str, str]] = []
        mgr.state_changed.connect(seen_states.append)
        mgr.status_changed.connect(lambda m, t: seen_statuses.append((m, t)))

        mgr.set_state("waking")
        self.assertEqual(mgr.state, AppState.LOADING.value)
        mgr.set_state(AppState.READY.value)
        mgr.set_state(AppState.LISTENING.value)
        mgr.set_state(AppState.TRANSCRIBING.value)
        mgr.set_state(AppState.SLEEPING.value)
        mgr.set_state(AppState.ERROR.value)
        mgr.set_status("All systems go", "success")

        self.assertEqual(seen_states, ["ready", "listening", "transcribing", "sleeping", "error"])
        self.assertEqual(seen_statuses, [("All systems go", "success")])


if __name__ == "__main__":
    unittest.main()
