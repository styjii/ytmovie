"""Outils externes dont dépend le téléchargement : FFmpeg et un moteur JavaScript.

Ni l'un ni l'autre ne s'installe avec pip : on vérifie seulement qu'ils sont dans le PATH.
Sans dépendance à Django ni à yt-dlp.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass

JS_RUNTIMES = ("deno", "node", "bun", "quickjs")


@dataclass(frozen=True)
class JavaScriptRuntime:
    """Moteur JavaScript trouvé dans le PATH."""

    name: str
    path: str


def ffmpeg_available() -> bool:
    try:
        subprocess.run(
            ["ffmpeg", "-version"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
    except (FileNotFoundError, subprocess.CalledProcessError, OSError):
        return False
    return True


def find_js_runtime() -> JavaScriptRuntime | None:
    """Premier moteur JavaScript trouvé dans le PATH, sinon None."""
    for name in JS_RUNTIMES:
        path = shutil.which(name)
        if path:
            return JavaScriptRuntime(name, path)
    return None


def js_runtime_args(warn: bool = True) -> list[str]:
    """Active le premier moteur JavaScript trouvé (deno, node, bun, quickjs).

    YouTube en a besoin pour déchiffrer certains formats ; sans lui, yt-dlp
    peut ne voir que des formats de qualité réduite.
    """
    runtime = find_js_runtime()
    if runtime:
        return ["--js-runtimes", f"{runtime.name}:{runtime.path}"]
    if warn:
        print(
            "\nAttention : aucun moteur JavaScript (deno, node, bun, quickjs) trouvé.\n"
            "YouTube peut alors proposer moins de formats (qualité réduite).\n"
            "Installe Node.js ou Deno, puis relance le programme."
        )
    return []
