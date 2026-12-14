"""Exceptions communes de `core/` : une hiérarchie courte, sans dépendance externe."""

from __future__ import annotations


class YTMovieError(RuntimeError):
    """Erreur d'usage (prérequis, destination…) : la CLI l'affiche et quitte,
    l'application Django la transforme en message pour l'utilisateur."""


class FilenameError(YTMovieError):
    """Nom de fichier ou longueur de destination inutilisable (message destiné à l'utilisateur)."""
