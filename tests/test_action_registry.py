"""Contract tests for the built-in MINDER skill registry.

This imports the same action directory and discovery function used at startup.
It catches a broken/missing bundled skill before a user discovers it in chat.
"""
from __future__ import annotations

import unittest
from pathlib import Path

from core.action_loader import discover_actions


EXPECTED_ACTIONS = {
    "open_app",
    "computer_settings",
    "computer_control",
    "browser_control",
    "web_search",
    "file_controller",
    "file_processor",
    "code_helper",
    "dev_agent",
    "desktop_control",
    "reminder",
    "send_message",
    "game_updater",
    "video_player",
    "youtube_video",
    "weather_report",
    "flight_finder",
}

CORE_NAMES = {
    "system_status",
    "screen_process",
    "close_camera",
    "manage_monitor",
    "shutdown_jarvis",
    "save_memory",
    "recall_memory",
    "undo",
}


class BuiltinActionRegistryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        root = Path(__file__).resolve().parents[1]
        cls.registry = discover_actions(
            root / "actions",
            reserved_names=CORE_NAMES,
            logger=lambda _message: None,
        )

    def test_every_documented_bundled_action_is_discovered(self) -> None:
        self.assertEqual(self.registry.names(), EXPECTED_ACTIONS)

    def test_no_bundled_action_collides_with_a_core_tool(self) -> None:
        self.assertTrue(self.registry.names().isdisjoint(CORE_NAMES))

    def test_every_discovered_action_has_a_callable_and_description(self) -> None:
        for name in sorted(self.registry.names()):
            record = self.registry._actions[name]
            with self.subTest(action=name):
                self.assertTrue(record.valid)
                self.assertTrue(record.description.strip())
                self.assertTrue(callable(record.handler))


if __name__ == "__main__":
    unittest.main()
