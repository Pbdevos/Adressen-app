import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class UiV02Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        cls.css = (ROOT / "public" / "styles.css").read_text(encoding="utf-8")
        cls.js = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        cls.sw = (ROOT / "public" / "sw.js").read_text(encoding="utf-8")
        cls.manifest = json.loads((ROOT / "public" / "manifest.webmanifest").read_text(encoding="utf-8"))

    def css_rule(self, selector):
        match = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", self.css)
        self.assertIsNotNone(match, selector)
        return match.group(1)

    def test_tabs_contain_only_addresses_cards_and_settings(self):
        nav = re.search(r'<nav class="tabs".*?</nav>', self.html, re.DOTALL).group(0)
        self.assertEqual(re.findall(r'data-view="([^"]+)"', nav), ["addresses", "cards", "settings"])
        self.assertIn("settings-tab", nav)
        self.assertIn('aria-label="Instellingen"', nav)
        self.assertIn("⚙", nav)
        self.assertNotIn("Laatste activiteit", nav)
        self.assertNotIn("Import / export", nav)

    def test_mobile_tabs_use_a_non_scrolling_grid(self):
        rule = self.css_rule(".tabs")
        self.assertIn("display: grid", rule)
        self.assertIn("grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) auto", rule)
        self.assertIn("overflow: visible", rule)
        self.assertNotIn("overflow-x: auto", rule)
        settings_rule = self.css_rule(".settings-tab")
        self.assertIn("width: 2.75rem", settings_rule)
        self.assertIn("height: 2.75rem", settings_rule)

    def test_activity_is_a_collapsible_three_item_preview(self):
        addresses = self.html.split('id="view-addresses"', 1)[1].split('id="view-cards"', 1)[0]
        self.assertLess(addresses.index('id="activity-panel"'), addresses.index('class="filters"'))
        self.assertIn("<details", addresses)
        self.assertIn('id="activity-preview"', addresses)
        self.assertIn('id="activity-list"', addresses)
        self.assertNotIn('id="view-activity"', self.html)
        self.assertIn("state.activities.slice(0, 3)", self.js)
        self.assertIn('/api/activities?limit=3', self.js)
        self.assertIn('preview.textContent = "geen updates"', self.js)
        self.assertIn('makeElement("p", "empty-state", "geen updates")', self.js)

    def test_settings_contain_theme_and_import_export(self):
        settings = self.html.split('id="view-settings"', 1)[1].split("</main>", 1)[0]
        for element_id in ("theme-select", "copy-all", "download-json", "download-csv", "download-text", "import-text", "run-import"):
            self.assertIn(f'id="{element_id}"', settings)
        header = re.search(r"<header.*?</header>", self.html, re.DOTALL).group(0)
        self.assertNotIn('id="theme-select"', header)
        self.assertNotIn('id="view-transfer"', self.html)

    def test_settings_profile_has_avatar_and_session_details(self):
        settings = self.html.split('id="view-settings"', 1)[1].split("</main>", 1)[0]
        profile = settings.split('class="panel settings-panel profile-panel"', 1)[1].split("</section>", 1)[0]
        self.assertIn("Profiel", profile)
        self.assertIn("Actief als", profile)
        self.assertIn('id="settings-user-avatar"', profile)
        self.assertIn('class="user-avatar"', profile)
        self.assertIn('aria-hidden="true"', profile)
        self.assertIn('id="settings-current-user"', profile)
        self.assertLess(settings.index('id="settings-current-user"'), settings.index('id="theme-select"'))
        avatar = self.css_rule(".user-avatar")
        self.assertIn("width: 2.75rem", avatar)
        self.assertIn("height: 2.75rem", avatar)
        self.assertIn("border-radius: 50%", avatar)
        self.assertIn("function renderUserProfile()", self.js)
        self.assertIn('const connection = local ? "Lokaal" : "Tailscale";', self.js)
        self.assertIn('byId("settings-current-user").textContent = `${name} · ${connection}`;', self.js)
        self.assertIn('byId("settings-user-avatar").textContent = name.charAt(0)', self.js)

    def test_brand_has_no_image_and_footer_has_version(self):
        header = re.search(r"<header.*?</header>", self.html, re.DOTALL).group(0)
        self.assertNotIn("<img", header)
        self.assertIn("<h1>Adressen</h1>", header)
        self.assertIn("🦊", header)
        self.assertIn("Familie de Vos", header)
        self.assertIn('<footer class="app-footer">Versie v0.2</footer>', self.html)
        self.assertIn('CACHE_NAME = "adressen-shell-v0.2"', self.sw)

    def test_default_theme_is_white_with_black_primary_buttons(self):
        self.assertIn('<html lang="nl" data-theme="licht">', self.html)
        light = self.css.split('[data-theme="licht"] {', 1)[1].split("}", 1)[0]
        self.assertIn("--bg: #ffffff", light)
        self.assertIn("--surface: #ffffff", light)
        self.assertIn("--primary: #111111", light)
        self.assertIn("--primary-hover: #000000", light)
        self.assertIn('applyTheme(themes.includes(savedTheme) ? savedTheme : "licht")', self.js)
        self.assertNotIn("preferredTheme", self.js)
        self.assertEqual(self.manifest["background_color"], "#ffffff")
        self.assertEqual(self.manifest["theme_color"], "#ffffff")

    def test_dark_theme_is_neutral_gray(self):
        dark = self.css.split('[data-theme="donker"] {', 1)[1].split("}", 1)[0]
        for value in ("#1f1f1f", "#2b2b2b", "#3a3a3a", "#f2f2f2", "#b8b8b8", "#e6e6e6", "#444444", "#4a4a4a"):
            self.assertIn(value, dark)
        self.assertNotIn("#8bd3aa", dark)
        self.assertNotIn("#111815", dark)

    def test_all_static_javascript_ids_exist(self):
        ids = set(re.findall(r'\bid="([^"]+)"', self.html))
        referenced = set(re.findall(r'byId\("([^"]+)"\)', self.js))
        self.assertEqual(referenced - ids, set())


if __name__ == "__main__":
    unittest.main()
