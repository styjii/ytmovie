"""Environnement d'exécution (local ou distant) et détection des navigateurs et profils.

Les dossiers de profils viennent de yt-dlp (`yt_dlp.cookies`), qui connaît déjà Windows, macOS,
Linux, Flatpak et Snap : aucun chemin n'est écrit en dur ici. On ne lit JAMAIS le contenu d'une
base de cookies pendant la détection : on vérifie seulement qu'elle existe et qu'elle est lisible.
"""

from __future__ import annotations

import configparser
import ipaddress
import json
import os
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from django.conf import settings

CACHE_SECONDS = 30
MAX_JSON_BYTES = 5 * 1024 * 1024
LABELS = {
    "firefox": "Firefox", "chrome": "Google Chrome", "chromium": "Chromium", "edge": "Microsoft Edge",
    "brave": "Brave", "vivaldi": "Vivaldi", "opera": "Opera", "whale": "Naver Whale", "safari": "Safari",
}
# Ordre d'essai en détection automatique : Firefox d'abord (pas de clé de chiffrement à
# récupérer), puis les navigateurs Chromium (clé du trousseau ou de Windows).
PREFERENCE = ("firefox", "chrome", "chromium", "edge", "brave", "vivaldi", "opera", "whale", "safari")
_cache: dict[str, Any] = {"at": 0.0, "value": None}
_lock = threading.Lock()


def supported_browsers() -> tuple[str, ...]:
    """Navigateurs pris en charge par la version de yt-dlp installée."""
    from yt_dlp.cookies import SUPPORTED_BROWSERS

    return tuple(b for b in PREFERENCE if b in SUPPORTED_BROWSERS) + tuple(
        sorted(set(SUPPORTED_BROWSERS) - set(PREFERENCE))
    )


# ----------------------------------------------------------------------------- environnement
def environment() -> dict[str, Any]:
    """Exécution locale (le serveur tourne sur la machine de l'utilisateur) ou distante."""
    platform = {"win32": "windows", "cygwin": "windows", "darwin": "macos"}.get(sys.platform, "linux")
    forced = getattr(settings, "YTMOVIE_MODE", "auto")
    if forced in ("local", "remote"):
        return {"mode": forced, "forced": True, "platform": platform,
                "reasons": [f"Imposé par YTMOVIE_MODE={forced}."]}
    reasons: list[str] = []
    if any(k in os.environ for k in ("SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY")):
        reasons.append("le serveur tourne dans une session SSH")
    if os.path.exists("/.dockerenv") or os.path.exists("/run/.containerenv") or "KUBERNETES_SERVICE_HOST" in os.environ:
        reasons.append("le serveur tourne dans un conteneur")
    if "com.termux" in os.environ.get("PREFIX", "") or "PROOT_TMP_DIR" in os.environ:
        reasons.append("le serveur tourne dans Termux/proot (pas de navigateur de bureau)")
    if platform == "linux" and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        reasons.append("aucune session graphique (serveur sans écran)")
    return {
        "mode": "remote" if reasons else "local", "forced": False, "platform": platform,
        "reasons": [r.capitalize() + "." for r in reasons]
        or ["Session graphique locale, sans SSH ni conteneur."],
    }


def is_local() -> bool:
    return environment()["mode"] == "local"


def request_is_local(request) -> bool:
    """La requête vient-elle de la machine du serveur ? (X-Forwarded-For est volontairement ignoré.)"""
    try:
        return ipaddress.ip_address(request.META.get("REMOTE_ADDR", "")).is_loopback
    except ValueError:
        return False


# ----------------------------------------------------------------------------- détection
@dataclass
class Profile:
    id: str  # nom du dossier du profil (stable, sans chemin)
    name: str  # nom affiché par le navigateur
    default: bool
    path: Path = field(repr=False)
    readable: bool
    notes: list[str] = field(default_factory=list)

    def public(self) -> dict:
        return {"id": self.id, "name": self.name, "default": self.default,
                "readable": self.readable, "notes": self.notes}


@dataclass
class Browser:
    key: str
    installed: bool = False
    profiles: list[Profile] = field(default_factory=list)
    error: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def usable(self) -> bool:
        return any(p.readable for p in self.profiles)

    def public(self) -> dict:
        return {"key": self.key, "label": LABELS.get(self.key, self.key.title()), "installed": self.installed,
                "usable": self.usable, "error": self.error, "notes": self.notes,
                "profiles": [p.public() for p in self.profiles]}


def _cookie_db(profile_dir: Path, firefox: bool) -> Path | None:
    names = ("cookies.sqlite",) if firefox else (os.path.join("Network", "Cookies"), "Cookies")
    return next((profile_dir / n for n in names if (profile_dir / n).is_file()), None)


def _read_json(path: Path) -> dict:
    try:
        if path.stat().st_size > MAX_JSON_BYTES:
            return {}
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _profile(path: Path, name: str, default: bool, firefox: bool) -> Profile:
    db = _cookie_db(path, firefox)
    notes: list[str] = []
    readable = bool(db) and os.access(db, os.R_OK)
    if db is None:
        notes.append("Aucune base de cookies dans ce profil (jamais utilisé ?).")
    elif not readable:
        notes.append("Base de cookies illisible : droits insuffisants.")
    if not firefox and (path.parent / "SingletonLock").exists():
        notes.append("Le navigateur semble ouvert ; fermez-le si la lecture échoue.")
    return Profile(path.name, name or path.name, default, path, readable, notes)


