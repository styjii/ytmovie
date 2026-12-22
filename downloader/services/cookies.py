"""Gestion des cookies (YouTube et Facebook) : choix automatique de la source, utilisation par
yt-dlp, import, vérification et jetons d'import.

Ordre de sélection en mode « automatique » (un choix explicite dans l'interface prime) :
  1. fichier indiqué par YTMOVIE_COOKIES_FILE ;
  2. navigateur indiqué par YTMOVIE_COOKIES_FROM_BROWSER ;
  3. navigateur détecté (exécution locale seulement) ;
  4. fichier cookies.txt importé ;
  5. aucun cookie.
Seules les sources détectées automatiquement peuvent être abandonnées en cas d'échec de lecture
(au plus 2 essais, jamais de boucle) ; une source configurée par l'utilisateur qui échoue est une
erreur affichée, jamais contournée en silence. Aucune valeur de cookie ne sort de ce module.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import re
import secrets
from dataclasses import dataclass, replace
from datetime import timedelta
from pathlib import Path
from typing import Any, Callable, Iterator, TypeVar, cast

from django.conf import settings
from django.core.cache import cache
from django.db import DatabaseError
from django.utils import timezone

from core import platforms

from ..errors import AppError, classify_exception
from ..models import CookieAgentToken, CookieSettings
from . import browsers, cookie_file, cookie_store

log = logging.getLogger("ytmovie")
T = TypeVar("T")

MAX_AUTO_BROWSERS = 2
COOKIE_LOAD_CODES = frozenset(
    {"cookies_browser_not_found", "cookies_browser_locked", "cookies_decrypt",
     "cookies_browser_unsupported", "cookies_file_invalid", "cookies_unreadable"}
)
AUTH_CODES = COOKIE_LOAD_CODES | {"bot_check", "age_restricted", "login_required"}
PROFILE_NAME_RE = re.compile(r"^[\w .@()+-]{1,120}$")
LABEL_RE = re.compile(r"^[\w .@()+'-]{1,60}$")
AGENT_FAIL_LIMIT, AGENT_FAIL_WINDOW = 10, 600


@dataclass(frozen=True)
class CookieSource:
    kind: str  # none | env_file | env_browser | cli_file | cli_browser | browser | auto_browser | imported
    label: str
    browser_spec: str | None = None
    file_path: Path | None = None

    @property
    def skippable(self) -> bool:
        return self.kind == "auto_browser"

    def public(self) -> dict:
        return {"kind": self.kind, "label": self.label}


NONE = CookieSource("none", "Aucun cookie")

# Source imposée par l'appelant (options --cookies / --cookies-from-browser de la CLI) : elle remplace
# la sélection habituelle le temps d'une commande. Jamais mémorisée : la configuration web n'est pas modifiée.
_override: list[CookieSource] | None = None


@contextlib.contextmanager
def override_sources(candidates: list[CookieSource]) -> Iterator[None]:
    global _override
    previous, _override = _override, candidates
    try:
        yield
    finally:
        _override = previous


def explicit_sources(file: Path | str | None = None, browser: str | None = None) -> list[CookieSource]:
    """Sources demandées en ligne de commande (le navigateur prime, comme dans `common_args`)."""
    if browser:
        return [CookieSource("cli_browser", f"Navigateur indiqué en ligne de commande ({_browser_name(browser)})",
                             browser_spec=browser), NONE]
    if file:
        path = Path(file).expanduser()
        if not path.is_file():
            raise AppError("config_error", f"Fichier de cookies introuvable : {path}", 500)
        return [CookieSource("cli_file", "Fichier indiqué en ligne de commande (--cookies)", file_path=path), NONE]
    return []


# ----------------------------------------------------------------------------- sélection
def _browser_name(spec: str) -> str:
    return re.split(r"[+:]", spec, maxsplit=1)[0].strip().lower()


def _label(key: str, profile: browsers.Profile | None, name: str = "") -> str:
    base = browsers.LABELS.get(key, key.title())
    shown = profile.name if profile else name
    return f"{base} (profil « {shown} »)" if shown else base


def _imported_source(config: CookieSettings) -> CookieSource:
    when = f" du {timezone.localtime(config.imported_at):%d/%m/%Y %H:%M}" if config.imported_at else ""
    return CookieSource("imported", f"Fichier cookies.txt importé{when}")


def _saved_browser(config: CookieSettings) -> CookieSource:
    if config.browser not in browsers.supported_browsers():
        raise AppError(
            "cookies_not_configured",
            "Aucun navigateur n'est choisi pour les cookies. Choisissez-en un dans Paramètres > Cookies.",
            409,
        )
    _, profile = browsers.find(config.browser, config.profile or None)
    return CookieSource(
        "browser", _label(config.browser, profile, config.profile),
        browser_spec=browsers.spec(config.browser, profile, config.profile),
    )


def resolve_candidates(config: CookieSettings | None = None) -> list[CookieSource]:
    """Sources à essayer, dans l'ordre. Lève AppError si la configuration choisie est inutilisable."""
    if _override is not None:
        return list(_override)
    config = config or CookieSettings.load()
    if config.mode == CookieSettings.Mode.NONE:
        return [NONE]
    if config.mode == CookieSettings.Mode.FILE:
        if not cookie_store.exists():
            raise AppError(
                "cookies_missing",
                "Le fichier de cookies importé est introuvable sur le serveur. Importez-le de nouveau "
                "dans Paramètres > Cookies.",
                409,
            )
        return [_imported_source(config)]
    if config.mode == CookieSettings.Mode.BROWSER:
        return [_saved_browser(config)]
    out: list[CookieSource] = []
    if settings.YTMOVIE_COOKIES_FILE:
        out.append(CookieSource("env_file", "Fichier indiqué dans .env (YTMOVIE_COOKIES_FILE)",
                                file_path=Path(settings.YTMOVIE_COOKIES_FILE)))
    elif settings.YTMOVIE_COOKIES_FROM_BROWSER:
        spec = settings.YTMOVIE_COOKIES_FROM_BROWSER
        out.append(CookieSource("env_browser", f"Navigateur indiqué dans .env ({_browser_name(spec)})", browser_spec=spec))
    else:
        if browsers.is_local():
            for key, profile in browsers.auto_candidates(MAX_AUTO_BROWSERS):
                out.append(CookieSource("auto_browser", f"{_label(key, profile)}, détecté automatiquement",
                                        browser_spec=browsers.spec(key, profile)))
        if cookie_store.exists():
            out.append(_imported_source(config))
    out.append(NONE)
    return out


