"""Erreurs applicatives : messages lisibles, codes stables, aucune fuite de secret."""

from __future__ import annotations

import re
from pathlib import Path

from django.conf import settings

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
LEVEL_RE = re.compile(r"^(?:ERROR|WARNING):\s*", re.IGNORECASE)
MAX_MESSAGE_LENGTH = 500


class AppError(Exception):
    """Erreur destinée à l'utilisateur, avec un code stable et un statut HTTP."""

    def __init__(
        self,
        code: str,
        message: str,
        status: int = 400,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.retryable = retryable

    def payload(self) -> dict:
        return {
            "error": {
                "code": self.code,
                "message": self.message,
                "retryable": self.retryable,
            }
        }


def clean_message(text: object) -> str:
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
    if len(value) > MAX_MESSAGE_LENGTH:
        value = value[: MAX_MESSAGE_LENGTH - 1].rstrip() + "…"
    return value


def _cookies_configured() -> bool:
    return bool(
        getattr(settings, "YTMOVIE_COOKIES_FILE", None)
        or getattr(settings, "YTMOVIE_COOKIES_FROM_BROWSER", "")
    )


# (motif, code, message, réessayable, statut HTTP quand l'erreur survient à l'analyse)
_RULES: list[tuple[re.Pattern[str], str, str, bool, int]] = [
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
        "Cette vidéo est réservée aux adultes : une session YouTube connectée est "
        "nécessaire. Configurez les cookies dans .env puis réessayez.",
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
            r"has been terminated|account associated with this video|copyright",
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
        "YouTube limite temporairement les requêtes. Patientez quelques minutes puis réessayez.",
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
        "yt-dlp n'a pas réussi à lire cette vidéo : YouTube a probablement changé. "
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
        "Erreur réseau : YouTube est injoignable ou la connexion a été coupée. "
        "Vérifiez votre connexion Internet puis réessayez.",
        True,
        502,
    ),
]


def classify_error(raw: object) -> AppError:
    """Transforme une erreur brute (yt-dlp, système) en AppError exploitable."""
    text = clean_message(raw)
    for pattern, code, message, retryable, status in _RULES:
        if pattern.search(text):
            if code == "bot_check":
                if _cookies_configured():
                    message = (
                        "YouTube demande de confirmer que vous n'êtes pas un robot, malgré les "
                        "cookies configurés. Ils sont peut-être expirés : réexportez-les, "
                        "puis redémarrez le serveur et réessayez."
                    )
                else:
                    message = (
                        "YouTube demande de confirmer que vous n'êtes pas un robot. Configurez "
                        "des cookies (YTMOVIE_COOKIES_FILE ou YTMOVIE_COOKIES_FROM_BROWSER dans "
                        ".env), redémarrez le serveur puis réessayez."
                    )
            return AppError(code, message, status=status, retryable=retryable)
    detail = f" Détail : {text}" if text else ""
    return AppError(
        "download_failed",
        f"L'opération a échoué.{detail}",
        status=502,
        retryable=True,
    )
