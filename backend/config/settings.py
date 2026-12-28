"""Django settings of the YTMovie project.

Everything sensitive or machine-specific (secret key, hosts, download folder, cookies) comes from
the `.env` file: see `.env.example`.
"""

import sys
import tempfile
import warnings
from pathlib import Path

import environ
from django.core.exceptions import ImproperlyConfigured
from django.utils.csp import CSP

from core import hardware
from core.filenames import DestinationDirectory

from .admin_url import clean_admin_url

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env()
# Read .env if present; variables already set in the environment take precedence.
environ.Env.read_env(BASE_DIR / ".env")


def _env_list(name: str, default: list[str]) -> list[str]:
    """Comma-separated list (like `env.list`, whose type stub accepts no default)."""
    raw = env.str(name, default=",".join(default))
    return [item for item in raw.split(",") if item]


def _absolute(value: str) -> Path:
    """Absolute path; a relative path starts from the project root."""
    path = Path(value).expanduser()
    return path if path.is_absolute() else BASE_DIR / path


# --------------------------------------------------------------------------
# Security
# --------------------------------------------------------------------------
# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = env.bool("DJANGO_DEBUG", default=False)

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = env.str("DJANGO_SECRET_KEY", default="")
def _is_cli_command() -> bool:
    """`python manage.py ytmovie`: the CLI, like the `core/ytmovie.py` launcher (which sets YTMOVIE_CLI
    itself, since its command line is the CLI one).
    """
    command = next((arg for arg in sys.argv[1:] if not arg.startswith("-")), None)
    return command == "ytmovie"


# The CLI has no web server: the secret key only serves to mask possible secrets in error
# messages. It is therefore not required, whatever the CLI entry point.
CLI = env.bool("YTMOVIE_CLI", default=_is_cli_command())
if not SECRET_KEY and CLI:
    SECRET_KEY = "<REDACTED>"
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured(
            "DJANGO_SECRET_KEY est absent. Copiez .env.example vers .env puis "
            "renseignez une clé secrète (voir les instructions dans .env.example)."
        )
    warnings.warn(
        "DJANGO_SECRET_KEY absent : clé de développement utilisée (DJANGO_DEBUG=True).",
        stacklevel=1,
    )
    SECRET_KEY = "<REDACTED>"

ALLOWED_HOSTS = _env_list("DJANGO_ALLOWED_HOSTS", ["localhost", "127.0.0.1", "[::1]"])

# Origins allowed for POST requests (CSRF) behind a proxy or over HTTPS,
# par exemple : https://ytmovie.example.org
CSRF_TRUSTED_ORIGINS = _env_list("DJANGO_CSRF_TRUSTED_ORIGINS", [])
# The CSRF token is read from the page (meta tag), never by JavaScript from the cookie.
CSRF_COOKIE_HTTPONLY = True
CSRF_FAILURE_VIEW = "downloader.views.csrf_failure"

# --- Sessions et cookies ---
# Project-specific cookie names: on "localhost" cookies are shared between all ports, and another
# Django project ("sessionid", "csrftoken") and this one would sign each other out.
SESSION_COOKIE_NAME = "ytmovie_session"
CSRF_COOKIE_NAME = "ytmovie_csrf"
SESSION_COOKIE_HTTPONLY = True  # jamais lisible depuis JavaScript
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 14 * 24 * 3600  # lifetime of a "remember me" session (14 days)
SESSION_EXPIRE_AT_BROWSER_CLOSE = False  # the "remember me" box of the login page decides
# Behind HTTPS (reverse proxy), set DJANGO_SECURE_COOKIES=True: cookies no longer travel in clear.
# Off by default so that login also works over HTTP on a trusted local network.
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = env.bool("DJANGO_SECURE_COOKIES", default=False)
SECURE_REFERRER_POLICY = "same-origin"


# --------------------------------------------------------------------------
# YTMovie
# --------------------------------------------------------------------------
# Folder for videos and subtitles. Same rule as the CLI: YTMOVIE_DIR, else the system default
# (core.filenames.DestinationDirectory.default).
_download_dir = env.str("YTMOVIE_DIR", default="").strip()
YTMOVIE_DIR = _absolute(_download_dir) if _download_dir else DestinationDirectory.default().path

# Cookies for YouTube's anti-bot check and for Facebook videos reserved to signed-in accounts
# (one or the other, never both).
# These values are never shown in the UI nor returned by the API.
_cookies_file = env.str("YTMOVIE_COOKIES_FILE", default="").strip()
YTMOVIE_COOKIES_FILE = _absolute(_cookies_file) if _cookies_file else None
YTMOVIE_COOKIES_FROM_BROWSER = env.str("YTMOVIE_COOKIES_FROM_BROWSER", default="").strip()