def primary_source() -> CookieSource:
    """Source qui sera essayée en premier (pour l'affichage et les messages d'erreur)."""
    try:
        return next((c for c in resolve_candidates() if c.kind != "none"), NONE)
    except (AppError, DatabaseError):
        return NONE


@contextlib.contextmanager
def _prepared(source: CookieSource) -> Iterator[CookieSource]:
    """Prépare la source pour yt-dlp ; pour le fichier importé : copie déchiffrée temporaire."""
    if source.kind in ("env_file", "cli_file"):
        if not source.file_path or not source.file_path.is_file():
            where = ".env" if source.kind == "env_file" else "la ligne de commande"
            raise AppError("config_error", f"Le fichier de cookies indiqué dans {where} est introuvable.", 500)
        yield source
    elif source.kind == "imported":
        try:
            with cookie_store.plaintext_copy() as (path, original):
                try:
                    yield replace(source, file_path=path)
                finally:
                    _write_back(path, original)
        except cookie_store.CookieStoreError as exc:
            raise AppError("cookies_store_error", exc.message, 500) from None
    else:
        yield source


def _write_back(path: Path, original: str) -> None:
    """yt-dlp renouvelle les cookies (YouTube les fait tourner) : on garde la version à jour,
    à condition qu'elle reste valide."""
    try:
        text = path.read_text(encoding="utf-8")
        if text == original:
            return
        validated = cookie_file.validate(text)
        cookie_store.save(validated.text)
        config = CookieSettings.load()
        config.imported_summary = validated.analysis.public()
        config.save(update_fields=["imported_summary", "updated_at"])
    except (OSError, cookie_file.CookieFileError, cookie_store.CookieStoreError, DatabaseError) as exc:
        log.warning("Cookies renouvelés non enregistrés (%s) ; la version importée est conservée.", type(exc).__name__)


def run_with_cookies(
    action: Callable[[CookieSource], T], notes: list[str] | None = None, platform: str | None = None
) -> T:
    """Exécute `action(source)` avec la meilleure source disponible.

    Seule une source détectée automatiquement dont la LECTURE échoue est abandonnée au profit de
    la suivante. Les autres erreurs (réseau, vidéo, connexion exigée) remontent telles quelles.
    `platform` : plateforme de la vidéo, pour adapter les messages d'erreur."""
    candidates = resolve_candidates()
    skipped: list[str] = []
    for index, source in enumerate(candidates):
        try:
            with _prepared(source) as prepared:
                result = action(prepared)
        except Exception as exc:
            error = exc if isinstance(exc, AppError) else classify_exception(exc, platform)
            if source.skippable and error.code in COOKIE_LOAD_CODES and index < len(candidates) - 1:
                skipped.append(f"{source.label} : {error.message}")
                continue
            _record_failure(source, error)
            if notes is not None:
                notes.extend(f"Cookies ignorés : {s}" for s in skipped)
            raise
        if notes is not None:
            notes.extend(f"Cookies non utilisés, source illisible — {s}" for s in skipped)
        return result
    raise AssertionError("la liste de sources se termine toujours par « aucun cookie »")


