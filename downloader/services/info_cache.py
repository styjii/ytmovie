"""Mémoire des analyses récentes, pour ne pas interroger deux fois le site.

Sans cela, chaque téléchargement refait l'extraction complète que l'analyse vient de faire
(page de la vidéo, appels « player », lecteur JavaScript), avec les pauses entre requêtes qui
protègent contre le blocage (`--sleep-requests`) : plusieurs secondes d'attente pure avant
le premier octet, et des requêtes de plus envoyées au site.

La réponse de yt-dlp (`extract_info`) est gardée quelques minutes dans la mémoire du processus,
jamais sur disque ni en base : elle contient les adresses signées des flux. Quand elle manque
ou a expiré (redémarrage, autre processus serveur, délai dépassé), le téléchargement fait
l'extraction habituelle : cette mémoire n'est qu'une accélération, jamais une nécessité.
"""

from __future__ import annotations

import copy
import threading
import time
from collections import OrderedDict
from typing import Any

# Les adresses de flux de YouTube et Facebook restent valables des heures ; dix minutes couvrent
# largement le temps de choisir les options et de confirmer, avec une grande marge de sécurité.
TTL_SECONDS = 600
MAX_ENTRIES = 8  # la taille d'une analyse dépend de la vidéo (formats, langues de sous-titres) : la mémoire est bornée

_lock = threading.Lock()
_entries: OrderedDict[tuple[str, str], tuple[float, dict[str, Any]]] = OrderedDict()


def _key(platform: str | None, video_id: object) -> tuple[str, str]:
    return str(platform or ""), str(video_id or "")


def remember(platform: str | None, video_id: object, info: dict[str, Any]) -> None:
    """Garde l'analyse d'une vidéo. Les playlists et réponses sans format ne sont pas gardées."""
    if not video_id or info.get("_type", "video") != "video" or not info.get("formats"):
        return
    with _lock:
        _entries[_key(platform, video_id)] = (time.monotonic(), info)
        _entries.move_to_end(_key(platform, video_id))
        while len(_entries) > MAX_ENTRIES:
            _entries.popitem(last=False)


def recall(platform: str | None, video_id: object) -> dict[str, Any] | None:
    """L'analyse d'une vidéo si elle est récente, sinon None.

    Renvoie une COPIE : yt-dlp modifie le dictionnaire qu'on lui donne (formats choisis,
    noms de fichiers), et l'original doit rester intact pour une nouvelle tentative."""
    key = _key(platform, video_id)
    with _lock:
        entry = _entries.get(key)
        if entry is None:
            return None
        stored_at, info = entry
        if time.monotonic() - stored_at > TTL_SECONDS:
            del _entries[key]
            return None
    return copy.deepcopy(info)


def forget(platform: str | None, video_id: object) -> None:
    with _lock:
        _entries.pop(_key(platform, video_id), None)


def clear() -> None:
    with _lock:
        _entries.clear()
