"""Tests for safe local configuration persistence."""
from __future__ import annotations

import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from memory import config_manager


class ConfigPersistenceTests(unittest.TestCase):
    def test_config_write_is_atomic_and_leaves_valid_json(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "config"
            config_file = root / "api_keys.json"
            with (
                patch.object(config_manager, "CONFIG_DIR", root),
                patch.object(config_manager, "CONFIG_FILE", config_file),
            ):
                config_manager._write_config({"providers": {"llm": "anthropic"}})
                first = json.loads(config_file.read_text(encoding="utf-8"))
                self.assertEqual(first["providers"]["llm"], "anthropic")

                config_manager._write_config({"providers": {"llm": "openai"}})
                second = json.loads(config_file.read_text(encoding="utf-8"))
                self.assertEqual(second["providers"]["llm"], "openai")
                self.assertEqual(list(root.glob("*.tmp")), [])
                self.assertEqual(list(root.glob(".api_keys.json.*.tmp")), [])

    @unittest.skipIf(os.name == "nt", "POSIX permission bits are not Windows ACLs")
    def test_config_directory_and_file_are_owner_only(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "config"
            config_file = root / "api_keys.json"
            with (
                patch.object(config_manager, "CONFIG_DIR", root),
                patch.object(config_manager, "CONFIG_FILE", config_file),
            ):
                config_manager.ensure_config_dir()
                config_manager._write_config({"api_key": "placeholder-secret"})
                self.assertEqual(stat.S_IMODE(root.stat().st_mode), 0o700)
                self.assertEqual(stat.S_IMODE(config_file.stat().st_mode), 0o600)


if __name__ == "__main__":
    unittest.main()