# --- YouTube cookie management ("Cookies" page of the UI) ---
# `manage.py test`: never read real browsers or files in data/.
TESTING = len(sys.argv) > 1 and sys.argv[1] == "test"
# Private server folder: imported cookies (encrypted) and encryption key. Never in Git.
_data_dir = env.str("YTMOVIE_DATA_DIR", default="").strip()
YTMOVIE_DATA_DIR = (
    Path(tempfile.mkdtemp(prefix="ytmovie-test-data-"))
    if TESTING
    else (_absolute(_data_dir) if _data_dir else BASE_DIR / "data")
)
# Encryption key of imported cookies (URL-safe base64 of 32 bytes). Without it, one is created in
# YTMOVIE_DATA_DIR/cookies.key. Generate: python -c "import secrets,base64;print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"
YTMOVIE_COOKIES_KEY = env.str("YTMOVIE_COOKIES_KEY", default="").strip()
# Local or remote execution: "auto" (detection), "local" or "remote".
# When local, the machine's browsers are detected and usable automatically.
YTMOVIE_MODE = env.str("YTMOVIE_MODE", default="remote" if TESTING else "auto").strip().lower()
YTMOVIE_COOKIES_MAX_BYTES = env.int("YTMOVIE_COOKIES_MAX_BYTES", default=512 * 1024)
# Lifetime of an import token (extension or agent), in days.
YTMOVIE_AGENT_TOKEN_DAYS = max(1, env.int("YTMOVIE_AGENT_TOKEN_DAYS", default=30))
# By default, importing cookies requires HTTPS or access from the server itself, because session
# cookies are transmitted. "True" accepts plain HTTP (trusted local network).
YTMOVIE_ALLOW_INSECURE_COOKIES = env.bool("YTMOVIE_ALLOW_INSECURE_COOKIES", default=False)

# Admin address (a single place to change: DJANGO_ADMIN_URL in .env).
ADMIN_URL = clean_admin_url(env.str("DJANGO_ADMIN_URL", default=""))

# Authentication of the Cookies page: the existing Django admin ("staff" account with the
# "manage_cookies" permission; a superuser has it by default).
# Accounts: open sign-up (YTMOVIE_ALLOW_SIGNUP=False closes it: accounts are then created with
# "manage.py createsuperuser" or in the admin), limits against repeated attempts.
YTMOVIE_ALLOW_SIGNUP = env.bool("YTMOVIE_ALLOW_SIGNUP", default=True)
YTMOVIE_LOGIN_MAX_ATTEMPTS = max(1, env.int("YTMOVIE_LOGIN_MAX_ATTEMPTS", default=5))  # échecs par identifiant et adresse
YTMOVIE_LOGIN_LOCK_MINUTES = max(1, env.int("YTMOVIE_LOGIN_LOCK_MINUTES", default=15))
YTMOVIE_SIGNUP_MAX_PER_HOUR = max(1, env.int("YTMOVIE_SIGNUP_MAX_PER_HOUR", default=10))  # par adresse
YTMOVIE_RESET_MAX_PER_HOUR = max(1, env.int("YTMOVIE_RESET_MAX_PER_HOUR", default=5))  # par adresse
PASSWORD_RESET_TIMEOUT = 2 * 3600  # validité du lien de réinitialisation, en secondes

# Nombre maximal de téléchargements simultanés (les analyses ne comptent pas).
YTMOVIE_MAX_CONCURRENT_DOWNLOADS = max(1, env.int("YTMOVIE_MAX_CONCURRENT_DOWNLOADS", default=2))

# Analyses (requêtes vers les sites) autorisées par compte et par minute.
YTMOVIE_ANALYZE_MAX_PER_MINUTE = max(1, env.int("YTMOVIE_ANALYZE_MAX_PER_MINUTE", default=10_000 if TESTING else 60))  # tests : compteur partagé

# Performances. Par défaut tout est réglé d'après la machine (cœurs, mémoire, tâches simultanées) ;
# chaque réglage peut être forcé dans .env (« auto » = automatique).
YTMOVIE_RESOURCES = hardware.detect()


def _auto_int(name: str, auto, maximum: int = 16):
    raw = env.str(name, default="auto").strip().lower()
    if raw in ("", "auto"):
        return auto
    try:
        return max(1, min(maximum, int(raw)))
    except ValueError:
        raise ImproperlyConfigured(f"{name} doit valoir « auto » ou un nombre entier (reçu : {raw!r}).") from None


