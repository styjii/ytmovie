"""En-tête et navigation : même structure sur toutes les pages, icônes + libellés, sous-menu des thèmes."""

import re
from pathlib import Path

from django.contrib.auth import get_user_model
from django.test import TestCase

ROOT = Path(__file__).resolve().parents[1]
CSS = (ROOT / "static" / "downloader" / "css" / "app.css").read_text(encoding="utf-8")
PAGES = {"index": "/", "waitlist": "/waitlist/", "cookies": "/settings/cookies/"}
NAV = [  # (page, adresse, icône, libellé)
    ("index", "/", "i-download", "Télécharger"),
    ("waitlist", "/waitlist/", "i-list", "Liste d'attente"),
    ("cookies", "/settings/cookies/", "i-cookie", "Cookies"),
]


class NavigationMarkupTests(TestCase):
    def setUp(self):  # la page Cookies exige une session : un administrateur la voit en entier
        self.client.force_login(get_user_model().objects.create_superuser("root", "r@x.fr", "pw"))

    def page(self, name: str) -> str:
        response = self.client.get(PAGES[name])
        self.assertEqual(response.status_code, 200, name)
        return response.content.decode()

    def test_cookies_page_without_permission_keeps_the_header(self):
        """Sans la permission, la page explique pourquoi et le lien « Cookies » n'est pas proposé."""
        client = self.client_class()
        client.force_login(get_user_model().objects.create_user("simple", password="pw", is_staff=True))
        response = client.get(PAGES["cookies"])
        html = response.content.decode()
        self.assertIn('<nav class="nav"', html)
        self.assertNotIn('href="/settings/cookies/"', html)
        self.assertIn("manage_cookies", html)
        self.assertNotIn("{#", html)
        self.assertNotIn("{%", html)

    def test_every_page_has_the_same_navigation_with_icons_and_labels(self):
        for name in PAGES:
            html = self.page(name)
            nav = html[html.index('<nav class="nav"'):html.index("</nav>")]
            links = re.findall(r'<a class="nav__link" href="([^"]+)" title="([^"]+)"([^>]*)>(.*?)</a>', nav, re.S)
            self.assertEqual([(h, t) for h, t, _, _ in links], [(href, label) for _, href, _, label in NAV], name)
            for (_, _, icon, label), (_, _, attrs, inner) in zip(NAV, links):
                self.assertIn(f'<use href="#{icon}"/>', inner, f"{name}: icône de « {label} »")
                self.assertIn(f"<span>{label}</span>", inner, f"{name}: libellé de « {label} »")
                self.assertIn('aria-hidden="true"', inner, "l'icône décorative est masquée aux lecteurs d'écran")

    def test_no_template_syntax_leaks_into_the_pages(self):
        for name in PAGES:
            html = self.page(name)
            self.assertNotIn("{#", html, name)
            self.assertNotIn("{%", html, name)

    def test_only_the_current_page_is_marked_active(self):
        for name in PAGES:
            html = self.page(name)
            current = re.findall(r'href="([^"]+)"[^>]*aria-current="page"', html)
            self.assertEqual(current, [PAGES[name]], name)

    def test_theme_menu_is_a_submenu_with_a_labelled_trigger(self):
        for name in PAGES:
            html = self.page(name)
            self.assertRegex(html, r'id="theme-trigger"[^>]*aria-haspopup="true"[^>]*aria-expanded="false"[^>]*aria-controls="theme-switch"', name)
            self.assertIn('id="theme-menu" data-open="false"', html)
            self.assertEqual(len(re.findall(r'role="radio"', html)), 3, name)
            self.assertIn('id="i-palette"', html)

    def test_no_inline_style_in_templates(self):  # la CSP n'autorise pas style=""
        for template in (ROOT / "templates" / "downloader").glob("*.html"):
            self.assertNotRegex(template.read_text(encoding="utf-8"), r'<[^>]+\sstyle="', template.name)


class NavigationStyleTests(TestCase):
    def test_the_three_navigation_tiers_exist(self):
        for rule in ("@media (max-width: 1023px)", "@media (max-width: 720px)", "@media (min-width: 1280px)", "@media (min-width: 1680px)"):
            self.assertIn(rule, CSS)

    def test_phone_tab_bar_does_not_sit_inside_a_containing_block(self):
        # Une barre `position: fixed` dans un parent qui a un backdrop-filter se positionnerait par rapport à lui.
        phone = CSS[CSS.index("@media (max-width: 720px) {\n  :root { --dock"):]
        phone = phone[:phone.index("\n}\n")]
        self.assertIn(".topbar { position: static; -webkit-backdrop-filter: none; backdrop-filter: none; }", phone)
        self.assertIn("position: fixed", phone)

    def test_content_above_the_tab_bar_uses_the_dock_variable(self):
        for selector in (".toasts {", ".confirm-bar { position: sticky;"):
            rule = CSS[CSS.index(selector):].split("\n")[0]
            self.assertIn("var(--dock)", rule, selector)

    def test_braces_are_balanced(self):
        self.assertEqual(CSS.count("{"), CSS.count("}"))
