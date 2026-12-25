"""Préparation de l'environnement d'exécution de la CLI.

Le projet n'a qu'UN environnement virtuel : `.venv` à la racine, celui du README
(`python -m venv .venv`). L'application web, `python manage.py ytmovie` et les lanceurs
(`core/ytmovie.py`, `core/ytmovie.sh`) l'utilisent donc avec les mêmes dépendances exactement
(`requirements.txt`), sans second environnement ni installation en double.

Ce module n'importe ni Django ni yt-dlp au chargement : il doit pouvoir tourner avant leur
installation. Toutes ses erreurs sont des `YTMovieError`, affichées telles quelles par les lanceurs.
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

MIN_PYTHON = (3, 12)  # Django 6.1, comme l'application web
# Racine du projet : le dossier qui contient `manage.py` et `core/`, quel que soit le dossier
# courant ou le lien symbolique par lequel le lanceur a été appelé (`__file__` est résolu).
PROJECT_ROOT = Path(__file__).resolve().parent.parent
VENV_DIR = PROJECT_ROOT / ".venv"
REQUIREMENTS = PROJECT_ROOT / "requirements.txt"  # les mêmes dépendances que l'application web
FALLBACK_REQUIREMENTS = ("yt-dlp[default]", "curl_cffi")  # si requirements.txt manquait
UPDATE_REQUIREMENTS = ("yt-dlp[default]", "curl_cffi")  # ce que --update met à jour
# Exécuté par l'interpréteur à vérifier : affiche, un par ligne, les paquets absents. Une seule
# implémentation pour l'interpréteur courant comme pour celui de .venv.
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
    """Noms des paquets de requirements.txt (sans version, extras ni commentaires)."""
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
    """Paquets de requirements.txt absents de l'interpréteur `py` (par défaut : le courant)."""
    names = required_packages()
    result = subprocess.run(
        [str(py or sys.executable), "-c", _MISSING_CODE, *names], capture_output=True, text=True
    )
    if result.returncode:  # interpréteur inutilisable : on considère tout comme absent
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
    """Interpréteur de .venv, après l'avoir créé s'il n'existe pas encore."""
    py = venv_python()
    if py.exists():
        return py
    if VENV_DIR.exists() and any(VENV_DIR.iterdir()):
        # Jamais effacé : il peut venir d'un autre système (Windows ↔ WSL) ou d'un autre outil.
        if (VENV_DIR / "pyvenv.cfg").is_file():  # un vrai venv, mais d'un autre système ou cassé : --reset le supprime
            advice = "Il a été créé sous un autre système ou il est cassé : supprimez-le (python3 core/ytmovie.py --reset) puis relancez."
        else:  # --reset refuserait d'y toucher : ce n'est pas un venv
            advice = "Ce n'est pas un environnement virtuel : déplacez ou supprimez ce dossier vous-même, puis relancez."
        raise YTMovieError(f"{VENV_DIR} existe mais ne contient pas d'interpréteur utilisable ici ({py}).\n{advice}")
    if importlib.util.find_spec("ensurepip") is None:
        raise YTMovieError(f"Le module venv (ensurepip) est absent.\n{VENV_HINT}")
    print(f"Création de l'environnement du projet : {VENV_DIR}")
    created_here = not VENV_DIR.exists()
    try:
        venv.EnvBuilder(with_pip=True).create(VENV_DIR)
    except Exception as exc:  # ensurepip/venv incomplet, droits d'écriture, etc.
        if created_here:
            shutil.rmtree(VENV_DIR, ignore_errors=True)  # pas de .venv à moitié créé
        raise YTMovieError(f"Création de .venv impossible : {exc}\n{VENV_HINT}") from exc
    return py


def _install_missing(py: Path) -> None:
    missing = missing_dependencies(py)
    if missing:
        print(f"Installation des dépendances du projet dans .venv ({', '.join(missing)})…")
        pip_install(py)


def environment_ready() -> bool:
    """L'environnement qui serait utilisé a-t-il toutes les dépendances ? Ne modifie rien."""
    if in_project_venv():
        return not missing_dependencies()
    py = venv_python()
    return not missing_dependencies(py if py.exists() else None)


def ensure_environment(entry_script: Path) -> None:
    """Garantit que le programme tourne avec toutes les dépendances du projet.

    - dans `.venv` : on y installe ce qui manque et on continue ;
    - `.venv` existe, mais on n'est pas dedans : on y installe ce qui manque et on y relance
      `entry_script` (c'est l'environnement de `manage.py`, pas l'interpréteur système) ;
    - pas de `.venv` mais l'interpréteur courant a déjà tout (autre environnement activé,
      conteneur, installation globale) : on l'utilise tel quel, sans rien créer ;
    - sinon : création de `.venv`, installation, relance."""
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
    if os.name == "nt":  # os.execv se comporte mal sous Windows
        raise SystemExit(subprocess.call(argv))
    os.execv(str(py), argv)


def update_dependencies() -> None:
    """`--update` : crée .venv au besoin puis met à jour yt-dlp (YouTube change souvent)."""
    py = create_environment()
    subprocess.run([str(py), "-m", "pip", "install", "--upgrade", "pip"], check=False)
    if subprocess.run([str(py), "-m", "pip", "install", "--upgrade", *UPDATE_REQUIREMENTS]).returncode:
        raise YTMovieError("Mise à jour impossible. Vérifiez votre connexion puis réessayez.")
    version = subprocess.run(
        [str(py), "-c", "import yt_dlp.version as v; print(v.__version__)"], capture_output=True, text=True
    ).stdout.strip()
    print(f"yt-dlp est à jour{f' ({version})' if version else ''}. Redémarrez le serveur web s'il tourne.")


def reset_environment() -> None:
    """`--reset` : supprime .venv (recréé au prochain lancement)."""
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
    """Charge l'application Django du projet (réglages, .env) pour la CLI.

    La CLI n'a pas de logique propre : elle utilise les services de l'interface web (`downloader/`),
    donc la même configuration (.env), les mêmes cookies et les mêmes messages d'erreur. La base de
    données et la validation de la configuration sont gérées par `downloader.cli`, pour que
    `python manage.py ytmovie` se comporte exactement comme le lanceur."""
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    os.environ.setdefault("YTMOVIE_CLI", "1")  # pas de serveur web : la clé secrète n'est pas exigée
    import django
    from django.core.exceptions import ImproperlyConfigured

    try:
        django.setup()
    except ImproperlyConfigured as exc:  # .env ou variable d'environnement invalide
        raise YTMovieError(f"Configuration invalide : {exc}") from None