def _record_failure(source: CookieSource, error: AppError) -> None:
    if source.kind == "none" or source.kind.startswith("cli_") or error.code not in AUTH_CODES:
        return  # une source passée en ligne de commande n'est pas la configuration de l'interface web
    try:
        config = CookieSettings.load()
        config.last_error = {"code": error.code, "message": error.message, "source": source.label,
                             "at": timezone.now().isoformat()}
        config.save(update_fields=["last_error", "updated_at"])
    except DatabaseError:
        log.warning("Impossible d'enregistrer l'échec d'authentification.")


def _imported_covers(platform: platforms.Platform) -> bool:
    """Le fichier importé contient-il des cookies de cette plateforme ? (d'après sa description)"""
    domains = CookieSettings.load().imported_summary.get("domains") or []
    return platforms.covers_domains(platform, domains)


def auth_failure_hint(platform: str | None = None) -> str:
    """Conseil adapté à la source utilisée quand la plateforme exige une connexion."""
    site = platforms.get(platform)
    source = primary_source()
    if source.kind == "none":
        return (f"Configurez des cookies {site.label} : Paramètres > Cookies (importer un cookies.txt exporté sur "
                f"{site.site}, choisir un navigateur, extension) ou YTMOVIE_COOKIES_FILE / "
                "YTMOVIE_COOKIES_FROM_BROWSER dans .env, puis réessayez.")
    if source.kind == "imported" and not _imported_covers(site):
        return (f"Le fichier de cookies importé ne contient aucun cookie {site.label} : exportez-les pendant que "
                f"vous êtes connecté à {site.site}, puis réimportez-les dans Paramètres > Cookies.")
    return (f"Les cookies utilisés ({source.label}) sont peut-être expirés ou déconnectés de {site.label} : "
            f"reconnectez-vous à {site.label} dans le navigateur puis réimportez-les, ou choisissez une autre "
            "source dans Paramètres > Cookies.")


# ----------------------------------------------------------------------------- import et réglages
def _store_error(exc: cookie_store.CookieStoreError) -> AppError:
    return AppError("cookies_store_error", exc.message, 500)


def import_cookies(raw: bytes, via: str) -> dict:
    """Valide, chiffre et enregistre un fichier cookies.txt ; devient la source active."""
    try:
        validated = cookie_file.validate_bytes(raw, settings.YTMOVIE_COOKIES_MAX_BYTES)
    except cookie_file.CookieFileError as exc:
        raise AppError(f"cookies_file_{exc.code}", exc.message, 400) from None
    try:
        cookie_store.save(validated.text)
    except cookie_store.CookieStoreError as exc:
        raise _store_error(exc) from None
    config = CookieSettings.load()
    config.mode = CookieSettings.Mode.FILE
    config.imported_at = timezone.now()
    config.imported_via = via[:80]
    config.imported_summary = validated.analysis.public()
    config.last_error, config.last_check = {}, {}
    config.save()
    log.info("Cookies importés (%s) : %d cookies.", via, validated.analysis.cookies)
    return validated.analysis.public()


def delete_imported() -> bool:
    try:
        existed = cookie_store.delete()
    except cookie_store.CookieStoreError as exc:
        raise _store_error(exc) from None
    config = CookieSettings.load()
    config.imported_at, config.imported_via, config.imported_summary = None, "", {}
    config.last_error, config.last_check = {}, {}
    if config.mode == CookieSettings.Mode.FILE:
        config.mode = CookieSettings.Mode.AUTO
    config.save()
    return existed


