#!/usr/bin/env bash
# ytmovie.sh — lanceur du téléchargeur YouTube et Facebook (Linux, Xubuntu, macOS ; bash ou zsh)
#
# Usage :
#   ./ytmovie.sh [URL] [-o DOSSIER] [-n NOM]   lance le téléchargeur (questions dans le terminal)
#   ./ytmovie.sh URL -y [--profile mp4] [-q 720]   sans question, options en ligne de commande
#   ./ytmovie.sh URL --cookies-from-browser firefox   cookies d'un navigateur (une seule fois)
#   ./ytmovie.sh URL --cookies cookies.txt            fichier de cookies (une seule fois)
#   ./ytmovie.sh --update             met à jour yt-dlp dans .venv
#   ./ytmovie.sh --reset              supprime .venv (recréé au prochain lancement)
#   ./ytmovie.sh --help               affiche cette aide
#
# Même configuration (.env) et mêmes cookies que l'interface web. Le script vérifie Python (>= 3.12),
# le module venv et FFmpeg, puis lance ytmovie.py : .venv et les dépendances du projet sont créés
# automatiquement. Toutes les options : ./ytmovie.sh URL -h (ou python manage.py ytmovie -h).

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

usage() { sed -n '2,15p' "${BASH_SOURCE[0]:-$0}" | sed 's/^# \{0,1\}//'; }

[ -f "$MAIN" ] || die "ytmovie.py introuvable dans $SCRIPT_DIR"

case "${1:-}" in
    -h|--help) usage; exit 0 ;;
    --reset)
        rm -rf "$VENV_DIR"
        echo "Environnement .venv supprimé. Il sera recréé au prochain lancement."
        exit 0 ;;
esac

# --- Python >= 3.12 ---------------------------------------------------------
PYTHON=""
for candidate in python3 python; do
    if command -v "$candidate" >/dev/null 2>&1 \
       && "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 12))' 2>/dev/null; then
        PYTHON="$candidate"
        break
    fi
done
[ -n "$PYTHON" ] || die "Python 3.12 ou supérieur est requis (Django 6.1).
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