def _chromium(key: str) -> Browser:
    from yt_dlp.cookies import _get_chromium_based_browser_settings  # pyright: ignore[reportAttributeAccessIssue]  (aide interne de yt-dlp, absente des stubs)

    browser = Browser(key)
    base = Path(_get_chromium_based_browser_settings(key)["browser_dir"])
    if not base.is_dir():
        return browser
    browser.installed = True
    supports = _get_chromium_based_browser_settings(key)["supports_profiles"]
    try:
        if not supports:  # Opera : le dossier du navigateur est le profil
            browser.profiles = [_profile(base, LABELS[key], True, False)]
            return browser
        names = _read_json(base / "Local State").get("profile", {}).get("info_cache", {})
        last_used = _read_json(base / "Local State").get("profile", {}).get("last_used", "Default")
        for entry in sorted(base.iterdir(), key=lambda p: p.name):
            if entry.is_dir() and _cookie_db(entry, False):
                label = (names.get(entry.name) or {}).get("name", "")
                browser.profiles.append(_profile(entry, label, entry.name == last_used, False))
    except PermissionError:
        browser.error = "Dossier du navigateur inaccessible (permissions)."
    except OSError as exc:
        browser.error = f"Dossier du navigateur illisible : {exc.strerror or exc}."
    if sys.platform in ("win32", "cygwin") and key in ("chrome", "edge", "brave", "vivaldi", "whale"):
        browser.notes.append(
            "Windows : fermez le navigateur avant l'extraction. Chrome 127+ et Edge protègent leurs cookies "
            "par chiffrement lié à l'application : si la lecture échoue, utilisez Firefox, "
            "l'extension ou l'import d'un cookies.txt."
        )
    return browser


def _firefox_names(root: Path) -> dict[str, tuple[str, bool]]:
    """Noms et profil par défaut d'après profiles.ini (dans le dossier ou son parent)."""
    out: dict[str, tuple[str, bool]] = {}
    for ini in (root / "profiles.ini", root.parent / "profiles.ini"):
        if not ini.is_file():
            continue
        parser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read(ini, encoding="utf-8")
        except (configparser.Error, OSError, UnicodeDecodeError):
            continue
        install_defaults = {parser[s].get("Default", "") for s in parser.sections() if s.startswith("Install")}
        for section in parser.sections():
            if not section.startswith("Profile"):
                continue
            raw = parser[section].get("Path", "")
            if raw:
                folder = os.path.basename(raw.rstrip("/\\"))
                is_default = parser[section].get("Default") == "1" or raw in install_defaults
                out[folder] = (parser[section].get("Name", folder), is_default)
    return out


def _firefox() -> Browser:
    from yt_dlp.cookies import _firefox_browser_dirs  # pyright: ignore[reportAttributeAccessIssue]  (aide interne de yt-dlp, absente des stubs)

    browser = Browser("firefox")
    seen: set[str] = set()
    for root in map(Path, _firefox_browser_dirs()):
        if not root.is_dir() or os.path.realpath(root) in seen:
            continue
        seen.add(os.path.realpath(root))
        browser.installed = True
        names = _firefox_names(root)
        try:
            for entry in sorted(root.iterdir(), key=lambda p: p.name):
                if entry.is_dir() and _cookie_db(entry, True):
                    name, default = names.get(entry.name, (entry.name, False))
                    browser.profiles.append(_profile(entry, name, default, True))
        except PermissionError:
            browser.error = "Dossier du navigateur inaccessible (permissions)."
        except OSError as exc:
            browser.error = f"Dossier du navigateur illisible : {exc.strerror or exc}."
    return browser


def _safari() -> Browser:
    browser = Browser("safari")
    if sys.platform != "darwin":
        return browser
    home = Path.home()
    for rel in ("Library/Containers/com.apple.Safari/Data/Library/Cookies", "Library/Cookies"):
        db = home / rel / "Cookies.binarycookies"
        if db.is_file():
            browser.installed = True
            note = [] if os.access(db, os.R_OK) else ["Lecture refusée : autorisez l'accès complet au disque au terminal."]
            browser.profiles = [Profile("default", "Safari", True, db.parent, os.access(db, os.R_OK), note)]
            break
    return browser


def detect(refresh: bool = False) -> list[Browser]:
    """Navigateurs installés et profils (mis en cache 30 s). Ne lit aucun cookie."""
    with _lock:
        if not refresh and _cache["value"] is not None and time.monotonic() - _cache["at"] < CACHE_SECONDS:
            return _cache["value"]
    found: list[Browser] = []
    for key in supported_browsers():
        try:
            if key == "firefox":
                browser = _firefox()
            elif key == "safari":
                browser = _safari()
            else:
                browser = _chromium(key)
        except Exception as exc:  # API interne de yt-dlp modifiée, chemin exotique…
            browser = Browser(key, error=f"Détection impossible : {type(exc).__name__}.")
        found.append(browser)
    with _lock:
        _cache.update(at=time.monotonic(), value=found)
    return found


def find(key: str, profile_id: str | None) -> tuple[Browser | None, Profile | None]:
    browser = next((b for b in detect() if b.key == key), None)
    if browser is None:
        return None, None
    profile = next((p for p in browser.profiles if p.id == profile_id), None) if profile_id else None
    return browser, profile


def spec(key: str, profile: Profile | None, profile_name: str = "") -> str:
    """Argument `--cookies-from-browser` : le profil détecté est désigné par son chemin complet."""
    if profile is not None and key != "safari":
        return f"{key}:{profile.path}"
    return f"{key}:{profile_name}" if profile_name else key


def auto_candidates(limit: int = 2) -> list[tuple[str, Profile]]:
    """Meilleurs profils lisibles, dans l'ordre de préférence (profil par défaut en premier)."""
    out: list[tuple[str, Profile]] = []
    for key in PREFERENCE:
        browser = next((b for b in detect() if b.key == key), None)
        if browser and browser.usable:
            readable = sorted((p for p in browser.profiles if p.readable), key=lambda p: not p.default)
            out.append((key, readable[0]))
    return out[:limit]