def configure(mode: object, browser: object = "", profile: object = "") -> CookieSettings:
    if mode not in CookieSettings.Mode.values:
        raise AppError("invalid_cookie_mode", "Mode de cookies inconnu.", 400)
    mode = CookieSettings.Mode(mode)  # valeur validée ci-dessus : le type précis, pour les modèles
    browser = browser if isinstance(browser, str) else ""
    profile = profile if isinstance(profile, str) else ""
    config = CookieSettings.load()
    if mode == CookieSettings.Mode.BROWSER:
        if browser not in browsers.supported_browsers():
            raise AppError("invalid_browser", "Navigateur non pris en charge par cette version de yt-dlp.", 400)
        detected, found = browsers.find(browser, profile or None)
        if profile and found is None and not PROFILE_NAME_RE.match(profile):
            raise AppError("invalid_profile", "Nom de profil invalide (un nom de dossier, sans chemin).", 400)
        if profile and found is None and detected is not None and detected.profiles:
            raise AppError("invalid_profile", "Ce profil n'existe pas pour ce navigateur : choisissez-en un dans la liste.", 400)
    if mode == CookieSettings.Mode.FILE and not cookie_store.exists():
        raise AppError("cookies_missing", "Aucun fichier de cookies n'est importé : importez-en un d'abord.", 409)
    config.mode = mode
    config.browser, config.profile = (browser, profile) if mode == CookieSettings.Mode.BROWSER else ("", "")
    config.last_error, config.last_check = {}, {}
    config.save()
    return config


# ----------------------------------------------------------------------------- vérification
def _inspect(source: CookieSource) -> dict:
    """Ce que la source contient réellement (sans jamais exposer une valeur)."""
    if source.file_path is not None:
        try:
            validated = cookie_file.validate(source.file_path.read_text(encoding="utf-8"))
        except OSError as exc:
            raise AppError("cookies_unreadable", f"Fichier de cookies illisible ({exc.strerror or exc}).", 500) from None
        except UnicodeDecodeError:
            raise AppError("cookies_file_invalid", "Le fichier de cookies n'est pas en UTF-8.", 400) from None
        except cookie_file.CookieFileError as exc:
            raise AppError(f"cookies_file_{exc.code}", exc.message, 400) from None
        return validated.analysis.public()
    import yt_dlp
    from yt_dlp.cookies import extract_cookies_from_browser

    try:
        parsed_opts = cast(
            "dict[str, Any]",
            yt_dlp.parse_options(["--ignore-config", "--cookies-from-browser", source.browser_spec or ""]).ydl_opts,
        )
        spec: tuple[Any, ...] = parsed_opts["cookiesfrombrowser"]
        # `cookiesfrombrowser` est le n-uplet (navigateur, profil, trousseau, conteneur), alors que la
        # fonction attend le journal en 3e position : trousseau et conteneur se passent par nom.
        browser, profile, keyring, container = (*spec, None, None, None)[:4]
        jar = extract_cookies_from_browser(browser or "", profile, keyring=keyring, container=container)
    except BaseException as exc:  # SystemExit de l'analyse des options comprise
        raise classify_exception(exc if isinstance(exc, Exception) else RuntimeError(str(exc))) from None
    kept = [c for c in jar if cookie_file.Cookie(c.domain.lstrip(".") or "x", False, "/", False, 0, "", "").is_kept()]
    logins = cookie_file.login_platforms((c.domain, c.name) for c in kept)
    return {"cookies": len(kept), "has_login": bool(logins), "logins": logins,
            "domains": sorted({c.domain.lstrip(".") for c in kept}),
            "warnings": [] if logins else [f"Aucun cookie de session ({platforms.names()}) : navigateur non connecté."]}


def _probe_login(source: CookieSource) -> bool | None:
    """Interroge YouTube avec ces cookies : True (connecté), False (anonyme) ou None (inconnu)."""
    import yt_dlp

    from .ytdlp import build_ydl_opts

    opts, _ = build_ydl_opts(["--skip-download"], source)
    with yt_dlp.YoutubeDL(opts) as ydl:
        html = ydl.urlopen("https://www.youtube.com/").read(3_000_000).decode("utf-8", "replace")
    found = re.search(r'"LOGGED_IN"\s*:\s*(true|false)', html)
    return None if not found else found.group(1) == "true"


