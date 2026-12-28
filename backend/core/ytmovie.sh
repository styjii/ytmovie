#!/usr/bin/env bash
# ytmovie.sh: YouTube and Facebook downloader launcher (Linux, Xubuntu, macOS; bash or zsh)
#
#   ./ytmovie.sh [URL] [options]       download (asks questions in the terminal if needed)
#   ./ytmovie.sh --update              prepare or update .venv and yt-dlp
#   ./ytmovie.sh --reset               delete .venv (recreated at the next launch)
#   ./ytmovie.sh --help                help
#
# This script only finds the project root and a Python >= 3.12, then hands over, with the same
# arguments, to core/ytmovie.py. The latter uses the project virtual environment (.venv, AT THE
# ROOT: the one of `python manage.py`), creates it if needed, installs requirements.txt in it and
# checks FFmpeg. Same program as `python manage.py ytmovie`: same options, same configuration
# (.env), same cookies, same messages and exit codes.

set -euo pipefail

# Real folder of the script, even when called through a symlink or an alias.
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

# --- launch: the current folder is kept (relative -o, relative cookies.txt, etc.) ----------
exec "$PYTHON" "$MAIN" "$@"
