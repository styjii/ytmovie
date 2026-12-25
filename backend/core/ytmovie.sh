#!/usr/bin/env bash
# ytmovie.sh — lanceur du téléchargeur YouTube et Facebook (Linux, Xubuntu, macOS ; bash ou zsh)
#
#   ./ytmovie.sh [URL] [options]       télécharge (questions dans le terminal si besoin)
#   ./ytmovie.sh --update              prépare ou met à jour .venv et yt-dlp
#   ./ytmovie.sh --reset               supprime .venv (recréé au prochain lancement)
#   ./ytmovie.sh --help                aide
#
# Ce script se contente de retrouver la racine du projet et un Python >= 3.12, puis de passer la
# main, avec les mêmes arguments, à core/ytmovie.py. C'est lui qui utilise l'environnement virtuel
# du projet (.venv, À LA RACINE : celui de `python manage.py`), le crée au besoin, y installe
# requirements.txt et vérifie FFmpeg. Même programme que `python manage.py ytmovie` : mêmes options,
# même configuration (.env), mêmes cookies, mêmes messages et codes de sortie.

set -euo pipefail

# Dossier réel du script, même appelé via un lien symbolique ou un alias.
src="${BASH_SOURCE[0]:-$0}"
while [ -L "$src" ]; do
    dir="$(cd -P "$(dirname "$src")" >/dev/null 2>&1 && pwd)"
    src="$(readlink "$src")"
    [[ "$src" != /* ]] && src="$dir/$src"
done
SCRIPT_DIR="$(cd -P "$(dirname "$src")" >/dev/null 2>&1 && pwd)"
PROJECT_ROOT="$(cd -P "$SCRIPT_DIR/.." >/dev/null 2>&1 && pwd)"
MAIN="$SCRIPT_DIR/ytmovie.py"

die() { printf 'Erreur : %s\n' "$*" >&2; exit 1; }

[ -f "$MAIN" ] || die "ytmovie.py introuvable dans $SCRIPT_DIR"
[ -f "$PROJECT_ROOT/manage.py" ] \
    || die "racine du projet introuvable : manage.py est absent de $PROJECT_ROOT
  ytmovie.sh doit rester dans le dossier core/ du projet."

# --- Python >= 3.12 ---------------------------------------------------------
PYTHON=""
for candidate in python3 python3.13 python3.12 python; do
    if command -v "$candidate" >/dev/null 2>&1 \
       && "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 12))' 2>/dev/null; then
        PYTHON="$candidate"
        break
    fi
done
[ -n "$PYTHON" ] || die "Python 3.12 ou supérieur est requis (Django 6.1).
  Xubuntu / Ubuntu : sudo apt install python3 python3-venv
  macOS            : brew install python"

# --- lancement : le dossier courant est conservé (-o relatif, cookies.txt relatif…) ----------
exec "$PYTHON" "$MAIN" "$@"
