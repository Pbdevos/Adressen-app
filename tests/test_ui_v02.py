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
        match = re.search(r"(?m)^" + re.escape(selector) + r"\s*\{([^}]*)\}", self.css)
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

    def test_mobile_tabs_use_a_non_scrolling_flex_layout(self):
        rule = self.css_rule(".tabs")
        self.assertIn("display: flex", rule)
        self.assertIn("overflow: visible", rule)
        self.assertNotIn("overflow-x: auto", rule)
        list_rule = self.css_rule(".tab-list")
        self.assertIn("display: grid", list_rule)
        self.assertIn("grid-template-columns: repeat(2, minmax(0, 1fr))", list_rule)
        settings_rule = self.css_rule(".settings-tab")
        self.assertIn("width: 3.25rem", settings_rule)
        self.assertIn("min-height: 3rem", settings_rule)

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
        self.assertIn('<footer class="app-footer">Versie v0.4</footer>', self.html)
        self.assertIn('CACHE_NAME = "adressen-shell-v0.4"', self.sw)

    def test_light_theme_matches_finhub(self):
        self.assertIn('<html lang="nl" data-theme="licht">', self.html)
        light = self.css.split('[data-theme="licht"] {', 1)[1].split("}", 1)[0]
        for value in ("#f4f7fa", "#ffffff", "#111827", "#6b7280", "#dfe5ec", "#159fd4"):
            self.assertIn(value, light)
        self.assertIn("--primary: #111827", light)
        self.assertIn("--primary-hover: #000000", light)
        self.assertIn("--tab-active-bg: #111827", light)
        self.assertIn('applyTheme(themes.includes(savedTheme) ? savedTheme : "licht")', self.js)
        self.assertNotIn("preferredTheme", self.js)
        self.assertEqual(self.manifest["background_color"], "#f4f7fa")
        self.assertEqual(self.manifest["theme_color"], "#f4f7fa")

    def test_dark_theme_matches_finhub(self):
        dark = self.css.split('[data-theme="donker"] {', 1)[1].split("}", 1)[0]
        for value in ("#0b0f17", "#151b29", "#202a3c", "#edf1f8", "#8b94a7", "#2a3245", "#2a3348", "#45b7e8"):
            self.assertIn(value, dark)
        self.assertIn("--tab-active-bg: #2a3245", dark)
        self.assertNotIn("#1f1f1f", dark)
        self.assertNotIn("#2b2b2b", dark)

    def test_christmas_theme_has_starry_sky_and_accessible_snowfall(self):
        self.assertIn('<option value="kerst">Kerst ❄</option>', self.html)
        self.assertIn('id="snowfall"', self.html)
        self.assertIn('aria-hidden="true"', self.html)
        christmas = self.css.split('[data-theme="kerst"] {', 1)[1].split("}", 1)[0]
        self.assertIn("--bg: #071d38", christmas)
        sky = self.css_rule('[data-theme="kerst"] body')
        self.assertIn("radial-gradient", sky)
        self.assertIn("linear-gradient(180deg, #06162e 0%, #0a2749 52%, #123f68 100%)", sky)
        self.assertIn("background-attachment: fixed", sky)
        flake = self.css_rule(".snowflake")
        self.assertIn("border-radius: 50%", flake)
        self.assertIn("animation: snowfall", flake)
        self.assertIn("@keyframes snowfall", self.css)
        self.assertIn("function syncSnowfall(theme)", self.js)
        self.assertIn("length: 32", self.js)
        self.assertIn('const themes = ["licht", "donker", "ocean", "warm", "kerst"]', self.js)
        self.assertIn('kerst: "#071d38"', self.js)
        reduced_motion = self.css.split("@media (prefers-reduced-motion: reduce)", 1)[1]
        self.assertIn(".snowfall", reduced_motion)
        self.assertIn("display: none !important", reduced_motion)

    def test_christmas_cards_are_sent_and_only_marked_in_cards_tab(self):
        self.assertIn("Wel verstuurd", self.html)
        self.assertIn("Niet verstuurd", self.html)
        self.assertIn("in welke jaren jij een kerstkaart hebt verstuurd", self.html)
        self.assertNotIn('id="christmas-years"', self.html)
        self.assertNotIn("een kerstkaart ontvangen", self.html + self.js)
        self.assertIn('const title = makeElement("div", "address-title");', self.js)
        self.assertIn("badge.title = `Kerstkaart verstuurd in ${year}`;", self.js)
        self.assertIn("is in ${year} een kerstkaart verstuurd.", self.js)
        self.assertIn("Kerstkaart ${year} als verstuurd gemarkeerd.", self.js)
        self.assertIn("christmasYears: address?.christmasYears || []", self.js)
        self.assertEqual(self.js.count("await toggleYear(address.id, year, checkbox.checked);"), 1)
        self.assertNotIn("+ Kaart ${currentYear}", self.js)
        self.assertRegex(self.css, r"\.address-title,\n\.year-badges,\n\.address-actions\s*\{\s*display: flex")
        self.assertIn("font-size: 0.75rem", self.css_rule(".year-badge"))

    def test_all_static_javascript_ids_exist(self):
        ids = set(re.findall(r'\bid="([^"]+)"', self.html))
        referenced = set(re.findall(r'byId\("([^"]+)"\)', self.js))
        self.assertEqual(referenced - ids, set())


if __name__ == "__main__":
    unittest.main()
