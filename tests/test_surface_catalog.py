import unittest
from pathlib import Path

from core.diagnostics_report import snapshot
from core.session_status import active_providers
from core.surface_catalog import action_catalog, inline_tool_catalog, plugin_catalog

ROOT = Path(__file__).resolve().parents[1]


class SurfaceCatalogTests(unittest.TestCase):
    def test_real_actions_are_listed_without_importing_them(self):
        names = {row["name"] for row in action_catalog(ROOT / "actions")}
        self.assertIn("open_app", names)
        self.assertIn("browser_control", names)
        self.assertIn("file_controller", names)
        self.assertIn("web_search", names)
        inline = {row["name"] for row in inline_tool_catalog(ROOT / "main.py")}
        self.assertIn("system_status", inline)
        self.assertIn("screen_process", inline)

    def test_template_plugin_is_not_installable_surface(self):
        names = {row["name"] for row in plugin_catalog(ROOT / "plugins")}
        self.assertNotIn("_template", names)
        self.assertNotIn("template", names)

    def test_provider_status_never_includes_a_key_field(self):
        info = active_providers()
        blob = str(info).lower()
        self.assertNotIn("api_key", blob)
        self.assertTrue("mode" in info or "error" in info)

    def test_diagnostics_are_local_and_structured(self):
        rows = snapshot()
        labels = {row["label"] for row in rows}
        self.assertIn("Python", labels)
        self.assertIn("Proveedores", labels)
        self.assertTrue(all(row["status"] in {"OK", "WARN", "INFO"} for row in rows))
        blob = "\n".join(row["detail"] for row in rows).lower()
        self.assertNotIn("api_key", blob)


if __name__ == "__main__":
    unittest.main()
