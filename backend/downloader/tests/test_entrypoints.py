"""The three CLI entry points behave the same way.

    python core/ytmovie.py ...        the launcher (Windows, Linux, macOS)
    ./core/ytmovie.sh ...             the bash launcher, which calls the former
    python manage.py ytmovie ...      the Django command

Each test runs real processes on a COPY of the project (its own root, `.env` and database): the
real tree is never touched, and root detection is truly exercised.
"""

import os
import shutil
import site
import subprocess
import sys
import tempfile
import unittest
import venv
from pathlib import Path

from django.test import SimpleTestCase

ROOT = Path(__file__).resolve().parents[2]
BASH = shutil.which("bash") or ""  # empty: absent (tests that need it are then skipped)
FFMPEG = bool(shutil.which("ffmpeg"))
POSIX = os.name == "posix"
BAD_URL = "https://vimeo.com/1"  # rejected before any network access: message and code 2
DEFAULT_ENV = "DJANGO_DEBUG=True\n"
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "tests", "node_modules", ".venv")


def make_project(parent: Path, env_file: str = DEFAULT_ENV) -> Path:
    """Minimal copy of the project: config, core, downloader, manage.py, requirements.txt."""
    root = parent / "projet"
    root.mkdir()
    for name in ("accounts", "config", "core", "downloader"):
        shutil.copytree(ROOT / name, root / name, ignore=IGNORE)
    for name in ("manage.py", "requirements.txt"):
        shutil.copy2(ROOT / name, root / name)
    (root / ".env").write_text(env_file, encoding="utf-8")
    return root


