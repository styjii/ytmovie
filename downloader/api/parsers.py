"""Lecture des corps de requête : taille bornée, objet JSON exigé."""

from __future__ import annotations

import json

from rest_framework.parsers import BaseParser

from ..errors import AppError


class LimitedJSONParser(BaseParser):
    """JSON dont la taille est limitée par la vue (`view.max_body_bytes`)."""

    media_type = "application/json"

    def parse(self, stream, media_type=None, parser_context=None) -> dict:
        limit = (parser_context or {})["view"].max_body_bytes
        raw = stream.read(limit + 1)
        if len(raw) > limit:
            raise AppError("payload_too_large", "Requête trop volumineuse.", 413)
        try:
            data = json.loads(raw or b"{}")
        except (ValueError, RecursionError):  # ValueError couvre aussi UnicodeDecodeError
            raise AppError("invalid_json", "Requête illisible (JSON attendu).", 400) from None
        if not isinstance(data, dict):
            raise AppError("invalid_json", "Requête illisible (objet JSON attendu).", 400)
        return data
