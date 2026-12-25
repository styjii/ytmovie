"""Interface en ligne de commande de YTMovie : les mêmes services que l'interface web.

Ce module ne contient aucune logique de téléchargement. Il enchaîne, dans le terminal, ce que fait
la page web : valider l'URL (`validators`), analyser la vidéo (`services.analysis`), proposer les
options que l'analyse autorise (`services.options` valide le choix), choisir le nom du fichier
(`services.naming`), puis télécharger avec `services.runner.execute_download`, le traitement que
l'interface web utilise aussi. Cookies, plateformes, MP4 H.264 + AAC, noms de fichiers, messages
d'erreur : un seul code, donc un seul comportement.

Trois points d'entrée, un seul comportement : `./core/ytmovie.sh URL` et `python core/ytmovie.py URL`
(le lanceur prépare `.venv`, à la racine du projet) et `python manage.py ytmovie URL` appellent tous
`run()` ci-dessous. Arguments, validation de la configuration, création de la base, messages d'erreur
et codes de sortie y sont donc identiques.
"""

from __future__ import annotations

import argparse
import contextlib
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any

from django.conf import settings

from django.core import checks
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from core import console, platforms
from core.errors import YTMovieError
from core.formats import PROFILES
from core.tools import js_runtime_args, require_ffmpeg

from .checks import check_ytmovie
from .errors import AppError
from .services import analysis as analysis_service
from .services import cookies, naming
from .services.options import DownloadOptions, parse_download_request
from .services.runner import DownloadSpec, execute_download, failure_from
from .validators import parse_media_url

EXIT_OK, EXIT_ERROR, EXIT_USAGE, EXIT_INTERRUPTED = 0, 1, 2, 130
# Noms des arguments (dest) de la commande, pour `manage.py ytmovie` qui reçoit aussi les options de Django.
ARGUMENT_NAMES = (
    "url", "output", "name", "profile", "quality", "audio_lang", "subs", "auto_subs", "yes",
    "cookies_from_browser", "cookies",
)
# Même texte pour `ytmovie --help` et `manage.py ytmovie --help`.
DESCRIPTION = f"Télécharge une vidéo {platforms.names()} : mêmes options et mêmes cookies que l'interface web."
EPILOG = (
    "Codes de sortie : 0 réussi, 1 erreur, 2 adresse ou option invalide, "
    "130 interrompu (les fichiers partiels sont repris à la relance)."
)
PROFILE_KEYS = tuple(PROFILES)
PHASES = {
    "starting": "Démarrage",
    "video": "Vidéo",
    "audio": "Audio",
    "media": "Téléchargement",
    "subtitles": "Sous-titres",
    "processing": "Finalisation du fichier",
    "merging": "Fusion de la vidéo et de l'audio",
    "extracting_audio": "Extraction de l'audio",
    "recoding": "Conversion du format",
    "converting": "Conversion en MP4 (H.264 + AAC)",
}
AUTOMATIC = "Automatique"


# --------------------------------------------------------------------------
# Arguments
# --------------------------------------------------------------------------
def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("url", nargs="?", help=f"URL de la vidéo ({platforms.names()}) ; sinon demandée")
    parser.add_argument("-o", "--output", type=Path, help="dossier de destination (défaut : YTMOVIE_DIR, comme l'interface web)")
    parser.add_argument("-n", "--name", help="nom du fichier, sans extension (défaut : le titre original de la vidéo)")
    parser.add_argument("--profile", choices=PROFILE_KEYS, help="format : mp4 (H.264 + AAC), webm, mkv ou auto")
    parser.add_argument("-q", "--quality", metavar="HAUTEUR", help="résolution maximale, ex. 720 (ou « max »)")
    parser.add_argument("--audio-lang", metavar="CODE", help="langue de l'audio prioritaire, ex. fr-FR")
    parser.add_argument("--subs", metavar="CODES", help="sous-titres manuels à enregistrer, ex. fr,en (« none » : aucun)")
    parser.add_argument("--auto-subs", metavar="CODES", help="sous-titres automatiques à enregistrer, ex. fr")
    parser.add_argument("-y", "--yes", action="store_true", help="aucune question : valeurs par défaut pour tout ce qui n'est pas indiqué")
    auth = parser.add_mutually_exclusive_group()
    auth.add_argument(
        "--cookies-from-browser", metavar="NAVIGATEUR",
        help="cookies lus dans un navigateur (firefox, chrome, brave…), à la place de la configuration habituelle",
    )
    auth.add_argument(
        "--cookies", type=Path, metavar="FICHIER",
        help="fichier cookies.txt à la place de la configuration habituelle (par défaut : les mêmes cookies que l'interface web)",
    )


