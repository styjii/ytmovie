"""Vérifications système affichées par `manage.py check` et au lancement du serveur."""

from __future__ import annotations

import os
from pathlib import Path

from django.conf import settings
from django.core.checks import Error, Warning, register

from core.tools import ffmpeg_available, find_js_runtime


@register()
def check_ytmovie(app_configs, **kwargs):
    problems = []

    if not ffmpeg_available():
        problems.append(
            Warning(
                "FFmpeg est introuvable : les téléchargements seront refusés.",
                hint="Linux : sudo apt install ffmpeg. Windows : winget install Gyan.FFmpeg, "
                "puis rouvrir le terminal.",
                id="downloader.W001",
            )
        )
    if not find_js_runtime():
        problems.append(
            Warning(
                "Aucun moteur JavaScript (deno, node, bun, quickjs) trouvé : YouTube peut "
                "n'exposer que des formats de qualité réduite.",
                hint="Installez Node.js ou Deno et vérifiez qu'il est dans le PATH.",
                id="downloader.W002",
            )
        )

    target = Path(settings.YTMOVIE_DIR)
    existing = next((p for p in (target, *target.parents) if p.exists()), target)
    if not (existing.is_dir() and os.access(existing, os.W_OK | os.X_OK)):
        problems.append(
            Warning(
                f"Le dossier de téléchargement n'est pas accessible en écriture : {target}",
                hint="Définissez YTMOVIE_DIR dans .env vers un dossier accessible.",
                id="downloader.W003",
            )
        )

    cookies_file = settings.YTMOVIE_COOKIES_FILE
    if cookies_file and settings.YTMOVIE_COOKIES_FROM_BROWSER:
        problems.append(
            Error(
                "YTMOVIE_COOKIES_FILE et YTMOVIE_COOKIES_FROM_BROWSER sont tous deux définis.",
                hint="Gardez-en un seul dans .env.",
                id="downloader.E001",
            )
        )
    elif cookies_file and not Path(cookies_file).is_file():
        problems.append(
            Warning(
                "YTMOVIE_COOKIES_FILE désigne un fichier introuvable.",
                hint="Corrigez le chemin dans .env ou supprimez la variable.",
                id="downloader.W004",
            )
        )
    if settings.YTMOVIE_MODE not in ("auto", "local", "remote"):
        problems.append(
            Error(
                f"YTMOVIE_MODE={settings.YTMOVIE_MODE!r} est invalide.",
                hint="Valeurs possibles : auto, local, remote.",
                id="downloader.E002",
            )
        )

    # Les cookies importés sont chiffrés dans YTMOVIE_DATA_DIR : le dossier doit être privé et hors de Git.
    data_dir = Path(settings.YTMOVIE_DATA_DIR)
    if data_dir.exists() and not os.access(data_dir, os.W_OK):
        problems.append(
            Warning(
                "Le dossier de données (YTMOVIE_DATA_DIR) n'est pas accessible en écriture : "
                "l'import de cookies sera impossible.",
                id="downloader.W005",
            )
        )
    if settings.YTMOVIE_ALLOW_INSECURE_COOKIES:
        problems.append(
            Warning(
                "YTMOVIE_ALLOW_INSECURE_COOKIES=True : des cookies de session peuvent transiter en clair.",
                hint="À réserver à un réseau de confiance ; préférez HTTPS ou un tunnel SSH.",
                id="downloader.W006",
            )
        )
    return problems