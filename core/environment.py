"""Préparation de l'environnement d'exécution de la CLI.

Crée `.venv` à côté de `core/`, y installe les dépendances du projet et relance le programme
dedans si l'interpréteur courant ne les a pas ; charge ensuite l'application Django du projet.

Ce module n'importe ni Django ni yt-dlp au chargement : il doit pouvoir tourner avant leur
installation.
"""

from __future__ import annotations

import os
import subprocess
import sys
import venv
from pathlib import Path

MIN_PYTHON = (3, 12)  # Django 6.1, comme l'application web
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
VENV_DIR = SCRIPT_DIR / ".venv"
REQUIREMENTS = PROJECT_ROOT / "requirements.txt"  # les mêmes dépendances que l'application web
IMPORT_CHECK = "import django, yt_dlp, environ"


def check_python_version() -> None:
    if sys.version_info < MIN_PYTHON:
        raise SystemExit("Python %d.%d ou supérieur est requis." % MIN_PYTHON)


def venv_python() -> Path:
    return VENV_DIR / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def in_project_venv() -> bool:
    try:
        return Path(sys.prefix).resolve() == VENV_DIR.resolve()
    except OSError:
        return False


def pip_install(py: Path) -> None:
    cmd = [str(py), "-m", "pip", "install", "--upgrade", "pip"]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if REQUIREMENTS.exists():
        cmd = [str(py), "-m", "pip", "install", "-r", str(REQUIREMENTS)]
    else:
        cmd = [str(py), "-m", "pip", "install", "yt-dlp[default]", "curl_cffi"]
    if subprocess.run(cmd).returncode:
        raise SystemExit("Installation des dépendances impossible. Vérifie ta connexion puis réessaie.")


def dependencies_available(py: Path | None = None) -> bool:
    """Django et yt-dlp sont-ils installés (dans l'interpréteur courant, ou dans `py`) ?"""
    if py is None:
        try:
            exec(IMPORT_CHECK, {})
        except ImportError:
            return False
        return True
    return subprocess.run(
        [str(py), "-c", IMPORT_CHECK], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    ).returncode == 0


def ensure_environment(entry_script: Path) -> None:
    """S'assure que les dépendances du projet sont là ; sinon crée .venv, les y installe et
    relance `entry_script` dans cet environnement.

    Si l'interpréteur courant a déjà Django et yt-dlp (environnement du projet activé), il est
    utilisé tel quel."""
    if dependencies_available():
        return
    if in_project_venv():
        print("Installation des dépendances dans .venv…")
        pip_install(Path(sys.executable))
        return

    py = venv_python()
    if not py.exists():
        print(f"Création de l'environnement local : {VENV_DIR}")
        try:
            venv.EnvBuilder(with_pip=True, clear=VENV_DIR.exists()).create(VENV_DIR)
        except Exception as exc:  # ensurepip/venv absent, droits, etc.
            raise SystemExit(
                f"Création de .venv impossible : {exc}\n"
                "Sous Xubuntu / Ubuntu : sudo apt install python3-venv"
            )
    if not dependencies_available(py):
        print("Installation des dépendances dans .venv…")
        pip_install(py)

    argv = [str(py), str(Path(entry_script).resolve()), *sys.argv[1:]]
    if os.name == "nt":  # os.execv se comporte mal sous Windows
        raise SystemExit(subprocess.call(argv))
    os.execv(str(py), argv)


def bootstrap_django() -> None:
    """Charge l'application Django du projet (réglages, .env, base) pour la CLI.

    La CLI n'a pas de logique propre : elle utilise les services de l'interface web (`downloader/`),
    donc la même configuration (.env), les mêmes cookies (importés dans l'interface ou indiqués dans
    .env), les mêmes noms de fichiers et les mêmes messages d'erreur."""
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    os.environ.setdefault("YTMOVIE_CLI", "1")  # pas de serveur web : la clé secrète n'est pas exigée
    import django

    django.setup()
    from django.core.management import call_command
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    executor = MigrationExecutor(connection)
    if executor.migration_plan(executor.loader.graph.leaf_nodes()):
        print("Initialisation de la base de données (migrate)…")
        call_command("migrate", interactive=False, verbosity=0)
