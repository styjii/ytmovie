"""Garde-fous de l'interface : contrat template/JavaScript et logique de suivi (Node)."""

import re
import shutil
import subprocess
from pathlib import Path

from django.test import SimpleTestCase

APP = Path(__file__).resolve().parent.parent
TEMPLATES = APP / "templates" / "downloader"
JS = APP / "static" / "downloader" / "js"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class TemplateScriptContractTests(SimpleTestCase):
    """Un `$("#id")` sans élément correspondant fait planter la page au chargement."""

    def ids(self, *names: str) -> set[str]:
        html = "".join(read(TEMPLATES / name) for name in names)
        return set(re.findall(r'\bid="([\w-]+)"', html))

    def test_main_js_ids_exist_in_index_template(self):
        wanted = set(re.findall(r'\$\("#([\w-]+)"\)', read(JS / "main.js")))
        missing = wanted - self.ids("base.html", "_topbar.html", "index.html")
        self.assertFalse(missing, f"Éléments utilisés par main.js et absents de index.html : {sorted(missing)}")

    def test_cookies_js_ids_exist_in_cookies_template(self):
        wanted = set(re.findall(r'\$\("#([\w-]+)"\)', read(JS / "cookies.js")))
        missing = wanted - self.ids("base.html", "_topbar.html", "cookies.html")
        self.assertFalse(missing, f"Éléments utilisés par cookies.js et absents de cookies.html : {sorted(missing)}")

    def test_waitlist_js_ids_exist_in_waitlist_template(self):
        wanted = set(re.findall(r'\$\("#([\w-]+)"\)', read(JS / "waitlist.js")))
        missing = wanted - self.ids("base.html", "_topbar.html", "waitlist.html")
        self.assertFalse(missing, f"Éléments utilisés par waitlist.js et absents de waitlist.html : {sorted(missing)}")

    def test_options_form_js_ids_exist_in_the_shared_fields(self):
        """Le formulaire d'options (options-form.js) est piloté par les champs partagés `_options_fields.html`."""
        wanted = set(re.findall(r'\bq\("#([\w-]+)"\)', read(JS / "options-form.js")))
        self.assertTrue(wanted, "aucun identifiant trouvé : le motif de recherche ne correspond plus au code")
        missing = wanted - self.ids("_options_fields.html")
        self.assertFalse(missing, f"Éléments utilisés par options-form.js et absents de _options_fields.html : {sorted(missing)}")

    def test_both_pages_include_the_shared_fields_and_define_their_form_root(self):
        for page in ("index.html", "waitlist.html"):
            source = read(TEMPLATES / page)
            self.assertIn('{% include "downloader/_options_fields.html" %}', source, page)
            self.assertIn('id="options-form"', source, page)
            self.assertNotIn('id="profile-choices"', source, f"{page} ne doit pas dupliquer les champs partagés")

    def test_main_js_waitlist_button_exists(self):
        self.assertIn("waitlist-btn", self.ids("index.html"))

    def test_icons_used_exist_in_sprite(self):
        sprite = set(re.findall(r'<symbol id="i-([\w-]+)"', read(TEMPLATES / "base.html")))
        used: set[str] = set()
        for name in ("main.js", "cookies.js", "dom.js", "waitlist.js", "options-form.js"):
            source = read(JS / name)
            for args in re.findall(r"\bicon\(([^)]*)\)", source):
                # Valeurs passées à icon() : premier argument ou branches d'un ternaire (pas les comparaisons).
                used.update(re.findall(r'(?:^|[?:])\s*"([\w-]+)"', args))
            for body in re.findall(r"(?:PILL_ICONS|TOAST_ICONS)\s*=\s*\{([^}]*)\}", source):
                used.update(re.findall(r':\s*"([\w-]+)"', body))
        for name in ("base.html", "_topbar.html", "index.html", "cookies.html", "waitlist.html", "_options_fields.html"):
            used.update(re.findall(r'href="#i-([\w-]+)"', read(TEMPLATES / name)))
        used.discard("")
        self.assertFalse(used - sprite, f"Icônes absentes du sprite : {sorted(used - sprite)}")

    def test_merge_panel_present(self):
        ids = self.ids("index.html")
        self.assertTrue({"job-post", "post-title", "post-detail", "post-elapsed"} <= ids)


class JobTrackingLogicTests(SimpleTestCase):
    """Exécute les tests Node de la logique sans DOM (jobs.js, waitlist-logic.js) ; ignorés si Node est absent."""

    def test_node_suite(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js introuvable : tests de la logique de suivi ignorés.")
        suites = sorted((Path(__file__).resolve().parent / "js").glob("*.test.mjs"))
        result = subprocess.run(
            [node, "--test", *map(str, suites)],
            capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stdout[-3000:] + result.stderr[-1000:])
