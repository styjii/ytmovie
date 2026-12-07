#!/usr/bin/env bash
# ytmovie.sh — lanceur de YouTube Downloader (Linux, Xubuntu, macOS ; bash ou zsh)
#
# Usage :
#   ./ytmovie.sh [URL] [-o DOSSIER]   lance le téléchargeur
#   ./ytmovie.sh URL --cookies-from-browser firefox   utilise les cookies du navigateur
#   ./ytmovie.sh URL --cookies cookies.txt            utilise un fichier de cookies
#   ./ytmovie.sh --update             met à jour yt-dlp dans .venv
#   ./ytmovie.sh --reset              supprime .venv (recréé au prochain lancement)
#   ./ytmovie.sh --help               affiche cette aide
#
# Le script vérifie Python (>= 3.10), le module venv et FFmpeg, puis lance
# ytmovie.py. Le dossier .venv et yt-dlp sont créés automatiquement.

set -euo pipefail

# Dossier réel du script, même appelé via un lien symbolique ou un alias.
src="${BASH_SOURCE[0]:-$0}"
while [ -L "$src" ]; do
    dir="$(cd -P "$(dirname "$src")" >/dev/null 2>&1 && pwd)"
    src="$(readlink "$src")"
    [[ "$src" != /* ]] && src="$dir/$src"
done
SCRIPT_DIR="$(cd -P "$(dirname "$src")" >/dev/null 2>&1 && pwd)"
MAIN="$SCRIPT_DIR/ytmovie.py"
VENV_DIR="$SCRIPT_DIR/.venv"

die() { printf 'Erreur : %s\n' "$*" >&2; exit 1; }

usage() { sed -n '2,13p' "${BASH_SOURCE[0]:-$0}" | sed 's/^# \{0,1\}//'; }

[ -f "$MAIN" ] || die "ytmovie.py introuvable dans $SCRIPT_DIR"

case "${1:-}" in
    -h|--help) usage; exit 0 ;;
    --reset)
        rm -rf "$VENV_DIR"
        echo "Environnement .venv supprimé. Il sera recréé au prochain lancement."
        exit 0 ;;
esac

# --- Python >= 3.10 ---------------------------------------------------------
PYTHON=""
for candidate in python3 python; do
    if command -v "$candidate" >/dev/null 2>&1 \
       && "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
        PYTHON="$candidate"
        break
    fi
done
[ -n "$PYTHON" ] || die "Python 3.10 ou supérieur est requis.
  Xubuntu / Ubuntu : sudo apt install python3 python3-venv
  macOS            : brew install python"

# --- module venv ------------------------------------------------------------
if [ ! -x "$VENV_DIR/bin/python" ]; then
    "$PYTHON" -c 'import venv, ensurepip' 2>/dev/null \
        || die "le module venv est absent.
  Xubuntu / Ubuntu : sudo apt install python3-venv"
fi

# --- FFmpeg -----------------------------------------------------------------
command -v ffmpeg >/dev/null 2>&1 || die "FFmpeg est introuvable.
  Xubuntu / Ubuntu : sudo apt update && sudo apt install ffmpeg
  macOS            : brew install ffmpeg"

# --- mise à jour de yt-dlp --------------------------------------------------
if [ "${1:-}" = "--update" ]; then
    if [ ! -x "$VENV_DIR/bin/python" ]; then
        echo "Création de .venv…"
        "$PYTHON" -m venv "$VENV_DIR"
    fi
    "$VENV_DIR/bin/python" -m pip install --upgrade pip
    "$VENV_DIR/bin/python" -m pip install --upgrade "yt-dlp[default]" curl_cffi
    exit 0
fi

# --- lancement --------------------------------------------------------------
exec "$PYTHON" "$MAIN" "$@"
