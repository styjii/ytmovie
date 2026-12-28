"""Preparation of the CLI runtime environment.

The project has a SINGLE virtual environment: `.venv` at the root. The web application,
`python manage.py ytmovie` and the launchers (`core/ytmovie.py`, `core/ytmovie.sh`) use it with the
same dependencies (`requirements.txt`).

This module imports neither Django nor yt-dlp at load time: it must run before they are installed.
Its errors are all `YTMovieError`, shown as is by the launchers.
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
import venv
from pathlib import Path
from typing import Any

from .errors import YTMovieError

MIN_PYTHON = (3, 12)  # Django 6.1, like the web application
# Project root: the folder holding `manage.py` and `core/`, whatever the current folder or the
# symlink used to call the launcher (`__file__` is resolved).
PROJECT_ROOT = Path(__file__).resolve().parent.parent
VENV_DIR = PROJECT_ROOT / ".venv"
REQUIREMENTS = PROJECT_ROOT / "requirements.txt"  # same dependencies as the web application
FALLBACK_REQUIREMENTS = ("yt-dlp[default]", "curl_cffi")  # if requirements.txt were missing
UPDATE_REQUIREMENTS = ("yt-dlp[default]", "curl_cffi")  # what --update upgrades
# Run by the interpreter to check: prints the missing packages, one per line. A single
# implementation for both the current interpreter and the .venv one.
_MISSING_CODE = (
    "import sys\n"
    "from importlib import metadata\n"
    "for name in sys.argv[1:]:\n"
    "    try:\n"
    "        metadata.distribution(name)\n"
    "    except metadata.PackageNotFoundError:\n"
    "        print(name)\n"
)
VENV_HINT = "Sous Xubuntu / Ubuntu : sudo apt install python3-venv"


def check_python_version() -> None:
    if sys.version_info < MIN_PYTHON:
        raise YTMovieError("Python %d.%d ou supérieur est requis." % MIN_PYTHON)


def venv_python() -> Path:
    return VENV_DIR / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def in_project_venv() -> bool:
    try:
        return Path(sys.prefix).resolve() == VENV_DIR.resolve()
    except OSError:
        return False


def required_packages(path: Path | None = None) -> list[str]:
    """Package names of requirements.txt (without versions, extras or comments)."""
    path = REQUIREMENTS if path is None else path
    if not path.exists():
        lines = list(FALLBACK_REQUIREMENTS)
    else:
        lines = path.read_text(encoding="utf-8").splitlines()
    names = []
    for line in lines:
        line = line.split("#", 1)[0].strip()
        found = re.match(r"[A-Za-z0-9][A-Za-z0-9._-]*", line)
        if found and not line.startswith(("git+", "http")):
            names.append(found.group(0))
    return names


def missing_dependencies(py: Path | None = None) -> list[str]:
    """Packages of requirements.txt missing from interpreter `py` (default: the current one)."""
    names = required_packages()
    result = subprocess.run([str(py or sys.executable), "-c", _MISSING_CODE, *names], capture_output=True, text=True)
    if result.returncode:  # unusable interpreter: consider everything missing
        return names
    return result.stdout.split()


def pip_install(py: Path) -> None:
    quiet: dict[str, Any] = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    subprocess.run([str(py), "-m", "pip", "install", "--upgrade", "pip"], **quiet)
    if REQUIREMENTS.exists():
        cmd = [str(py), "-m", "pip", "install", "-r", str(REQUIREMENTS)]
    else:
        cmd = [str(py), "-m", "pip", "install", *FALLBACK_REQUIREMENTS]
    if subprocess.run(cmd).returncode:
        raise YTMovieError("Installation des dépendances impossible. Vérifiez votre connexion puis réessayez.")


def create_environment() -> Path:
    """Return the .venv interpreter, creating the environment if it does not exist."""
    py = venv_python()
    if py.exists():
        return py
    if VENV_DIR.exists() and any(VENV_DIR.iterdir()):
        # Never deleted: it may come from another system (Windows/WSL) or another tool.
        if (VENV_DIR / "pyvenv.cfg").is_file():  # a real venv, but from another system or broken: --reset deletes it
            advice = "Il a été créé sous un autre système ou il est cassé : supprimez-le (python3 core/ytmovie.py --reset) puis relancez."
        else:  # --reset would refuse to touch it: not a venv
            advice = (
                "Ce n'est pas un environnement virtuel : déplacez ou supprimez ce dossier vous-même, puis relancez."
            )
        raise YTMovieError(f"{VENV_DIR} existe mais ne contient pas d'interpréteur utilisable ici ({py}).\n{advice}")
    if importlib.util.find_spec("ensurepip") is None:
        raise YTMovieError(f"Le module venv (ensurepip) est absent.\n{VENV_HINT}")
    print(f"Création de l'environnement du projet : {VENV_DIR}")
    created_here = not VENV_DIR.exists()
    try:
        venv.EnvBuilder(with_pip=True).create(VENV_DIR)
    except Exception as exc:  # incomplete ensurepip/venv, write permissions, etc.
        if created_here:
            shutil.rmtree(VENV_DIR, ignore_errors=True)  # no half-created .venv
        raise YTMovieError(f"Création de .venv impossible : {exc}\n{VENV_HINT}") from exc
    return py


def _install_missing(py: Path) -> None:
    missing = missing_dependencies(py)
    if missing:
        print(f"Installation des dépendances du projet dans .venv ({', '.join(missing)})…")
        pip_install(py)


def environment_ready() -> bool:
    """Tell whether the environment that would be used has all dependencies. Changes nothing."""
    if in_project_venv():
        return not missing_dependencies()
    py = venv_python()
    return not missing_dependencies(py if py.exists() else None)


def ensure_environment(entry_script: Path) -> None:
    """Ensure the program runs with all project dependencies.

    - inside `.venv`: install what is missing and continue;
    - `.venv` exists but is not active: install what is missing and relaunch `entry_script` in it;
    - no `.venv` but the current interpreter has everything: use it as is, create nothing;
    - otherwise: create `.venv`, install, relaunch.
    """
    if in_project_venv():
        _install_missing(Path(sys.executable))
        return
    py = venv_python()
    if not py.exists():
        if not missing_dependencies():
            return
        py = create_environment()
    _install_missing(py)
    argv = [str(py), str(Path(entry_script).resolve()), *sys.argv[1:]]
    if os.name == "nt":  # os.execv misbehaves on Windows
        raise SystemExit(subprocess.call(argv))
    os.execv(str(py), argv)


def update_dependencies() -> None:
    """`--update`: create .venv if needed, then update yt-dlp (YouTube changes often)."""
    py = create_environment()
    subprocess.run([str(py), "-m", "pip", "install", "--upgrade", "pip"], check=False)
    if subprocess.run([str(py), "-m", "pip", "install", "--upgrade", *UPDATE_REQUIREMENTS]).returncode:
        raise YTMovieError("Mise à jour impossible. Vérifiez votre connexion puis réessayez.")
    version = subprocess.run(
        [str(py), "-c", "import yt_dlp.version as v; print(v.__version__)"], capture_output=True, text=True
    ).stdout.strip()
    print(f"yt-dlp est à jour{f' ({version})' if version else ''}. Redémarrez le serveur web s'il tourne.")


def reset_environment() -> None:
    """`--reset`: delete .venv (recreated at the next launch)."""
    if not VENV_DIR.exists():
        print("Aucun environnement .venv à supprimer.")
        return
    if not (VENV_DIR / "pyvenv.cfg").is_file():
        raise YTMovieError(f"{VENV_DIR} n'est pas un environnement virtuel : rien n'a été supprimé.")
    if in_project_venv():
        raise YTMovieError(
            "Ce programme tourne dans .venv : impossible de le supprimer de l'intérieur.\n"
            "Quittez l'environnement (commande « deactivate ») puis relancez --reset."
        )
    shutil.rmtree(VENV_DIR)
    print("Environnement .venv supprimé. Il sera recréé au prochain lancement.")
    active = os.environ.get("VIRTUAL_ENV")
    if active and Path(active).resolve() == VENV_DIR.resolve():
        print("Il est encore activé dans ce terminal : tapez « deactivate ».")


def bootstrap_django() -> None:
    """Load the project's Django application (settings, .env) for the CLI.

    The CLI has no logic of its own: it uses the web services (`downloader/`), hence the same
    configuration, cookies and error messages. Database and configuration validation are handled by
    `downloader.cli`, so `python manage.py ytmovie` behaves exactly like the launcher.
    """
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    os.environ.setdefault("YTMOVIE_CLI", "1")  # no web server: the secret key is not required
    import django
    from django.core.exceptions import ImproperlyConfigured

    try:
        django.setup()
    except ImproperlyConfigured as exc:  # invalid .env or environment variable
        raise YTMovieError(f"Configuration invalide : {exc}") from None
