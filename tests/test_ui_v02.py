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

    def assert_neutral_theme(self, theme):
        block = self.css.split(f'[data-theme="{theme}"] {{', 1)[1].split("}", 1)[0]
        variables = (
            "bg", "surface", "surface-alt", "text", "muted", "primary",
            "primary-hover", "on-primary", "accent", "border",
            "tab-active-bg", "tab-active-text",
        )
        for variable in variables:
            match = re.search(rf"--{variable}: (#[0-9a-f]{{6}})", block)
            self.assertIsNotNone(match, variable)
            color = match.group(1)[1:]
            self.assertEqual(color[0:2], color[2:4], variable)
            self.assertEqual(color[2:4], color[4:6], variable)

    def test_tabs_contain_only_addresses_cards_and_settings(self):
        nav = re.search(r'<nav class="tabs".*?</nav>', self.html, re.DOTALL).group(0)
        self.assertEqual(re.findall(r'data-view="([^"]+)"', nav), ["addresses", "cards", "settings"])
        self.assertIn("settings-tab", nav)
        self.assertIn('aria-label="Instellingen"', nav)
        self.assertIn("⚙", nav)
        self.assertNotIn("Laatste activiteit", nav)
        self.assertNotIn("Import / export", nav)

    def test_mobile_tabs_are_compact_full_width_and_non_scrolling(self):
        rule = self.css_rule(".tabs")
        self.assertIn("display: flex", rule)
        self.assertIn("width: 100%", rule)
        self.assertIn("max-width: none", rule)
        self.assertIn("overflow: visible", rule)
        self.assertNotIn("overflow-x: auto", rule)
        self.assertIn("max-width: none", self.css_rule("main"))
        list_rule = self.css_rule(".tab-list")
        self.assertIn("display: grid", list_rule)
        self.assertIn("grid-template-columns: repeat(2, minmax(0, 1fr))", list_rule)
        self.assertIn("padding: 0.2rem", list_rule)
        self.assertIn("padding: 0.35rem 0.75rem", self.css_rule(".tab"))
        settings_rule = self.css_rule(".settings-tab")
        self.assertIn("width: 2.75rem", settings_rule)
        self.assertIn("min-height: 2.5rem", settings_rule)

    def test_desktop_tabs_align_with_the_content_panels(self):
        desktop = self.css.split("@media (min-width: 801px)", 1)[1].split("@media (max-width: 800px)", 1)[0]
        rule = re.search(r"\.app-header,\n  \.tabs,\n  main,\n  \.app-footer\s*\{([^}]*)\}", desktop)
        self.assertIsNotNone(rule)
        self.assertIn("max-width: 70rem", rule.group(1))
        self.assertIn("margin-right: auto", rule.group(1))
        self.assertIn("margin-left: auto", rule.group(1))
        self.assertNotIn("width: 50%", desktop)
        self.assertNotIn("max-width: 42rem", desktop)
        self.assertIn("padding: 0 1.5rem 0.6rem", self.css_rule(".tabs"))

    def test_desktop_content_is_constrained_to_about_two_thirds_width(self):
        desktop = self.css.split("@media (min-width: 801px)", 1)[1].split("@media (max-width: 800px)", 1)[0]
        rule = re.search(r"\.app-header,\n  \.tabs,\n  main,\n  \.app-footer\s*\{([^}]*)\}", desktop)
        self.assertIsNotNone(rule)
        self.assertIn("max-width: 70rem", rule.group(1))
        self.assertIn("max-width: none", self.css_rule("main"))
        self.assertIn("max-width: none", self.css_rule(".app-header"))
        self.assertIn("max-width: none", self.css_rule(".tabs"))

    def test_addresses_can_be_sorted_with_separate_name_buttons(self):
        addresses = self.html.split('id="view-addresses"', 1)[1].split('id="view-cards"', 1)[0]
        self.assertIn('class="sort-buttons"', addresses)
        self.assertIn('data-sort="firstName"', addresses)
        self.assertIn('data-sort="lastName"', addresses)
        self.assertLess(addresses.index('data-sort="firstName"'), addresses.index('data-sort="lastName"'))
        self.assertNotIn('id="sort-filter"', addresses)
        filtered = self.js.split("function filteredAddresses()", 1)[1].split("const ACTION_ICONS", 1)[0]
        self.assertIn("const sortBy = state.sortBy;", filtered)
        self.assertIn('const first = sortBy === "firstName" ? "firstName" : "lastName";', filtered)
        self.assertIn('localeCompare(b[first] || "", "nl")', filtered)
        self.assertIn('document.querySelectorAll(".sort-button")', self.js)
        self.assertIn("state.sortBy = button.dataset.sort;", self.js)

    def test_activity_is_collapsible_and_counts_remaining_items(self):
        addresses = self.html.split('id="view-addresses"', 1)[1].split('id="view-cards"', 1)[0]
        self.assertLess(addresses.index('id="activity-panel"'), addresses.index('class="filters"'))
        self.assertIn('<details id="activity-panel"', addresses)
        self.assertIn('<summary class="activity-heading">', addresses)
        self.assertIn('class="activity-chevron"', addresses)
        self.assertIn('id="activity-list"', addresses)
        self.assertIn('<button type="button" id="activity-more"', addresses)
        self.assertNotIn("refresh-activity", self.html + self.js)
        self.assertNotIn("Vernieuw", addresses)
        self.assertNotIn('id="view-activity"', self.html)
        self.assertIn("state.activities.slice(0, 3)", self.js)
        self.assertIn("const limit = state.activitiesExpanded ? 100 : 3;", self.js)
        self.assertIn("`/api/activities?limit=${limit}`", self.js)
        self.assertIn("state.activityTotal = payload.total ?? payload.activities.length", self.js)
        self.assertIn('byId("activity-heading").textContent = `Laatste updates (${state.activityTotal})`;', self.js)
        self.assertIn("state.activityTotal - activities.length", self.js)
        self.assertIn("nog ${remaining} meer activiteiten...", self.js)
        self.assertIn('makeElement("p", "empty-state", "geen updates")', self.js)
        self.assertIn('makeElement("p", "activity-meta"', self.js)

    def test_activity_more_button_loads_all_activities(self):
        self.assertIn("async function expandActivities()", self.js)
        self.assertIn('on("activity-more", "click", expandActivities)', self.js)
        expand = self.js.split("async function expandActivities()", 1)[1].split("function bindCollapsible", 1)[0]
        self.assertIn("state.activitiesExpanded = true;", expand)
        self.assertIn("await loadActivities();", expand)
        render = self.js.split("function renderActivities()", 1)[1].split("async function loadAddresses", 1)[0]
        self.assertIn("state.activitiesExpanded ? state.activities : state.activities.slice(0, 3)", render)

    def test_collapsible_panels_remember_their_state_locally(self):
        self.assertIn("function bindCollapsible(id, key, defaultOpen)", self.js)
        bind = self.js.split("function bindCollapsible(id, key, defaultOpen)", 1)[1].split("async function refreshData", 1)[0]
        self.assertIn("const saved = storageGet(key);", bind)
        self.assertIn('panel.open = saved === null ? defaultOpen : saved === "1";', bind)
        self.assertIn('panel.addEventListener("toggle", () => {', bind)
        self.assertIn('storageSet(key, panel.open ? "1" : "0");', bind)
        self.assertIn('bindCollapsible("activity-panel", "adressen-activity-open", true);', self.js)
        self.assertIn('bindCollapsible("import-panel", "adressen-import-open", false);', self.js)

    def test_activity_groups_show_profile_and_use_secondary_styling(self):
        self.assertIn("Laatste updates", self.html)
        self.assertIn('"user-avatar activity-avatar"', self.js)
        self.assertIn('makeElement("strong", "activity-actor", actor)', self.js)
        self.assertIn("const count = activity.count || 1", self.js)
        self.assertIn("${count} updates · ${formatDate(activity.createdAt)}", self.js)
        panel = self.css_rule(".activity-panel")
        self.assertIn("background: transparent", panel)
        self.assertIn("color-mix(in srgb, var(--surface) 42%, transparent)", panel)
        self.assertIn("box-shadow: none", panel)
        avatar = self.css_rule(".activity-avatar")
        self.assertIn("width: 1.4rem", avatar)
        self.assertIn("height: 1.4rem", avatar)
        self.assertIn("border-radius: 50%", self.css_rule(".user-avatar"))
        activities = self.js.split("function renderActivities()", 1)[1].split("async function loadAddresses", 1)[0]
        self.assertIn('avatar.classList.toggle("user-avatar-peter", firstName === "peter")', activities)
        self.assertIn("background: #3b82f6", self.css_rule(".user-avatar-peter"))

    def test_collapsible_chevrons_are_larger(self):
        self.assertIn("font-size: 1.35rem", self.css_rule(".activity-chevron"))
        self.assertIn("font-size: 1.35rem", self.css_rule(".import-chevron"))

    def test_settings_contain_theme_and_import_export(self):
        settings = self.html.split('id="view-settings"', 1)[1].split("</main>", 1)[0]
        for element_id in ("theme-select", "copy-all", "download-xlsx", "download-text", "import-text", "run-import"):
            self.assertIn(f'id="{element_id}"', settings)
        header = re.search(r"<header.*?</header>", self.html, re.DOTALL).group(0)
        self.assertNotIn('id="theme-select"', header)
        self.assertNotIn('id="view-transfer"', self.html)
        self.assertNotIn("<h2>Instellingen</h2>", settings)
        self.assertNotIn("Pas de weergave aan en beheer je adresgegevens.", settings)
        self.assertNotIn("Import / export", settings)
        self.assertNotIn("Kopieer adresgegevens als tekst of maak een back-up.", settings)
        self.assertIn('<details id="import-panel"', settings)
        self.assertIn('<summary class="import-summary">', settings)
        self.assertIn("Adressen plakken", settings)
        self.assertLess(settings.index('id="import-panel"'), settings.index('id="import-text"'))
        theme = settings.split("<h3>Thema</h3>", 1)[1].split("</section>", 1)[0]
        self.assertNotIn('class="muted"', theme)

    def test_settings_use_one_compact_panel_with_subtle_section_dividers(self):
        rule = self.css_rule(".settings-panel")
        self.assertIn("width: 100%", rule)
        self.assertIn("max-width: none", rule)
        self.assertIn("margin-bottom: 0", rule)
        self.assertIn("padding: 0.85rem 1rem", rule)
        section = self.css_rule(".settings-section")
        self.assertIn("padding: 0.8rem 0", section)
        self.assertIn("border-top: 1px solid var(--divider)", section)
        settings = self.html.split('id="view-settings"', 1)[1].split("</main>", 1)[0]
        self.assertEqual(settings.count('class="panel settings-panel"'), 1)
        self.assertNotIn("transfer-grid", settings)
        self.assertLess(settings.index('class="settings-section profile-section"'), settings.index("<h3>Thema</h3>"))
        self.assertLess(settings.index("<h3>Thema</h3>"), settings.index('id="push-heading"'))
        self.assertLess(settings.index('id="push-heading"'), settings.index('id="copy-all"'))
        self.assertLess(settings.index('id="copy-all"'), settings.index('id="import-panel"'))

    def test_profile_has_round_initial_avatars_and_tailscale_login(self):
        header = re.search(r"<header.*?</header>", self.html, re.DOTALL).group(0)
        self.assertIn('id="current-user-avatar"', header)
        self.assertIn('class="user-avatar user-avatar-header"', header)
        settings = self.html.split('id="view-settings"', 1)[1].split("</main>", 1)[0]
        profile = settings.split('class="settings-section profile-section"', 1)[1].split("</section>", 1)[0]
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
        self.assertIn("background: #ec4899", avatar)
        self.assertIn("background: #3b82f6", self.css_rule(".user-avatar-peter"))
        self.assertIn("function renderUserProfile()", self.js)
        self.assertIn('const isPeter = firstName === "peter";', self.js)
        self.assertIn('avatar.classList.toggle("user-avatar-peter", isPeter);', self.js)
        self.assertIn("avatar.textContent = initial;", self.js)
        self.assertIn('byId("current-user").textContent = name;', self.js)
        self.assertIn('byId("settings-current-user").textContent = name;', self.js)
        self.assertIn('byId("current-user-avatar").hidden = false;', self.js)
        self.assertIn('id="settings-user-login"', profile)
        self.assertIn('login ? `Tailscale: ${login}` : ""', self.js)
        self.assertIn("loginElement.hidden = !login;", self.js)
        self.assertIn("font-size: 0.75rem", self.css_rule(".profile-login"))
        self.assertNotIn("const connection =", self.js)

    def test_brand_has_no_image_and_footer_has_version(self):
        header = re.search(r"<header.*?</header>", self.html, re.DOTALL).group(0)
        self.assertNotIn("<img", header)
        self.assertIn("<h1>Adressen</h1>", header)
        self.assertIn("🦊", header)
        self.assertIn("Familie de Vos", header)
        self.assertIn('<footer class="app-footer">Versie v1.6.0</footer>', self.html)
        self.assertIn('CACHE_NAME = "adressen-shell-v1.6.0"', self.sw)

    def test_shell_assets_are_versioned_and_init_errors_are_caught(self):
        self.assertIn('href="/styles.css?v=1.6.0"', self.html)
        self.assertIn('src="/app.js?v=1.6.0"', self.html)
        self.assertIn('"/styles.css?v=1.6.0"', self.sw)
        self.assertIn('"/app.js?v=1.6.0"', self.sw)
        self.assertIn(
            'async function init() {\n  try {\n    const savedTheme = storageGet("adressen-theme");',
            self.js,
        )

    def test_event_binding_skips_missing_elements(self):
        helper = self.js.split("const on = (id, type, handler) => {", 1)[1].split("};", 1)[0]
        self.assertIn("const element = byId(id);", helper)
        self.assertIn("if (element) {", helper)
        self.assertIn("element.addEventListener(type, handler);", helper)
        self.assertNotIn("byId(id).addEventListener", self.js)
        bind = self.js.split("function bindCollapsible(id, key, defaultOpen) {", 1)[1].split("async function refreshData", 1)[0]
        self.assertIn("if (!panel) {", bind)

    def test_mobile_safe_area_uses_the_active_theme_background(self):
        self.assertIn('content="width=device-width, initial-scale=1, viewport-fit=cover"', self.html)
        self.assertIn("background: var(--bg)", self.css_rule("html"))
        self.assertIn(
            "padding: env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left)",
            self.css_rule("body"),
        )
        self.assertIn(
            "bottom: calc(1.25rem + env(safe-area-inset-bottom))",
            self.css_rule(".toast"),
        )
        colors = {
            "licht": "#f5f5f5",
            "donker": "#0d1420",
            "ocean": "#eef5fa",
            "warm": "#faf5ee",
            "kerst": "#071d38",
        }
        for theme, color in colors.items():
            block = self.css.split(f'[data-theme="{theme}"] {{', 1)[1].split("}", 1)[0]
            self.assertIn(f"--bg: {color};", block)
            self.assertIn(f'{theme}: "{color}"', self.js)

    def test_native_tap_highlight_is_disabled_but_css_feedback_remains(self):
        self.assertIn("-webkit-tap-highlight-color: transparent", self.css_rule("*"))
        self.assertIn("transform: translateY(0)", self.css_rule("button:active:not(:disabled)"))
        self.assertIn("button:focus-visible", self.css)
        self.assertIn("outline: 3px solid var(--primary)", self.css)

    def test_pwa_icons_are_versioned_and_match_their_dimensions(self):
        self.assertIn('<link rel="icon" href="/icon-192.png?v=1.6.0" type="image/png">', self.html)
        self.assertIn('<link rel="apple-touch-icon" href="/icon-192.png?v=1.6.0">', self.html)
        purposes = set()
        for icon in self.manifest["icons"]:
            src = icon["src"]
            self.assertTrue(src.endswith("?v=1.6.0"))
            path = ROOT / "public" / src.split("?", 1)[0].lstrip("/")
            data = path.read_bytes()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            width = int.from_bytes(data[16:20], "big")
            height = int.from_bytes(data[20:24], "big")
            self.assertEqual(icon["sizes"], f"{width}x{height}")
            self.assertIn(f'"{src}"', self.sw)
            purposes.add(icon["purpose"])
        self.assertEqual(purposes, {"any", "maskable"})

    def test_light_theme_is_neutral_with_a_black_active_tab(self):
        self.assertIn('<html lang="nl" data-theme="licht">', self.html)
        light = self.css.split('[data-theme="licht"] {', 1)[1].split("}", 1)[0]
        self.assert_neutral_theme("licht")
        for value in ("#f5f5f5", "#ffffff", "#eeeeee", "#111111", "#666666", "#d4d4d4"):
            self.assertIn(value, light)
        self.assertIn("--primary: #111111", light)
        self.assertIn("--primary-hover: #000000", light)
        self.assertIn("--tab-active-bg: #000000", light)
        for value in ("#159fd4", "#16a34a", "#3b82f6", "#34d399", "#ec4899"):
            self.assertNotIn(value, light)
        self.assertIn('applyTheme(themes.includes(savedTheme) ? savedTheme : "licht")', self.js)
        self.assertNotIn("preferredTheme", self.js)
        self.assertEqual(self.manifest["background_color"], "#f5f5f5")
        self.assertEqual(self.manifest["theme_color"], "#f5f5f5")

    def test_dark_theme_has_a_subtle_blue_tint(self):
        dark = self.css.split('[data-theme="donker"] {', 1)[1].split("}", 1)[0]
        for value in ("#0d1420", "#172230", "#1d2939", "#edf3fa", "#9aa9bb", "#2b3b4f"):
            self.assertIn(value, dark)
        self.assertIn("--tab-active-bg: #bfd0e2", dark)
        for variable in ("bg", "surface", "surface-alt", "text", "muted", "primary", "accent", "border"):
            match = re.search(rf"--{variable}: (#[0-9a-f]{{6}})", dark)
            self.assertIsNotNone(match, variable)
            color = match.group(1)[1:]
            red, green, blue = (int(color[index:index + 2], 16) for index in (0, 2, 4))
            self.assertGreater(blue, red, variable)
            self.assertGreaterEqual(blue, green, variable)
        self.assertIn("--panel-glow: rgba(96, 165, 250, 0.08)", dark)

    def test_refinement_softens_lines_radii_and_vertical_spacing(self):
        self.assertIn("--panel-border: color-mix(in srgb, var(--border) 65%, transparent)", self.css_rule("html"))
        self.assertIn("--divider: color-mix(in srgb, var(--border) 55%, transparent)", self.css_rule("html"))
        self.assertIn("border: 1px solid var(--panel-border)", self.css_rule(".filters"))
        self.assertIn("border-bottom: 1px solid var(--divider)", self.css_rule(".address-card"))
        self.assertIn("border-radius: 0.8rem", self.css_rule(".filters"))
        self.assertIn("border-radius: 0.75rem", self.css_rule("button"))
        self.assertIn("margin-bottom: 1rem", self.css_rule(".filters"))
        self.assertIn("margin-bottom: 0", self.css_rule(".settings-panel"))
        self.assertIn("padding: 0.85rem 1rem", self.css_rule(".settings-panel"))
        self.assertIn(".panel {\n  padding: 1rem 1.25rem;\n}", self.css)
        self.assertIn("padding: 0.45rem 0.75rem", self.css_rule(".search-field input"))

    def test_panels_have_a_subtle_top_centered_gradient_in_every_theme(self):
        gradient = "--panel-gradient: radial-gradient(ellipse 120% 100% at 50% 0%, var(--panel-glow) 0%, transparent 72%);"
        glows = {
            "licht": "rgba(17, 17, 17, 0.035)",
            "donker": "rgba(96, 165, 250, 0.08)",
            "ocean": "rgba(33, 97, 126, 0.07)",
            "warm": "rgba(138, 79, 45, 0.06)",
            "kerst": "rgba(125, 211, 252, 0.09)",
        }
        for theme, glow in glows.items():
            block = self.css.split(f'[data-theme="{theme}"] {{', 1)[1].split("}", 1)[0]
            self.assertIn(f"--panel-glow: {glow};", block)
            self.assertIn(gradient, block)
        rule = re.search(
            r"(?m)^\.tab-list,\n\.address-heading,\n\.filters,\n\.address-list,\n\.panel,\n\.summary-banner,\n\.activity-panel\s*\{([^}]*)\}",
            self.css,
        )
        self.assertIsNotNone(rule)
        self.assertIn("background-image: var(--panel-gradient);", rule.group(1))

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
        self.assertIn('id="card-toggle"', self.html)
        self.assertIn('class="filter-toggle card-toggle"', self.html)
        self.assertIn('id="card-filter-year"', self.html)
        self.assertIn("🎄", self.html)
        self.assertIn('aria-pressed="false"', self.html)
        self.assertNotIn('id="year-filter"', self.html)
        self.assertNotIn('id="card-filter"', self.html)
        self.assertIn("state.cardFilterActive = !state.cardFilterActive;", self.js)
        self.assertIn('toggle.setAttribute("aria-pressed", String(state.cardFilterActive));', self.js)
        self.assertIn('on("card-filter-year", "change", changeCardYear);', self.js)
        filtered = self.js.split("function filteredAddresses()", 1)[1].split("const ACTION_ICONS", 1)[0]
        self.assertIn("if (state.cardFilterActive && !(address.christmasYears || []).includes(state.cardYear))", filtered)
        toggle = self.css_rule(".card-toggle")
        self.assertIn("width: 2rem", toggle)
        self.assertIn("min-height: 2rem", toggle)
        self.assertRegex(self.css, r"\.filter-toggle,\n\.sort-button\s*\{[^}]*border-radius: 999px")
        pressed = re.search(
            r'\.filter-toggle\[aria-pressed="true"\],\n\.sort-button\[aria-pressed="true"\]\s*\{([^}]*)\}',
            self.css,
        )
        self.assertIsNotNone(pressed)
        self.assertIn("background: var(--primary)", pressed.group(1))
        self.assertIn("color: var(--on-primary)", pressed.group(1))
        self.assertNotIn("in welke jaren jij een kerstkaart hebt verstuurd", self.html)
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

    def test_christmas_cards_have_one_panel_and_colored_category_buttons(self):
        cards = self.html.split('id="view-cards"', 1)[1].split('id="view-settings"', 1)[0]
        self.assertNotIn("<h2>Kerstkaarten</h2>", cards)
        self.assertLess(cards.index('id="card-year"'), cards.index('id="card-category-buttons"'))
        self.assertIn('id="card-category-buttons" class="category-buttons"', cards)
        self.assertNotIn('id="card-category-filter"', self.html + self.js)
        self.assertIn('id="card-list" class="card-list address-list"', cards)
        person = self.css_rule(".card-person")
        self.assertIn("border-bottom: 1px solid var(--divider)", person)
        self.assertIn("background: transparent", person)
        self.assertIn("border-bottom: 0", self.css_rule(".card-person:last-child"))
        category_filter = self.js.split("function renderCardCategoryFilter()", 1)[1].split("function filteredAddresses", 1)[0]
        self.assertIn('const entries = [["all", "Alle"], ...Object.entries(CATEGORIES)];', category_filter)
        self.assertIn('makeElement("button", "category-button", label)', category_filter)
        self.assertIn("button.dataset.category = value;", category_filter)
        self.assertIn('button.setAttribute("aria-pressed", String(active));', category_filter)
        self.assertIn("state.cardCategory = value;", category_filter)
        render_cards = self.js.split("function renderCards()", 1)[1].split("async function toggleYear", 1)[0]
        self.assertIn("const category = state.cardCategory;", render_cards)
        self.assertIn("return category === \"all\" || addressCategory === category", render_cards)
        buttons = self.css_rule(".category-buttons")
        self.assertIn("display: flex", buttons)
        self.assertIn("flex-wrap: wrap", buttons)
        self.assertIn("--cat: #3b82f6", self.css_rule('.category-button[data-category="familie"]'))
        self.assertIn("--cat: #22c55e", self.css_rule('.category-button[data-category="vrienden"]'))
        self.assertIn("--cat: #9ca3af", self.css_rule('.category-button[data-category="overig"]'))
        self.assertIn("background: var(--cat)", self.css_rule(".category-button.active"))
        category_button = self.css_rule(".category-button")
        self.assertIn("border-radius: 999px", category_button)
        self.assertIn("font-size: 0.75rem", category_button)
        self.assertIn("min-height: 1.9rem", category_button)

    def test_card_years_run_through_2040(self):
        available = self.js.split("function availableYears()", 1)[1].split("function fillYearSelect", 1)[0]
        self.assertIn("for (let year = currentYear; year <= 2040; year += 1)", available)
        self.assertIn("years.add(year);", available)

    def test_address_toolbar_shows_the_total_and_add_action(self):
        addresses = self.html.split('id="view-addresses"', 1)[1].split('id="view-cards"', 1)[0]
        toolbar = re.search(r'<div class="address-heading">.*?</div>', addresses, re.DOTALL).group(0)
        self.assertIn('id="address-count"', toolbar)
        self.assertIn('aria-live="polite"', toolbar)
        self.assertIn('id="add-address"', toolbar)
        self.assertIn("+ Adres toevoegen", toolbar)
        self.assertLess(toolbar.index('id="address-count"'), toolbar.index('id="add-address"'))
        rule = self.css_rule(".address-heading")
        self.assertIn("display: flex", rule)
        self.assertIn("justify-content: space-between", rule)
        self.assertIn("background: var(--surface)", rule)
        self.assertIn("border: 1px solid var(--panel-border)", rule)
        render = self.js.split("function renderAddresses()", 1)[1].split("function renderCards()", 1)[0]
        self.assertIn("const total = state.addresses.length", render)
        self.assertIn('${total === 1 ? "adres" : "adressen"} totaal', render)
        self.assertIn("${totalLabel} · ${addresses.length} getoond", render)

    def test_desktop_addresses_use_fixed_aligned_columns(self):
        desktop = self.css.split("@media (min-width: 801px)", 1)[1].split("@media (max-width: 800px)", 1)[0]
        card = re.search(r"\.address-card\s*\{([^}]*)\}", desktop).group(1)
        self.assertIn("display: grid", card)
        self.assertIn(
            "grid-template-columns: minmax(0, 1fr) minmax(0, 2fr) 7rem 7.25rem",
            card,
        )
        for selector, column in (
            (".address-title", 1),
            (".address-details", 2),
            (".year-badges", 3),
            (".address-actions", 4),
        ):
            rule = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", desktop).group(1)
            self.assertIn(f"grid-column: {column}", rule)

    def test_addresses_use_one_compact_list_and_minimal_icon_actions(self):
        self.assertIn('id="address-list" class="address-list"', self.html)
        self.assertNotIn("address-grid", self.html + self.css)
        self.assertNotIn("<h2>Adresboek</h2>", self.html)
        self.assertIn("overflow: hidden", self.css_rule(".address-list"))
        card = self.css_rule(".address-card")
        self.assertIn("display: flex", card)
        self.assertIn("border-bottom: 1px solid var(--divider)", card)
        self.assertNotIn("flex-direction: column", card)
        action = self.css_rule(".address-action")
        self.assertIn("width: 2.25rem", action)
        self.assertIn("height: 2.25rem", action)
        self.assertIn("border: 1px solid var(--border)", action)
        self.assertIn("border-radius: 0.35rem", action)
        self.assertIn("background: var(--surface)", action)
        self.assertIn('actionButton("Bewerk", "edit", "edit-action"', self.js)
        self.assertIn('actionButton("Kopieer", "copy", "copy-action"', self.js)
        self.assertIn('actionButton("Verwijder", "delete", "delete-action"', self.js)
        self.assertIn("const ACTION_ICONS = {", self.js)
        self.assertIn("glyph.innerHTML = ACTION_ICONS[icon]", self.js)
        self.assertIn("stroke: currentColor", self.css_rule(".action-icon svg"))
        self.assertIn('button.setAttribute("aria-label", label)', self.js)
        remove = self.js.split("async function removeAddress", 1)[1].split("async function runImport", 1)[0]
        self.assertIn("window.confirm", remove)
        self.assertLess(remove.index("window.confirm"), remove.index('method: "DELETE"'))

    def test_mobile_address_actions_stay_next_to_the_name(self):
        tablet = self.css.split("@media (max-width: 800px)", 1)[1].split("@media (max-width: 520px)", 1)[0]
        mobile = self.css.split("@media (max-width: 520px)", 1)[1].split("@media (prefers-reduced-motion: reduce)", 1)[0]
        self.assertRegex(tablet, r"\.address-title\s*\{[^}]*flex: 1 1 0;[^}]*min-width: 0;")
        self.assertRegex(tablet, r"\.address-actions\s*\{[^}]*margin-left: auto;")
        self.assertRegex(mobile, r"\.address-card h3\s*\{[^}]*font-size: 0\.9rem;")
        self.assertRegex(mobile, r"\.address-actions\s*\{[^}]*gap: 0\.1rem;")

    def test_categories_have_form_choices_and_colored_dots(self):
        for value, label in (("familie", "Familie"), ("vrienden", "Vrienden/collega's"), ("overig", "Overig")):
            self.assertIn(f'<option value="{value}"', self.html)
            self.assertIn(label, self.html)
        self.assertIn('id="category"', self.html)
        self.assertIn('byId("category").value = CATEGORIES[address?.category] ? address.category : "overig"', self.js)
        self.assertIn("category: byId(\"category\").value", self.js)
        self.assertIn("const dot = makeElement(\"span\", `category-dot category-${category}`)", self.js)
        self.assertIn('dot.setAttribute("aria-label", `Categorie: ${CATEGORIES[category]}`)', self.js)
        self.assertIn("#3b82f6", self.css_rule(".category-familie"))
        self.assertIn("#22c55e", self.css_rule(".category-vrienden"))
        self.assertIn("#9ca3af", self.css_rule(".category-overig"))
        self.assertIn('fullName(address)', self.js)
        self.assertNotIn('Categorie: ${address.category', self.js)
        self.assertNotIn('Kerstkaartjaren:', self.js)

    def test_all_static_javascript_ids_exist(self):
        ids = set(re.findall(r'\bid="([^"]+)"', self.html))
        referenced = set(re.findall(r'byId\("([^"]+)"\)', self.js))
        self.assertEqual(referenced - ids, set())


if __name__ == "__main__":
    unittest.main()