def build_parser(launcher_epilog: str = "") -> argparse.ArgumentParser:
    """Analyseur de la ligne de commande du lanceur ; `manage.py ytmovie` utilise `add_arguments` seul."""
    parser = argparse.ArgumentParser(
        prog="ytmovie",
        description=DESCRIPTION,
        epilog="\n\n".join(part for part in (launcher_epilog, EPILOG) if part),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    add_arguments(parser)
    return parser


# --------------------------------------------------------------------------
# Affichage
# --------------------------------------------------------------------------
def _human_bytes(value: float | None) -> str:
    if not value:
        return ""
    for unit in ("o", "Ko", "Mo", "Go"):
        if value < 1000 or unit == "Go":
            return (f"{value:.0f} {unit}" if unit == "o" else f"{value:.1f} {unit}".replace(".", ","))
        value /= 1000
    return ""


def _duration(seconds: int | None) -> str:
    if not seconds:
        return ""
    hours, rest = divmod(int(seconds), 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


class TerminalProgress:
    """Affiche la progression envoyée par l'exécuteur : une ligne qui se met à jour dans un terminal,
    une ligne tous les 10 % (et à chaque changement de phase) quand la sortie est redirigée."""

    def __init__(self, stream=None) -> None:
        self.stream = stream or sys.stdout
        self.tty = bool(getattr(self.stream, "isatty", lambda: False)())
        self.state: dict[str, Any] = {}
        self._phase = None
        self._step = -1
        self._width = 0

    def __call__(self, fields: dict[str, Any]) -> None:
        self.state.update(fields)
        phase = self.state.get("phase") or "media"
        progress = float(self.state.get("progress") or 0)
        measurable = phase in ("video", "audio", "media", "subtitles", "converting") or (
            phase == "merging" and progress < 100  # fusion : estimation d'après la taille écrite
        )
        label = PHASES.get(phase, "Téléchargement")
        approx = "~" if self.state.get("total_estimated") else ""
        # Post-traitement sans mesure (fusion, extraction audio…) : pas de pourcentage, il serait faux.
        parts = [f"{label} {approx}{progress:5.1f} %" if measurable and progress > 0 else label]
        done, total = self.state.get("downloaded_bytes"), self.state.get("total_bytes")
        downloading = phase in ("video", "audio", "media")
        if downloading and done:
            parts.append(f"{_human_bytes(done)} / {approx}{_human_bytes(total)}" if total else _human_bytes(done))
        if downloading and self.state.get("speed"):
            parts.append(f"{_human_bytes(self.state['speed'])}/s")
        if downloading and total and self.state.get("eta") is not None:
            parts.append(f"reste {approx}{_duration(self.state['eta']) or '0:00'}")
        line = "  ".join(parts)
        if self.tty:
            self._width = max(self._width, len(line))
            self.stream.write("\r" + line.ljust(self._width))
            self.stream.flush()
        else:
            step = int(progress // 10)
            if phase != self._phase or step != self._step:
                self.stream.write(line + "\n")
                self.stream.flush()
            self._step = step
        self._phase = phase

    def finish(self) -> None:
        if self.tty and self._width:
            self.stream.write("\n")
            self.stream.flush()


def report_error(error: AppError) -> None:
    """Même message et même détail technique que l'interface web."""
    print(f"\nErreur : {error.message}", file=sys.stderr)
    if error.detail:
        print("Détails techniques :", file=sys.stderr)
        for line in str(error.detail).splitlines():
            print(f"  {line}", file=sys.stderr)
    if error.retryable:
        print("Vous pouvez relancer la même commande pour réessayer (les fichiers partiels sont repris).", file=sys.stderr)


# --------------------------------------------------------------------------
# Questions (sauter ce qui est déjà indiqué en option, ou pris par défaut sans terminal)
# --------------------------------------------------------------------------
def _is_interactive(args: argparse.Namespace) -> bool:
    return not args.yes and sys.stdin.isatty()


def _invalid(message: str) -> AppError:
    return AppError("invalid_options", message, status=400)


def pick_profile(data: dict[str, Any], requested: str | None, interactive: bool) -> dict[str, Any]:
    profiles = {p["key"]: p for p in data["profiles"]}
    if requested:
        if requested not in profiles:
            raise _invalid(
                f"Le format « {requested} » n'est pas disponible pour cette vidéo "
                f"(disponibles : {', '.join(profiles)})."
            )
        return profiles[requested]
    default = profiles[data["default_profile"]]
    if not interactive or len(profiles) == 1:
        return default
    by_label = {p["label"]: p for p in profiles.values()}
    return by_label[console.choose("Format", list(by_label), default["label"])]


def _resolution_text(entry: dict[str, Any]) -> str:
    extra = [f"{entry['fps']} img/s"] if entry.get("fps") and entry["fps"] > 30 else []
    if entry.get("size"):
        extra.append(f"~{_human_bytes(entry['size'])}")
    return entry["label"] + (f" ({', '.join(extra)})" if extra else "")


def pick_resolution(profile: dict[str, Any], requested: str | None, interactive: bool) -> str:
    entries = profile["resolutions"]
    by_value = {e["value"]: e for e in entries}
    if requested:
        if requested.lower() == "max":
            return entries[-1]["value"]
        if not requested.isdigit():
            raise _invalid("La résolution doit être un nombre (ex. 720) ou « max ».")
        below = [e for e in entries if int(e["value"]) <= int(requested)]
        chosen = below[-1] if below else entries[0]  # la plus haute sous le plafond, sinon la plus basse
        if chosen["value"] != requested:
            print(f"Résolution {requested} non disponible : {chosen['label']} sera utilisée.")
        return chosen["value"]
    default = profile["default_resolution"]
    if not interactive or len(entries) == 1:
        return default
    labels = {_resolution_text(e): e["value"] for e in entries}
    default_label = _resolution_text(by_value[default])
    return labels[console.choose("Résolution maximale", list(labels), default_label)]


def pick_audio(data: dict[str, Any], requested: str | None, interactive: bool) -> str | None:
    languages = data.get("audio_languages") or []
    if requested:
        match = next((code for code in languages if code.lower() == requested.lower()), None)
        if match is None:
            raise _invalid(
                f"La langue audio « {requested} » n'est pas disponible"
                + (f" (disponibles : {', '.join(languages)})." if languages else " : cette vidéo n'en indique aucune.")
            )
        return match
    if len(languages) <= 1:
        if not languages:
            print(f"Langue audio non indiquée par {data['platform']['label']} : meilleure piste automatique.")
        return None
    default = data.get("default_audio_language") or AUTOMATIC
    if not interactive:
        return data.get("default_audio_language")
    choice = console.choose("Langue audio", [AUTOMATIC, *languages], default)
    return None if choice == AUTOMATIC else choice


def _codes(raw: str | None) -> list[str]:
    return [] if not raw or raw.strip().lower() == "none" else [c.strip() for c in raw.split(",") if c.strip()]


def _language_labels(entries: list[dict[str, Any]]) -> dict[str, str]:
    return {e["code"]: f"{e['code']} - {e['name']}" if e.get("name") else e["code"] for e in entries}


def pick_subtitles(data: dict[str, Any], args: argparse.Namespace, interactive: bool) -> dict[str, list[str]]:
    subtitles = data["subtitles"]
    if args.subs is not None or args.auto_subs is not None:  # choix explicite : seul ce qui est demandé
        return {"manual": _codes(args.subs), "automatic": _codes(args.auto_subs)}
    if not interactive:
        return {"manual": list(subtitles["default_manual"]), "automatic": []}
    manual, auto = subtitles["manual"], subtitles["automatic"]
    if not manual and not auto:
        print("Aucun sous-titre disponible.")
        return {"manual": [], "automatic": []}
    kinds = ["Aucun", "Manuels", "Automatiques", "Manuels et automatiques"]
    mode = console.choose("Type de sous-titres", kinds, "Manuels" if manual else "Aucun")
    chosen: dict[str, list[str]] = {"manual": [], "automatic": []}
    for key, title, entries, wanted in (
        ("manual", "Sous-titres manuels", manual, mode in ("Manuels", "Manuels et automatiques")),
        ("automatic", "Sous-titres automatiques", auto, mode in ("Automatiques", "Manuels et automatiques")),
    ):
        if wanted:
            labels = _language_labels(entries)
            defaults = [labels[c] for c in subtitles["default_manual"] if c in labels] if key == "manual" else []
            picked = console.languages(title, list(labels.values()), defaults)
            by_label = {label: code for code, label in labels.items()}
            chosen[key] = [by_label[label] for label in picked]
    return chosen


def pick_filename(data: dict[str, Any], requested: str | None, interactive: bool) -> tuple[str, list[dict[str, str]]]:
    """Nom du fichier : le titre original, modifiable ; mêmes règles et mêmes refus que le web."""
    video = data["video"]
    suggested = naming.name_info(video)["suggested"]
    raw = requested
    while True:
        if raw is None:
            raw = console.ask(f"\nNom du fichier (Entrée = « {suggested} ») : ") if interactive else ""
        try:
            stem, notes = naming.normalize(raw or suggested)
            naming.ensure_free(stem, video["id"])
            return stem, notes
        except AppError as error:
            if not interactive or requested is not None:  # nom imposé en option ou pas de terminal : refus net
                raise
            print(error.message)  # nom saisi refusé (déjà pris, vide…) : on redemande
            raw = None


def choose_options(data: dict[str, Any], args: argparse.Namespace, interactive: bool) -> DownloadOptions:
    profile = pick_profile(data, args.profile, interactive)
    resolution = pick_resolution(profile, args.quality, interactive)
    audio = pick_audio(data, args.audio_lang, interactive)
    subtitles = pick_subtitles(data, args, interactive)
    filename, notes = pick_filename(data, args.name, interactive)  # en dernier, comme sur la page web
    for note in notes:
        print(note["message"])
    payload = {
        "profile": profile["key"],
        "resolution": resolution,
        "audio_language": audio,
        "subtitles": subtitles,
        "filename": filename,
    }
    return parse_download_request(data, payload)  # même validation que l'interface web


# --------------------------------------------------------------------------
# Programme
# --------------------------------------------------------------------------
def describe(data: dict[str, Any], options: DownloadOptions) -> None:
    video = data["video"]
    profile = next(p for p in data["profiles"] if p["key"] == options.profile)
    print(f"\n{data['platform']['label']} : {video['title']}")
    meta = [video["channel"], _duration(video["duration"]), video["upload_date"]]
    print("  " + " - ".join(m for m in meta if m))
    for note in data["notes"]:
        print(f"  Note : {note}")
    subs = [*options.manual_subtitles, *(f"{c} (auto)" for c in options.auto_subtitles)]
    print(
        f"\nFormat : {profile['label']}, jusqu'à {options.resolution}p\n"
        f"Audio : {options.audio_language or 'automatique'}\n"
        f"Sous-titres : {', '.join(subs) or 'aucun'}\n"
        f"Fichier : {options.filename}\n"
        f"Destination : {settings.YTMOVIE_DIR}\n"
        f"Cookies : {cookies.primary_source().label}"
    )


def ensure_database() -> None:
    """Crée ou met à jour la base si besoin (`migrate`), comme au premier lancement du serveur."""
    executor = MigrationExecutor(connection)
    if executor.migration_plan(executor.loader.graph.leaf_nodes()):
        print("Initialisation de la base de données (migrate)…")
        call_command("migrate", interactive=False, verbosity=0)


def prepare_application() -> None:
    """Prérequis communs à tous les points d'entrée : FFmpeg, configuration valide, base prête.

    Seules les erreurs de configuration bloquent (comme `manage.py check`) ; les avertissements
    (moteur JavaScript, dossier) sont signalés plus loin par la CLI, au moment où ils comptent."""
    require_ffmpeg()
    errors = [message for message in check_ytmovie(None) if message.level >= checks.ERROR]
    if errors:
        details = "\n".join(f"  - {m.msg}" + (f" ({m.hint})" if m.hint else "") for m in errors)
        raise YTMovieError(f"Configuration invalide (.env) :\n{details}")
    ensure_database()


def run(args: argparse.Namespace) -> int:
    """Exécute une commande. Renvoie le code de sortie (0 : réussite).

    Point d'entrée UNIQUE du lanceur et de `manage.py ytmovie` : toutes les erreurs sont présentées
    ici, de la même façon, sur la sortie d'erreur (jamais une trace d'appels, sauf YTMOVIE_DEBUG)."""
    # Les erreurs inattendues sont journalisées pour le serveur web ; dans le terminal on n'affiche
    # que le message présentable, sauf si YTMOVIE_DEBUG est défini.
    debug = bool(os.environ.get("YTMOVIE_DEBUG"))
    if not debug:
        quiet = logging.getLogger("ytmovie")
        quiet.propagate = False
        if not quiet.handlers:
            quiet.addHandler(logging.NullHandler())
    try:
        prepare_application()
        if args.output:
            settings.YTMOVIE_DIR = args.output.expanduser().resolve()
        interactive = _is_interactive(args)
        override = cookies.explicit_sources(args.cookies, args.cookies_from_browser)
        scope = cookies.override_sources(override) if override else contextlib.nullcontext()
        with scope:
            return _run(args, interactive)
    except AppError as error:
        report_error(error)
        return EXIT_USAGE if error.status == 400 else EXIT_ERROR  # 400 : adresse ou option invalide
    except YTMovieError as error:  # prérequis, configuration, destination…
        print(f"\nErreur : {error}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print(
            "\nInterrompu. Les fichiers partiels sont conservés : relancez la même commande pour reprendre.",
            file=sys.stderr,
        )
        return EXIT_INTERRUPTED
    except Exception as error:
        if debug:
            raise
        print(f"\nErreur inattendue : {type(error).__name__} : {error}", file=sys.stderr)
        print("Relancez avec YTMOVIE_DEBUG=1 pour obtenir la trace complète.", file=sys.stderr)
        return EXIT_ERROR


def _run(args: argparse.Namespace, interactive: bool) -> int:
    raw_url = args.url or console.ask(f"\nURL de la vidéo ({platforms.names()}) : ")
    parsed = parse_media_url(raw_url)
    site = platforms.get(parsed.platform)
    print(f"\nPlateforme détectée : {site.label}")
    if site.key == "youtube":
        js_runtime_args(warn=True)  # même avertissement qu'avant : sans moteur JS, qualité réduite
    print("Analyse de la vidéo…")
    data = analysis_service.build_analysis(analysis_service.extract_video_info(parsed.canonical_url), parsed)
    video = data["video"]

    options = choose_options(data, args, interactive)
    describe(data, options)
    if interactive and console.ask("\nLancer le téléchargement ? [O/n] : ").lower() not in ("", "o", "oui", "y", "yes"):
        print("Annulé.")
        return EXIT_OK

    spec = DownloadSpec(video["url"], parsed.platform, video["id"], video["title"], options)
    progress, notes = TerminalProgress(), []
    print("\nTéléchargement en cours…\n")
    started = time.monotonic()
    try:
        result = execute_download(spec, progress, None, notes)
    except KeyboardInterrupt:
        progress.finish()
        raise
    except (Exception, SystemExit) as exc:
        progress.finish()
        raise failure_from(exc, parsed.platform, notes) from None
    progress.finish()
    print(f"\nTerminé en {_duration(int(time.monotonic() - started)) or '0:00'}. Fichiers enregistrés dans : {settings.YTMOVIE_DIR}")
    for entry in result.files:
        print(f"  {entry['name']}  ({_human_bytes(entry['size'])})")
    for warning in result.warnings:
        print(f"Avertissement : {warning}", file=sys.stderr)
    return EXIT_OK


def main(argv: list[str] | None = None, *, launcher_epilog: str = "") -> int:
    return run(build_parser(launcher_epilog).parse_args(argv))
