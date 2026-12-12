"""Erreurs applicatives : messages lisibles, codes stables, aucune fuite de secret."""

from __future__ import annotations

import re
from pathlib import Path

from django.conf import settings

from core import platforms

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
LEVEL_RE = re.compile(r"^(?:ERROR|WARNING):\s*", re.IGNORECASE)
MAX_MESSAGE_LENGTH = 500
MAX_DETAIL_LENGTH = 2000


class AppError(Exception):
    """Erreur destinée à l'utilisateur, avec un code stable et un statut HTTP.

    `message` est la phrase lisible ; `detail` garde le texte technique d'origine
    (yt-dlp, système de fichiers…), nettoyé des secrets, pour qu'aucune cause ne se perde.
    """

    def __init__(
        self,
        code: str,
        message: str,
        status: int = 400,
        retryable: bool = False,
        detail: str = "",
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.retryable = retryable
        self.detail = detail

    def payload(self) -> dict:
        error = {
            "code": self.code,
            "message": self.message,
            "retryable": self.retryable,
        }
        if self.detail:
            error["detail"] = self.detail
        return {"error": error}


def clean_message(text: object, limit: int = MAX_MESSAGE_LENGTH) -> str:
    """Nettoie un message venu de yt-dlp : sans codes ANSI, chemins ni secrets."""
    value = LEVEL_RE.sub("", ANSI_RE.sub("", str(text)).strip())
    secrets = [
        str(getattr(settings, "YTMOVIE_COOKIES_FILE", "") or ""),
        str(getattr(settings, "SECRET_KEY", "") or ""),
    ]
    for secret in secrets:
        if secret:
            value = value.replace(secret, "[masqué]")
    value = value.replace(str(Path.home()), "~")
    value = " ".join(value.split())
    if len(value) > limit:
        value = value[: limit - 1].rstrip() + "…"
    return value


def describe_exception(exc: BaseException) -> str:
    """« TypeDErreur: message » nettoyé : la cause technique complète, pour l'affichage détaillé."""
    text = clean_message(exc, MAX_DETAIL_LENGTH)
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__


def _auth_hint(platform: str | None = None) -> str:
    """Conseil sur les cookies, adapté à la source réellement utilisée (voir services.cookies)."""
    try:
        from .services import cookies

        return cookies.auth_failure_hint(platform)
    except Exception:  # base indisponible, import circulaire au démarrage…
        return "Configurez des cookies (Paramètres > Cookies), puis réessayez."


# « {platform} » est remplacé par le nom de la plateforme de la vidéo (YouTube, Facebook…).
_AUTH_MESSAGES = {
    "bot_check": "{platform} demande de confirmer que vous n'êtes pas un robot.",
    "age_restricted": "Cette vidéo est réservée aux adultes : une session {platform} connectée est nécessaire.",
    "login_required": "{platform} exige une connexion pour accéder à cette vidéo.",
}


# (motif, code, message, réessayable, statut HTTP quand l'erreur survient à l'analyse)
_RULES: list[tuple[re.Pattern[str], str, str, bool, int]] = [
    (
        re.compile(
            r"errno 36|file name too long|filename too long|name too long|enametoolong|"
            r"winerror 206|path too long",
            re.I,
        ),
        "filename_too_long",
        "Le nom du fichier est trop long pour le système de fichiers du serveur. "
        "Raccourcissez-le puis relancez le téléchargement.",
        True,
        422,
    ),
    (
        re.compile(
            r"\[errno (?:22|84)\]|illegal byte sequence|winerror 123",
            re.I,
        ),
        "filename_invalid",
        "Le système de fichiers du serveur refuse ce nom (caractères non pris en charge). "
        "Modifiez le nom du fichier puis relancez le téléchargement.",
        True,
        422,
    ),
    (
        re.compile(r"could not find .{0,40}cookies? database|unable to find .{0,40}profile|no .{0,30}cookies? database", re.I),
        "cookies_browser_not_found",
        "Les cookies du navigateur choisi sont introuvables (navigateur ou profil absent). Choisissez un autre "
        "profil dans Paramètres > Cookies, ou importez un fichier cookies.txt.",
        True,
        422,
    ),
    (
        re.compile(r"could not copy .{0,40}cookie|database is locked|unable to open database file|cookie database .{0,20}locked", re.I),
        "cookies_browser_locked",
        "La base de cookies du navigateur est verrouillée ou inaccessible. Fermez complètement le navigateur "
        "(sous Windows, Chrome et Edge verrouillent le fichier), vérifiez les droits d'accès, puis réessayez ; "
        "sinon utilisez Firefox, l'extension ou l'import d'un cookies.txt.",
        True,
        422,
    ),
    (
        re.compile(r"failed to decrypt|dpapi|secretstorage|keyring|app.bound|cannot decrypt|could not decrypt", re.I),
        "cookies_decrypt",
        "Les cookies du navigateur sont chiffrés et n'ont pas pu être déchiffrés (trousseau de clés verrouillé ou "
        "protection du navigateur). Déverrouillez le trousseau, essayez Firefox, ou importez un cookies.txt.",
        True,
        422,
    ),
    (
        re.compile(r"unsupported browser|invalid browser|unsupported .{0,20}for cookies", re.I),
        "cookies_browser_unsupported",
        "Ce navigateur n'est pas pris en charge pour l'extraction des cookies. Choisissez-en un autre dans Paramètres > Cookies.",
        False,
        422,
    ),
    (
        re.compile(r"does not look like a netscape|invalid cookies? file|cookiejar|loaderror|unable to load cookies|failed to load cookies", re.I),
        "cookies_file_invalid",
        "Le fichier de cookies est illisible ou n'est pas au format Netscape. Réexportez-le (format cookies.txt) "
        "et réimportez-le dans Paramètres > Cookies.",
        False,
        422,
    ),
    (
        re.compile(r"not a bot|confirm you.re not|captcha", re.I),
        "bot_check",
        "",  # message construit selon la présence de cookies (voir classify_error)
        True,
        403,
    ),
    (
        re.compile(r"age[- ]restrict|confirm your age|inappropriate for some users", re.I),
        "age_restricted",
        "",
        True,
        403,
    ),
    (
        re.compile(
            r"login required|requires? (?:a )?log ?in|sign in to (?:view|watch|continue)|"
            r"you must log ?in|only available for registered users|use --cookies",
            re.I,
        ),
        "login_required",
        "",
        True,
        403,
    ),
    (
        re.compile(r"private video|this video is private", re.I),
        "private",
        "Cette vidéo est privée.",
        False,
        403,
    ),
    (
        re.compile(r"members[- ]only|join this channel|available to this channel.s members", re.I),
        "members_only",
        "Cette vidéo est réservée aux membres de la chaîne.",
        False,
        403,
    ),
    (
        re.compile(r"not (?:made )?available in your country|geo[- ]?restrict|blocked it in your country", re.I),
        "geo_blocked",
        "Cette vidéo n'est pas disponible dans votre pays.",
        False,
        403,
    ),
    (
        re.compile(
            r"video unavailable|this video (?:is|has been) (?:not available|unavailable|removed)|"
            r"has been terminated|account associated with this video|copyright|"
            r"the video is not available|content isn.t available|this content is no longer available",
            re.I,
        ),
        "unavailable",
        "Cette vidéo est indisponible ou a été supprimée.",
        False,
        404,
    ),
    (
        re.compile(r"premieres in|live event will begin|is upcoming|is a live", re.I),
        "live_unsupported",
        "Les directs et les premières à venir ne sont pas pris en charge.",
        False,
        422,
    ),
    (
        re.compile(r"no video found|cannot parse data", re.I),
        "no_video_found",
        "Aucune vidéo n'a pu être lue à cette adresse : la publication ne contient peut-être pas de "
        "vidéo, ou elle n'est pas accessible sans connexion. Si elle s'affiche dans votre navigateur "
        "connecté à {platform}, configurez les cookies {platform} (Paramètres > Cookies) ; "
        "sinon mettez yt-dlp à jour.",
        True,
        422,
    ),
    (
        re.compile(r"unsupported url", re.I),
        "unsupported_url",
        "yt-dlp ne reconnaît pas cette adresse comme une vidéo téléchargeable. Ouvrez la vidéo "
        "elle-même puis copiez son lien.",
        False,
        422,
    ),
    (
        re.compile(
            r"impersonat\w*.{0,80}(?:not available|unavailable|not installed|missing)|"
            r"requires? impersonation|no impersonate target",
            re.I,
        ),
        "impersonation_missing",
        "{platform} exige que yt-dlp imite un navigateur, et la bibliothèque nécessaire est absente "
        "du serveur : installez-la (pip install -U curl_cffi), redémarrez l'application puis réessayez.",
        True,
        503,
    ),
    (
        re.compile(r"requested format is not available|no video formats found", re.I),
        "format_unavailable",
        "Aucun format correspondant à ces options n'est disponible. "
        "Relancez l'analyse et choisissez une autre résolution ou un autre format.",
        False,
        422,
    ),
    (
        re.compile(r"ffmpeg|ffprobe", re.I),
        "ffmpeg_missing",
        "FFmpeg est introuvable ou a échoué : il est nécessaire pour assembler la "
        "vidéo et convertir les sous-titres. Installez-le et vérifiez qu'il est dans le PATH.",
        True,
        503,
    ),
    (
        re.compile(r"no space left|disk full|not enough space", re.I),
        "disk_full",
        "Plus d'espace disponible dans le dossier de destination.",
        True,
        507,
    ),
    (
        re.compile(r"permission denied|access is denied|read-only file system", re.I),
        "disk_permission",
        "Le dossier de destination n'est pas accessible en écriture.",
        True,
        500,
    ),
    (
        re.compile(r"http error 429|too many requests|rate[- ]?limit", re.I),
        "rate_limited",
        "{platform} limite temporairement les requêtes. Patientez quelques minutes puis réessayez.",
        True,
        429,
    ),
    (
        re.compile(
            r"unable to extract|please report this issue|n.?sig extraction failed|"
            r"signature extraction failed",
            re.I,
        ),
        "extractor_outdated",
        "yt-dlp n'a pas réussi à lire cette vidéo : {platform} a probablement changé. "
        "Mettez yt-dlp à jour (pip install -U yt-dlp) puis réessayez.",
        True,
        502,
    ),
    (
        re.compile(
            r"unable to download|timed out|timeout|connection (?:reset|refused|aborted|error)|"
            r"temporary failure|name or service not known|getaddrinfo|network is unreachable|"
            r"max retries exceeded|http error 5\d\d|remote end closed|incompleteread|"
            r"\bssl|urlopen error|no route to host|read error|transporterror|"
            r"unable to connect",
            re.I,
        ),
        "network",
        "Erreur réseau : {platform} est injoignable ou la connexion a été coupée. "
        "Vérifiez votre connexion Internet puis réessayez.",
        True,
        502,
    ),
]


def classify_error(raw: object, platform: str | None = None) -> AppError:
    """Transforme une erreur brute (yt-dlp, système) en AppError exploitable.

    `platform` : plateforme de la vidéo (clé de `core.platforms`) ; elle personnalise les messages
    (« YouTube exige une connexion », « Facebook limite temporairement les requêtes »…)."""
    label = platforms.get(platform).label
    text = clean_message(raw)
    if isinstance(raw, BaseException):
        detail = describe_exception(raw)
    else:
        detail = clean_message(raw, MAX_DETAIL_LENGTH)
    for pattern, code, message, retryable, status in _RULES:
        if pattern.search(text):
            if code in _AUTH_MESSAGES:
                message = f"{_AUTH_MESSAGES[code].format(platform=label)} {_auth_hint(platform)}"
            else:
                message = message.format(platform=label)
            return AppError(code, message, status=status, retryable=retryable, detail=detail)
    summary = f" Détail : {text}" if text else ""
    return AppError(
        "download_failed",
        f"L'opération a échoué.{summary}",
        status=502,
        retryable=True,
        detail=detail,
    )


def classify_exception(exc: BaseException, platform: str | None = None) -> AppError:
    """Comme `classify_error`, pour une exception : le texte de yt-dlp (`msg`) sert à classer,
    et le détail garde le type d'erreur et son texte complet."""
    error = classify_error(getattr(exc, "msg", None) or exc, platform)
    error.detail = describe_exception(exc)
    return error
