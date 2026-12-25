#!/usr/bin/env python3
"""Agent local : lit les cookies YouTube et Facebook d'un navigateur de CETTE machine et les envoie à un serveur YTMovie.

Usage :
    python ytmovie_cookie_agent.py --server https://mon-serveur:8100 --browser firefox [--profile NOM]
Le jeton d'import (créé dans YTMovie > Cookies) est demandé au clavier, ou lu dans la variable
d'environnement YTMOVIE_TOKEN (évitez --token : il apparaîtrait dans la liste des processus).
Nécessite yt-dlp (pip install yt-dlp). HTTPS est exigé, sauf vers localhost ou avec --insecure.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

# À garder identique à core.platforms.cookie_domains() (un test le vérifie) : ce script est autonome.
KEPT = ("youtube.com", "youtube-nocookie.com", "google.com", "googlevideo.com", "facebook.com")


def netscape(jar) -> str:
    lines = ["# Netscape HTTP Cookie File"]
    for c in jar:
        host = c.domain.lstrip(".").lower()
        if not any(host == d or host.endswith("." + d) for d in KEPT):
            continue  # on n'envoie que ce qui sert à YouTube ou Facebook
        http_only = c.has_nonstandard_attr("HttpOnly") if hasattr(c, "has_nonstandard_attr") else False
        lines.append("\t".join([
            ("#HttpOnly_" if http_only else "") + c.domain,
            "TRUE" if c.domain.startswith(".") else "FALSE",
            c.path or "/", "TRUE" if c.secure else "FALSE",
            str(int(c.expires or 0)), c.name, c.value or "",
        ]))
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--server", required=True, help="adresse de YTMovie, ex. https://mon-serveur:8100")
    parser.add_argument("--browser", required=True, help="firefox, chrome, chromium, edge, brave, opera, vivaldi…")
    parser.add_argument("--profile", help="nom ou chemin du profil (facultatif)")
    parser.add_argument("--token", help="jeton d'import (préférez YTMOVIE_TOKEN ou la saisie au clavier)")
    parser.add_argument("--insecure", action="store_true", help="accepter HTTP en clair hors localhost")
    args = parser.parse_args()

    url = urllib.parse.urlparse(args.server)
    local = url.hostname in ("localhost", "127.0.0.1", "::1")
    if url.scheme not in ("http", "https") or not url.hostname:
        print("Adresse de serveur invalide.", file=sys.stderr)
        return 2
    if url.scheme == "http" and not local and not args.insecure:
        print("Refusé : HTTP en clair enverrait vos cookies de session sans chiffrement. Utilisez HTTPS ou --insecure.", file=sys.stderr)
        return 2
    token = args.token or os.environ.get("YTMOVIE_TOKEN") or getpass.getpass("Jeton d'import : ")

    try:
        from yt_dlp.cookies import extract_cookies_from_browser
    except ImportError:
        print("yt-dlp est requis : pip install yt-dlp", file=sys.stderr)
        return 2
    try:
        jar = extract_cookies_from_browser(args.browser, args.profile)
    except Exception as exc:  # navigateur absent, base verrouillée, déchiffrement impossible…
        print(f"Lecture des cookies impossible : {exc}", file=sys.stderr)
        print("Fermez le navigateur, ou essayez Firefox ou l'extension.", file=sys.stderr)
        return 1
    body = json.dumps({"cookies": netscape(jar)}).encode("utf-8")
    request = urllib.request.Request(
        f"{url.scheme}://{url.netloc}/api/cookies/agent-import/", data=body, method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            data = json.load(response)
    except urllib.error.HTTPError as exc:
        try:
            message = json.load(exc)["error"]["message"]
        except Exception:
            message = f"erreur HTTP {exc.code}"
        print(f"Refusé par le serveur : {message}", file=sys.stderr)
        return 1
    except (urllib.error.URLError, OSError) as exc:
        print(f"Serveur injoignable : {exc}", file=sys.stderr)
        return 1
    summary = data["summary"]
    print(f"{summary['cookies']} cookie(s) envoyés.")
    for warning in summary.get("warnings", []):
        print("Attention :", warning)
    return 0


if __name__ == "__main__":
    sys.exit(main())