# HLS/DASH fragments downloaded in parallel, per download (1 = one at a time).
YTMOVIE_FRAGMENT_THREADS = _auto_int(
    "YTMOVIE_FRAGMENT_THREADS", hardware.fragment_threads(YTMOVIE_RESOURCES, YTMOVIE_MAX_CONCURRENT_DOWNLOADS)
)
# FFmpeg threads of an H.264 conversion; None = computed at each conversion from the active jobs.
YTMOVIE_FFMPEG_THREADS = _auto_int("YTMOVIE_FFMPEG_THREADS", None)
_x264_preset = env.str("YTMOVIE_X264_PRESET", default="auto").strip().lower()
if _x264_preset in ("", "auto"):
    _x264_preset = hardware.DEFAULT_X264_PRESET
if _x264_preset not in hardware.X264_PRESETS:
    raise ImproperlyConfigured(f"YTMOVIE_X264_PRESET doit valoir « auto » ou l'un de : {', '.join(hardware.X264_PRESETS)}.")
YTMOVIE_X264_PRESET = _x264_preset
# Le téléchargement réutilise l'analyse faite quelques minutes plus tôt au lieu d'interroger
# de nouveau le site (voir downloader/services/info_cache.py).
YTMOVIE_REUSE_ANALYSIS = env.bool("YTMOVIE_REUSE_ANALYSIS", default=not TESTING)  # désactivé en test : mémoire partagée entre tests


# Application definition

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "downloader",
    "accounts",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # Admin static files, even with DJANGO_DEBUG=False (without a dedicated web server).
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    # Last: replaces the technical 404 page when DEBUG=True (see config/errors.py).
    "config.errors.DebugNotFoundMiddleware",
]

# API (Django REST Framework). Denied by default: any new view requires a signed-in account.
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["downloader.api.authentication.AppSessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],  # pas d'API navigable
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "EXCEPTION_HANDLER": "downloader.api.exceptions.exception_handler",
    "URL_FORMAT_OVERRIDE": None,
}

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"


# Database
# https://docs.djangoproject.com/en/6.1/ref/settings/#databases

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
        # Downloads write their progress from threads:
        # let SQLite wait rather than fail on a lock.
        "OPTIONS": {"timeout": 20, "transaction_mode": "IMMEDIATE"},
        # Test database in a file (not shared memory): the tests start real download threads.
        "TEST": {"NAME": BASE_DIR / "test_db.sqlite3"},
    }
}


# Password validation
# https://docs.djangoproject.com/en/6.1/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 10},
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]


# Internationalization
# https://docs.djangoproject.com/en/6.1/topics/i18n/

LANGUAGE_CODE = "fr"

TIME_ZONE = "UTC"

USE_I18N = True

USE_TZ = True


# Backend static files: Django admin only.
# Le frontend React (frontend/) a son propre build et ne passe jamais par Django.
# https://docs.djangoproject.com/en/6.1/howto/static-files/

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
try:  # WhiteNoise warns if the folder does not exist yet
    STATIC_ROOT.mkdir(exist_ok=True)
except OSError:
    pass
# In production, "python manage.py collectstatic" copies the files into STATIC_ROOT.
# Without that step, WhiteNoise serves the applications' files directly.
WHITENOISE_USE_FINDERS = True

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# Content Security Policy of Django responses (admin and API). It does not cover the React pages,
# which are served by their own server.
SECURE_CSP = {
    "default-src": [CSP.SELF],
    "script-src": [CSP.SELF],
    "style-src": [CSP.SELF],
    "img-src": [CSP.SELF, "data:"],
    "font-src": [CSP.SELF],
    "connect-src": [CSP.SELF],
    "base-uri": [CSP.SELF],
    "form-action": [CSP.SELF],
    "frame-ancestors": [CSP.NONE],
    "object-src": [CSP.NONE],
}


# Email
# https://docs.djangoproject.com/en/6.1/topics/email/#topic-email-configuration

# Password reset: without YTMOVIE_EMAIL_HOST, the message (with its link) is printed in the server
# console; with it, it is sent over SMTP (see .env.example).
DEFAULT_FROM_EMAIL = env.str("YTMOVIE_EMAIL_FROM", default="YTMovie <webmaster@localhost>")
_email_host = env.str("YTMOVIE_EMAIL_HOST", default="").strip()
if _email_host and not TESTING:
    _email_user = env.str("YTMOVIE_EMAIL_USER", default="").strip()
    MAILERS = {
        "default": {
            "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
            "OPTIONS": {
                "host": _email_host,
                "port": env.int("YTMOVIE_EMAIL_PORT", default=587),
                "use_tls": env.bool("YTMOVIE_EMAIL_TLS", default=True),
                "timeout": 15,
                **({"username": _email_user, "password": env.str("YTMOVIE_EMAIL_PASSWORD", default="")} if _email_user else {}),
            },
        },
    }
else:
    MAILERS = {
        "default": {
            "BACKEND": "django.core.mail.backends.console.EmailBackend",
        },
    }