def clean_env(path: str | None = None, **extra: str) -> dict[str, str]:
    """Test environment: no developer setting leaks into the subprocesses."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("YTMOVIE_", "DJANGO_", "VIRTUAL_ENV"))}
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    # `python3` of the bash launcher: this test's one (it has the dependencies), not one that would install them.
    env["PATH"] = path if path is not None else os.pathsep.join([str(Path(sys.executable).parent), env.get("PATH", "")])
    env.update(extra)
    return env


def commands(root: Path) -> dict[str, list[str]]:
    entry = {
        "lanceur": [sys.executable, str(root / "core" / "ytmovie.py")],
        "manage.py": [sys.executable, str(root / "manage.py"), "ytmovie"],
    }
    if BASH:
        entry["ytmovie.sh"] = [BASH, str(root / "core" / "ytmovie.sh")]
    return entry


def execute(command: list[str], *args: str, cwd: Path | None = None, env: dict[str, str] | None = None):
    return subprocess.run(
        [*command, *args],
        cwd=cwd,
        env=env or clean_env(),
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=180,
    )


class EntryPointCase(SimpleTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.parent = Path(self.tmp.name)

    def assert_same(self, results: dict, *, code=None):
        """Same exit code, standard output and error output for all entry points."""
        names = list(results)
        first = results[names[0]]
        for name in names[1:]:
            with self.subTest(entree=f"{names[0]} / {name}"):
                self.assertEqual(
                    (first.returncode, first.stdout, first.stderr),
                    (results[name].returncode, results[name].stdout, results[name].stderr),
                )
        if code is not None:
            self.assertEqual(first.returncode, code, first.stderr)


@unittest.skipUnless(FFMPEG, "FFmpeg requis")
class SameResultTests(EntryPointCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = make_project(Path(cls._tmp.name))
        execute(commands(cls.root)["lanceur"], BAD_URL, "-y", cwd=cls.root)  # create the database once for all

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()
        super().tearDownClass()

    def run_all(self, *args, env=None):
        return {name: execute(command, *args, cwd=self.root, env=env) for name, command in commands(self.root).items()}

    def test_invalid_url_gives_the_same_message_and_exit_code_2(self):
        results = self.run_all(BAD_URL, "-y")
        self.assert_same(results, code=2)
        self.assertIn("Seules les URL YouTube", results["lanceur"].stderr)

    def test_no_secret_key_is_needed_whatever_the_entry_point(self):
        results = self.run_all(BAD_URL, "-y", env=clean_env(DJANGO_DEBUG="False"))
        self.assert_same(results, code=2)
        for name, result in results.items():
            self.assertNotIn("Traceback", result.stderr, name)
            self.assertNotIn("DJANGO_SECRET_KEY", result.stderr, name)

    def test_no_warning_about_the_development_key(self):
        for name, result in self.run_all(BAD_URL, "-y").items():
            self.assertNotIn("UserWarning", result.stderr, name)

    def test_conflicting_cookie_settings_are_reported_identically(self):
        env = clean_env(YTMOVIE_COOKIES_FILE="/tmp/c.txt", YTMOVIE_COOKIES_FROM_BROWSER="firefox")
        results = self.run_all(BAD_URL, "-y", env=env)
        self.assert_same(results, code=1)
        err = results["lanceur"].stderr
        self.assertIn("Erreur : Configuration invalide", err)
        self.assertIn("YTMOVIE_COOKIES_FILE", err)
        self.assertNotIn("Traceback", err)

    def test_invalid_setting_is_an_error_message_not_a_traceback(self):
        env = clean_env(YTMOVIE_FRAGMENT_THREADS="abc")
        results = self.run_all(BAD_URL, "-y", env=env)
        for name, result in results.items():
            with self.subTest(entree=name):
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("YTMOVIE_FRAGMENT_THREADS", result.stderr)
        # launchers present the error; manage.py lets Django present its own
        self.assert_same({k: v for k, v in results.items() if k != "manage.py"})
        self.assertIn("Erreur : Configuration invalide", results["lanceur"].stderr)
        self.assertNotIn("Traceback", results["lanceur"].stderr)

    def test_help_has_the_same_options_everywhere(self):
        results = self.run_all("--help")
        for name, result in results.items():
            with self.subTest(entree=name):
                self.assertEqual(result.returncode, 0, result.stderr)
                for flag in (
                    "--output",
                    "--name",
                    "--profile",
                    "--quality",
                    "--audio-lang",
                    "--subs",
                    "--auto-subs",
                    "--cookies",
                    "--cookies-from-browser",
                    "--yes",
                ):
                    self.assertIn(flag, result.stdout)
                self.assertIn("Télécharge une vidéo YouTube ou Facebook", result.stdout.replace("\n", " "))
                self.assertIn("Codes de sortie", result.stdout.replace("\n", " "))
        for name in ("lanceur", "ytmovie.sh"):
            if name in results:
                self.assertIn("--update", results[name].stdout)
        self.assertNotIn("--update", results["manage.py"].stdout)


@unittest.skipUnless(FFMPEG, "FFmpeg requis")
class FirstRunTests(EntryPointCase):
    def test_every_entry_point_creates_the_database_then_stays_quiet(self):
        for name in commands(ROOT):
            with self.subTest(entree=name), tempfile.TemporaryDirectory() as tmp:
                root = make_project(Path(tmp))
                command = commands(root)[name]
                first = execute(command, BAD_URL, "-y", cwd=root)
                self.assertEqual(first.returncode, 2, first.stderr)
                self.assertIn("Initialisation de la base de données", first.stdout)
                self.assertTrue((root / "db.sqlite3").exists())
                second = execute(command, BAD_URL, "-y", cwd=root)
                self.assertNotIn("Initialisation", second.stdout)

    def test_the_launcher_does_not_create_a_second_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(Path(tmp))
            for name, command in commands(root).items():
                execute(command, BAD_URL, "-y", cwd=root)
            self.assertFalse((root / "core" / ".venv").exists())
            self.assertFalse((root / ".venv").exists(), "l'interpréteur courant a déjà les dépendances")


@unittest.skipUnless(FFMPEG, "FFmpeg requis")
class MissingFfmpegTests(EntryPointCase):
    def test_same_clear_message_everywhere_before_anything_is_installed(self):
        bin_dir = self.parent / "bin"
        bin_dir.mkdir()
        wrapper = bin_dir / "python3"
        wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
        wrapper.chmod(0o755)
        for tool in ("dirname", "readlink"):  # used by ytmovie.sh; none provides FFmpeg
            (bin_dir / tool).symlink_to(str(shutil.which(tool)))
        root = make_project(self.parent)
        results = {
            n: execute(c, BAD_URL, "-y", cwd=root, env=clean_env(path=str(bin_dir))) for n, c in commands(root).items()
        }
        self.assert_same(results, code=1)
        err = results["lanceur"].stderr
        self.assertIn("Erreur : FFmpeg est requis", err)
        self.assertIn("apt install ffmpeg", err)
        self.assertFalse((root / ".venv").exists())


@unittest.skipUnless(POSIX and BASH and FFMPEG, "bash, POSIX et FFmpeg requis")
class LauncherTests(EntryPointCase):
    def system_python(self) -> str:
        """A system Python WITHOUT the dependencies (it must go through .venv), else the test is skipped."""
        for folder in ("/usr/bin", "/usr/local/bin"):
            candidate = shutil.which("python3", path=folder)
            if not candidate:
                continue
            ok = subprocess.run([candidate, "-c", "import sys; sys.exit(sys.version_info < (3, 12))"]).returncode == 0
            bare = subprocess.run([candidate, "-c", "import django"], capture_output=True).returncode != 0
            if ok and bare:
                return folder
        self.skipTest("aucun Python 3.12 du système sans Django pour ce test")

    def fake_root_venv(self, root: Path) -> None:
        """A .venv at the root whose interpreter finds the dependencies of the test interpreter."""
        venv.EnvBuilder(with_pip=False).create(root / ".venv")
        (site_dir,) = list((root / ".venv" / "lib").glob("python*/site-packages"))
        paths = [p for p in site.getsitepackages() if Path(p).is_dir()]
        (site_dir / "deps_du_projet.pth").write_text("\n".join(paths) + "\n")

    def test_the_root_venv_is_used_even_from_a_python_without_dependencies(self):
        folder = self.system_python()
        root = make_project(self.parent)
        self.fake_root_venv(root)
        other = self.parent / "ailleurs"
        other.mkdir()
        env = clean_env(path=f"{folder}:/bin")
        result = execute([BASH, str(root / "core" / "ytmovie.sh")], BAD_URL, "-y", cwd=other, env=env)
        # The system Python lacks Django: the address is only judged if the script switched to .venv.
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("Seules les URL YouTube", result.stderr)
        self.assertFalse((root / "core" / ".venv").exists())

    def test_it_works_through_a_symlink_from_any_folder(self):
        root = make_project(self.parent)
        link = self.parent / "bin" / "ytmovie"
        link.parent.mkdir()
        link.symlink_to(root / "core" / "ytmovie.sh")
        other = self.parent / "ailleurs"
        other.mkdir()
        result = execute([str(link)], BAD_URL, "-y", cwd=other)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertTrue(
            (root / "db.sqlite3").exists(), "la racine du projet doit être celle du script, pas le dossier courant"
        )
        self.assertFalse((other / "db.sqlite3").exists())

    def test_reset_removes_the_root_venv_and_nothing_else(self):
        folder = self.system_python()
        root = make_project(self.parent)
        self.fake_root_venv(root)
        (root / "core" / "garde.txt").write_text("x")
        result = execute(
            [BASH, str(root / "core" / "ytmovie.sh")], "--reset", cwd=root, env=clean_env(path=f"{folder}:/bin")
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(".venv supprimé", result.stdout)
        self.assertFalse((root / ".venv").exists())
        self.assertTrue((root / "core" / "garde.txt").exists())
        again = execute(
            [BASH, str(root / "core" / "ytmovie.sh")], "--reset", cwd=root, env=clean_env(path=f"{folder}:/bin")
        )
        self.assertIn("Aucun environnement", again.stdout)

    def test_a_script_outside_a_project_explains_what_is_wrong(self):
        core = self.parent / "core"
        core.mkdir()
        shutil.copy2(ROOT / "core" / "ytmovie.sh", core / "ytmovie.sh")
        (core / "ytmovie.py").write_text("print('ne doit pas tourner')\n")
        result = execute([BASH, str(core / "ytmovie.sh")], "--help", cwd=self.parent)
        self.assertEqual(result.returncode, 1)
        self.assertIn("racine du projet introuvable", result.stderr)
        self.assertNotIn("ne doit pas tourner", result.stdout)

    def test_arguments_and_exit_code_reach_the_python_launcher_unchanged(self):
        root = self.parent / "projet"
        (root / "core").mkdir(parents=True)
        (root / "manage.py").write_text("")
        shutil.copy2(ROOT / "core" / "ytmovie.sh", root / "core" / "ytmovie.sh")
        (root / "core" / "ytmovie.py").write_text(
            "import os, sys\nprint(repr(sys.argv[1:]), os.getcwd())\nraise SystemExit(7)\n"
        )
        work = self.parent / "travail"
        work.mkdir()
        result = execute([BASH, str(root / "core" / "ytmovie.sh")], "https://youtu.be/x y", "-n", "mon nom", cwd=work)
        self.assertEqual(result.returncode, 7)
        self.assertIn("['https://youtu.be/x y', '-n', 'mon nom']", result.stdout)
        self.assertIn(str(work.resolve()), result.stdout, "le dossier courant doit être conservé (-o relatif)")


class ProjectHygieneTests(SimpleTestCase):
    def test_no_launcher_refers_to_a_venv_inside_core(self):
        for name in ("ytmovie.py", "ytmovie.sh", "environment.py"):
            text = (ROOT / "core" / name).read_text(encoding="utf-8")
            self.assertNotIn("core/.venv", text, name)
            self.assertNotIn('SCRIPT_DIR / ".venv"', text, name)

    def test_the_shell_launcher_holds_no_logic_duplicated_from_python(self):
        text = (ROOT / "core" / "ytmovie.sh").read_text(encoding="utf-8")
        for duplicated in ("pip install", "ffmpeg -version", "ensurepip", "rm -rf"):
            self.assertNotIn(duplicated, text)

    def test_gitignore_covers_the_single_venv(self):
        lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.assertTrue(any(line.strip().rstrip("/") in (".venv", "/.venv", ".venv*") for line in lines), lines[:12])
