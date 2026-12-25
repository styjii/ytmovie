"""Lecture et validation d'un fichier de cookies au format Netscape (« cookies.txt »).

Module sans dépendance à Django. Principes :
- on ne garde que les cookies utiles aux plateformes prises en charge (YouTube/Google, Facebook :
  voir `core.platforms`), le reste est écarté (minimisation) ;
- une erreur de format ou un fichier inutilisable est refusé, avec un message qui ne
  reprend jamais le contenu du fichier (seulement des numéros de lignes) ;
- un fichier au format correct n'est PAS présenté comme valide auprès du site : l'analyse
  décrit ce qu'il contient (cookies de session présents, expirés), rien de plus.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Iterable

from core import platforms

HEADER = "# Netscape HTTP Cookie File"
HTTP_ONLY_PREFIX = "#HttpOnly_"
MAX_LINE_BYTES = 8192
MAX_COOKIES = 3000
# Domaines conservés : le reste (autres sites présents dans l'export) est écarté avant stockage.
KEPT_DOMAINS = platforms.cookie_domains()
# Cookies qui prouvent qu'une session est ouverte (leur présence n'est pas une preuve de validité).
LOGIN_COOKIES = platforms.login_cookie_names()
_DOMAIN_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_BAD_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def login_platforms(cookies: Iterable[tuple[str, str]]) -> list[str]:
    """Plateformes pour lesquelles des cookies de session sont présents.

    `cookies` : couples (domaine, nom). Un cookie de session ne compte que pour la plateforme
    dont il porte le domaine (un cookie « xs » de facebook.com n'ouvre pas de session YouTube)."""
    pairs = [(d.lstrip(".").lower(), n) for d, n in cookies]
    return [
        p.key
        for p in platforms.PLATFORMS.values()
        if any(n in p.login_cookies and platforms.covers_domains(p, [d]) for d, n in pairs)
    ]


class CookieFileError(ValueError):
    """Fichier refusé. `code` est stable ; `message` est destiné à l'utilisateur."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Cookie:
    domain: str
    subdomains: bool
    path: str
    secure: bool
    expires: int  # 0 : cookie de session
    name: str
    value: str
    http_only: bool = False

    def line(self) -> str:
        domain = (HTTP_ONLY_PREFIX if self.http_only else "") + self.domain
        return "\t".join(
            (domain, "TRUE" if self.subdomains else "FALSE", self.path,
             "TRUE" if self.secure else "FALSE", str(self.expires), self.name, self.value)
        )

    def is_expired(self, now: float) -> bool:
        return 0 < self.expires <= now

    def is_kept(self) -> bool:
        host = self.domain.lstrip(".").lower()
        return any(host == d or host.endswith("." + d) for d in KEPT_DOMAINS)


@dataclass
class Analysis:
    """Description d'un fichier de cookies, sans aucune valeur de cookie."""

    cookies: int = 0
    dropped: int = 0
    expired: int = 0
    domains: list[str] = field(default_factory=list)
    has_login: bool = False  # session ouverte sur au moins une plateforme
    logins: list[str] = field(default_factory=list)  # clés des plateformes avec session (« youtube »…)
    login_expires_at: str | None = None
    warnings: list[str] = field(default_factory=list)

    def public(self) -> dict:
        return {
            "cookies": self.cookies, "dropped": self.dropped, "expired": self.expired,
            "domains": self.domains, "has_login": self.has_login, "logins": self.logins,
            "login_expires_at": self.login_expires_at, "warnings": self.warnings,
        }


@dataclass(frozen=True)
class Validated:
    text: str  # fichier normalisé, à ne jamais journaliser ni renvoyer
    analysis: Analysis


def decode(raw: bytes) -> str:
    if b"\x00" in raw:
        raise CookieFileError("format", "Ce fichier est binaire, pas un fichier cookies.txt.")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise CookieFileError(
            "encoding", "Le fichier n'est pas encodé en UTF-8 : réexportez-le depuis l'extension."
        ) from None


def _parse_line(line: str) -> Cookie:
    http_only = line.startswith(HTTP_ONLY_PREFIX)
    if http_only:
        line = line[len(HTTP_ONLY_PREFIX):]
    parts = line.split("\t")
    if len(parts) == 6:  # certains exports omettent la tabulation finale d'une valeur vide
        parts.append("")
    if len(parts) != 7:
        raise ValueError("champs")
    domain, subdomains, path, secure, expires, name, value = parts
    if not _DOMAIN_RE.match(domain) or not path.startswith("/"):
        raise ValueError("domaine ou chemin")
    flags = []
    for flag in (subdomains, secure):
        if flag.upper() not in ("TRUE", "FALSE"):
            raise ValueError("drapeau")
        flags.append(flag.upper() == "TRUE")
    exp = int(float(expires))
    if exp < 0 or exp > 253402300799:
        raise ValueError("expiration")
    if _BAD_CHARS.search(name) or _BAD_CHARS.search(value):
        raise ValueError("caractères")
    return Cookie(domain, flags[0], path, flags[1], exp, name, value, http_only)


def validate(text: str, now: float | None = None) -> Validated:
    """Vérifie un fichier cookies.txt et renvoie sa version normalisée (cookies utiles seulement)."""
    now = time.time() if now is None else now
    if not text.strip():
        raise CookieFileError("empty", "Le fichier est vide.")
    if text.lstrip().startswith(("[", "{")):
        raise CookieFileError(
            "format",
            "Ce fichier semble être au format JSON. Exportez les cookies au format "
            "Netscape (« cookies.txt »).",
        )
    parsed: list[Cookie] = []
    bad: list[int] = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip("\r\n")
        if not line.strip() or (line.startswith("#") and not line.startswith(HTTP_ONLY_PREFIX)):
            continue
        if len(line.encode("utf-8")) > MAX_LINE_BYTES:
            bad.append(number)
            continue
        try:
            parsed.append(_parse_line(line))
        except ValueError:
            bad.append(number)
        if len(parsed) > MAX_COOKIES:
            raise CookieFileError("too_many", f"Trop de cookies (maximum {MAX_COOKIES}).")
    if bad:
        shown = ", ".join(map(str, bad[:8])) + ("…" if len(bad) > 8 else "")
        raise CookieFileError(
            "format",
            f"Ce fichier n'est pas au format Netscape (cookies.txt) : {len(bad)} ligne(s) "
            f"illisible(s), notamment ligne(s) {shown}.",
        )
    if not parsed:
        raise CookieFileError("empty", "Le fichier ne contient aucun cookie.")

    kept = [c for c in parsed if c.is_kept()]
    if not kept:
        # Le code « no_youtube » date de l'époque où seul YouTube était pris en charge : conservé.
        sites = ", ".join(p.site for p in platforms.PLATFORMS.values())
        raise CookieFileError(
            "no_youtube",
            f"Aucun cookie de {platforms.names()} dans ce fichier ({sites}, google.com) : il est "
            f"inutilisable ici. Exportez les cookies pendant que vous êtes sur {sites.replace(', ', ' ou ')}.",
        )
    alive = [c for c in kept if not c.is_expired(now)]
    if not alive:
        raise CookieFileError(
            "expired", f"Tous les cookies {platforms.names()} de ce fichier ont expiré : reconnectez-vous "
            "au site puis réexportez-les."
        )

    logins = login_platforms((c.domain, c.name) for c in alive)
    login = [c for c in alive if c.name in LOGIN_COOKIES]
    expiries = [c.expires for c in login if c.expires]
    analysis = Analysis(
        cookies=len(alive),
        dropped=len(parsed) - len(kept),
        expired=len(kept) - len(alive),
        domains=sorted({c.domain.lstrip(".").lower() for c in alive}),
        has_login=bool(logins),
        logins=logins,
        login_expires_at=(
            datetime.fromtimestamp(min(expiries), timezone.utc).isoformat() if expiries else None
        ),
    )
    if not logins:
        analysis.warnings.append(
            f"Aucun cookie de session ({platforms.names()}) : ce fichier correspond à un navigateur non "
            "connecté, il ne suffira pas pour les vidéos réservées aux comptes connectés."
        )
    if analysis.expired:
        analysis.warnings.append(f"{analysis.expired} cookie(s) expiré(s) ont été ignorés.")
    if analysis.dropped:
        analysis.warnings.append(
            f"{analysis.dropped} cookie(s) d'autres sites ont été écartés : seuls ceux de "
            f"{platforms.names()} (et Google) sont conservés."
        )
    lines = [HEADER, "# Fichier généré par YTMovie : ne pas modifier.", ""]
    lines += [c.line() for c in alive]
    return Validated("\n".join(lines) + "\n", analysis)


def validate_bytes(raw: bytes, max_bytes: int, now: float | None = None) -> Validated:
    if len(raw) > max_bytes:
        raise CookieFileError(
            "too_large", f"Fichier trop volumineux ({max_bytes // 1024} Ko maximum pour un fichier de cookies)."
        )
    return validate(decode(raw), now)