def check(live: bool = False) -> dict:
    """Vérifie la source active. Sans `live`, on ne contrôle que la lecture et le contenu : cela ne prouve
    pas que YouTube accepte la session. Avec `live`, YouTube est interrogé (résultat non garanti)."""
    result: dict[str, Any] = {"at": timezone.now().isoformat(), "live": live}
    source = primary_source()
    result["source"] = source.public()
    if source.kind == "none":
        result.update(status="no_cookies", message="Aucun cookie n'est utilisé pour le moment.")
    else:
        try:
            with _prepared(source) as prepared:
                result["content"] = _inspect(prepared)
                if live:
                    result["logged_in"] = _probe_login(prepared)
        except Exception as exc:
            error = exc if isinstance(exc, AppError) else classify_exception(exc)
            result.update(status="error", code=error.code, message=error.message)
        else:
            content = result["content"]
            logged = result.get("logged_in")
            if logged is True:
                result.update(status="logged_in", message="YouTube reconnaît une session connectée avec ces cookies.")
            elif logged is False:
                result.update(status="anonymous", message="YouTube ne reconnaît pas de session connectée : cookies expirés ou refusés. Reconnectez-vous et réimportez-les.")
            elif content.get("has_login"):
                result.update(status="unverified", message="Les cookies sont lisibles et contiennent une session, mais leur acceptation par YouTube n'est pas vérifiée." + (" La vérification en ligne n'a pas été concluante." if live else ""))
            else:
                result.update(status="no_login", message="Les cookies sont lisibles mais ne contiennent aucune session connectée.")
    config = CookieSettings.load()
    config.last_check = result
    config.save(update_fields=["last_check", "updated_at"])
    return result


# ----------------------------------------------------------------------------- jetons d'import
def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_token(label: object) -> tuple[str, CookieAgentToken]:
    label = label.strip() if isinstance(label, str) else ""
    if not LABEL_RE.match(label):
        raise AppError("invalid_label", "Donnez un nom au jeton (60 caractères maximum, lettres, chiffres et espaces).", 400)
    token = "ytm_" + secrets.token_urlsafe(32)
    row = CookieAgentToken.objects.create(
        label=label, token_hash=_hash(token),
        expires_at=timezone.now() + timedelta(days=settings.YTMOVIE_AGENT_TOKEN_DAYS),
    )
    return token, row


def authenticate_token(raw: str, client: str) -> CookieAgentToken:
    key = "ytmovie-agent-fail-" + hashlib.sha256(client.encode()).hexdigest()[:16]
    if cache.get(key, 0) >= AGENT_FAIL_LIMIT:
        raise AppError("too_many_attempts", "Trop de tentatives avec un jeton invalide : réessayez dans quelques minutes.", 429)
    row = CookieAgentToken.objects.filter(token_hash=_hash(raw)).first() if raw else None
    if row is None or row.expires_at <= timezone.now():
        cache.add(key, 0, AGENT_FAIL_WINDOW)
        with contextlib.suppress(ValueError):
            cache.incr(key)
        raise AppError("invalid_token", "Jeton d'import invalide, expiré ou révoqué. Créez-en un nouveau dans Paramètres > Cookies.", 401)
    row.last_used_at = timezone.now()
    row.save(update_fields=["last_used_at"])
    return row


# ----------------------------------------------------------------------------- vue d'ensemble
def encryption_status() -> dict:
    try:
        cookie_store._aes()
        cookie_store._key()
    except cookie_store.CookieStoreError as exc:
        return {"ok": False, "message": exc.message}
    return {"ok": True, "key_source": "environnement (YTMOVIE_COOKIES_KEY)" if settings.YTMOVIE_COOKIES_KEY else "fichier cookies.key du serveur"}


def overview() -> dict:
    config = CookieSettings.load()
    try:
        candidates = resolve_candidates(config)
        active, problem = next((c for c in candidates if c.kind != "none"), NONE), None
    except AppError as exc:
        candidates, active, problem = [], NONE, exc.payload()["error"]
    now = timezone.now()
    return {
        "mode": config.mode,
        "browser": config.browser, "profile": config.profile,
        "environment": browsers.environment(),
        "active": active.public(), "problem": problem,
        "order": [c.public() for c in candidates],
        "env": {"file": bool(settings.YTMOVIE_COOKIES_FILE), "browser": bool(settings.YTMOVIE_COOKIES_FROM_BROWSER)},
        "imported": ({"at": config.imported_at.isoformat() if config.imported_at else None,
                      "via": config.imported_via, **config.imported_summary} if cookie_store.exists() else None),
        "last_check": config.last_check or None, "last_error": config.last_error or None,
        "encryption": encryption_status(),
        "tokens": [{"id": str(t.id), "label": t.label, "created_at": t.created_at.isoformat(),
                    "expires_at": t.expires_at.isoformat(), "last_used_at": t.last_used_at.isoformat() if t.last_used_at else None,
                    "expired": t.expires_at <= now} for t in CookieAgentToken.objects.all()],
        "limits": {"max_bytes": settings.YTMOVIE_COOKIES_MAX_BYTES, "token_days": settings.YTMOVIE_AGENT_TOKEN_DAYS},
    }
