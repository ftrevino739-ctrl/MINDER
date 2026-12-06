"""Runtime enforcement for provider catalog availability.

Disabled provider entries must remain unavailable even when an old, edited or
manually constructed config bypasses the settings UI.
"""
from __future__ import annotations

import unittest
from unittest.mock import patch

from providers import registry


class ProviderCatalogRuntimeGuardTests(unittest.TestCase):
    def _declaration(self, catalog, calls):
        def factory(cfg):
            calls.append(dict(cfg))
            return type("DummyProvider", (), {"caps": {}})()

        return {
            "id": "catalog_guard_test",
            "label": "Catalog guard test",
            "factory": factory,
            "catalog": catalog,
            "caps": {},
            "_available": True,
            "requires": (),
        }

    def _build(self, provider_id, declaration):
        cfg = {"model": "test-model", "api_key": "test-only"}
        key = registry._fingerprint(provider_id, cfg)
        with registry._instances_lock:
            previous = registry._instances.pop(key, None)
        try:
            with patch.object(registry, "get_declaration",
                              return_value=declaration):
                return registry.build(provider_id, cfg)
        finally:
            with registry._instances_lock:
                registry._instances.pop(key, None)
                if previous is not None:
                    registry._instances[key] = previous

    def test_disabled_catalog_service_is_rejected_before_factory(self):
        calls = []
        declaration = self._declaration([{
            "id": "anthropic",
            "label": "Anthropic",
            "enabled": False,
            "note": "native Messages adapter pending",
        }], calls)

        with self.assertRaisesRegex(RuntimeError, "not available yet"):
            self._build("catalog_guard_test@anthropic", declaration)

        self.assertEqual(calls, [])

    def test_unknown_catalog_service_is_rejected_before_factory(self):
        calls = []
        declaration = self._declaration([{
            "id": "ready",
            "label": "Ready service",
            "enabled": True,
        }], calls)

        with self.assertRaisesRegex(LookupError, "no service"):
            self._build("catalog_guard_test@not-a-real-service", declaration)

        self.assertEqual(calls, [])

    def test_enabled_catalog_service_builds_normally(self):
        calls = []
        declaration = self._declaration([{
            "id": "ready",
            "label": "Ready service",
            "enabled": True,
        }], calls)

        instance = self._build("catalog_guard_test@ready", declaration)

        self.assertIsNotNone(instance)
        self.assertEqual(len(calls), 1)

    def test_unscoped_legacy_provider_id_remains_compatible(self):
        calls = []
        declaration = self._declaration([{
            "id": "ready",
            "label": "Ready service",
            "enabled": True,
        }], calls)

        instance = self._build("catalog_guard_test", declaration)

        self.assertIsNotNone(instance)
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
