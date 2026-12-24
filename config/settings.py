"""
Réglages Django du projet YTMovie.

Tout ce qui est sensible ou propre à la machine (clé secrète, hôtes, dossier de
téléchargement, cookies) vient du fichier `.env` : voir `.env.example`.
"""

import sys
import tempfile
import warnings
from pathlib import Path

import environ
from django.core.exceptions import ImproperlyConfigured
from django.utils.csp import CSP

from core import hardware, platforms
from core.filenames import DestinationDirectory

from .admin_url import clean_admin_url

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env()
# Lit .env s'il existe ; les variables déjà définies dans l'environnement sont prioritaires.
environ.Env.read_env(BASE_DIR / ".env")


def _env_list(name: str, default: list[str]) -> list[str]:
    """Liste séparée par des virgules (comme `env.list`, dont le stub de types n'accepte pas de défaut)."""
    raw = env.str(name, default=",".join(default))
    return [item for item in raw.split(",") if item]


def _absolute(value: str) -> Path:
    """Chemin absolu ; un chemin relatif part de la racine du projet."""
    path = Path(value).expanduser()
    return path if path.is_absolute() else BASE_DIR / path


# --------------------------------------------------------------------------
# Sécurité
# --------------------------------------------------------------------------
# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = env.bool("DJANGO_DEBUG", default=False)

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = env.str("DJANGO_SECRET_KEY", default="")
def _is_cli_command() -> bool:
    """`python manage.py ytmovie` : la CLI, comme le lanceur `core/ytmovie.py` (qui positionne
    YTMOVIE_CLI lui-même, car sa ligne de commande est celle de la CLI)."""
    command = next((arg for arg in sys.argv[1:] if not arg.startswith("-")), None)
    return command == "ytmovie"


# La CLI n'a pas de serveur web : la clé secrète n'y sert qu'à masquer d'éventuels secrets dans les
# messages d'erreur. Elle n'est donc pas exigée, quel que soit le point d'entrée de la CLI.
CLI = env.bool("YTMOVIE_CLI", default=_is_cli_command())
if not SECRET_KEY and CLI:
    SECRET_KEY = "ytmovie-cli-sans-serveur-web"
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
    SECRET_KEY = "django-insecure-cle-de-developpement-a-ne-pas-utiliser-en-production"

ALLOWED_HOSTS = _env_list("DJANGO_ALLOWED_HOSTS", ["localhost", "127.0.0.1", "[::1]"])

# Origines autorisées pour les requêtes POST (CSRF) derrière un proxy ou en HTTPS,
# par exemple : https://ytmovie.example.org
CSRF_TRUSTED_ORIGINS = _env_list("DJANGO_CSRF_TRUSTED_ORIGINS", [])
# Le jeton CSRF est lu dans la page (balise meta), jamais depuis JavaScript via le cookie.
CSRF_COOKIE_HTTPONLY = True
CSRF_FAILURE_VIEW = "downloader.views.csrf_failure"

# --- Sessions et cookies ---
# Cookies nommés pour ce projet : sur « localhost », les cookies sont partagés entre tous les ports, et
# un autre projet Django (« sessionid », « csrftoken ») se déconnecterait mutuellement avec celui-ci.
SESSION_COOKIE_NAME = "ytmovie_session"
CSRF_COOKIE_NAME = "ytmovie_csrf"
SESSION_COOKIE_HTTPONLY = True  # jamais lisible depuis JavaScript
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 14 * 24 * 3600  # durée d'une session « rester connecté » (14 jours)
SESSION_EXPIRE_AT_BROWSER_CLOSE = False  # la case « rester connecté » de la page de connexion décide
# Derrière HTTPS (proxy inverse), mettre DJANGO_SECURE_COOKIES=True : les cookies ne voyagent plus en clair.
# Par défaut non, pour que la connexion fonctionne aussi en HTTP sur un réseau local de confiance.
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = env.bool("DJANGO_SECURE_COOKIES", default=False)
SECURE_REFERRER_POLICY = "same-origin"


# --------------------------------------------------------------------------
# YTMovie
# --------------------------------------------------------------------------
# Dossier des vidéos et sous-titres. Même règle que la CLI : YTMOVIE_DIR, sinon
# le dossier par défaut du système (core.filenames.DestinationDirectory.default).
_download_dir = env.str("YTMOVIE_DIR", default="").strip()
YTMOVIE_DIR = _absolute(_download_dir) if _download_dir else DestinationDirectory.default().path

# Cookies pour la vérification anti-robot de YouTube et les vidéos Facebook réservées aux comptes
# connectés (au choix, jamais les deux).
# Ces valeurs ne sont jamais affichées dans l'interface ni renvoyées par l'API.
_cookies_file = env.str("YTMOVIE_COOKIES_FILE", default="").strip()
YTMOVIE_COOKIES_FILE = _absolute(_cookies_file) if _cookies_file else None
YTMOVIE_COOKIES_FROM_BROWSER = env.str("YTMOVIE_COOKIES_FROM_BROWSER", default="").strip()

# --- Gestion des cookies YouTube (page « Cookies » de l'interface) ---
# `manage.py test` : jamais de lecture des vrais navigateurs ni de fichiers dans data/.
TESTING = len(sys.argv) > 1 and sys.argv[1] == "test"
# Dossier privé du serveur : cookies importés (chiffrés) et clé de chiffrement. Jamais dans Git.
_data_dir = env.str("YTMOVIE_DATA_DIR", default="").strip()
YTMOVIE_DATA_DIR = (
    Path(tempfile.mkdtemp(prefix="ytmovie-test-data-"))
    if TESTING
    else (_absolute(_data_dir) if _data_dir else BASE_DIR / "data")
)
# Clé de chiffrement des cookies importés (base64 URL-safe de 32 octets). Sans elle, une clé est
# créée dans YTMOVIE_DATA_DIR/cookies.key. Générer : python -c "import secrets,base64;print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"
YTMOVIE_COOKIES_KEY = env.str("YTMOVIE_COOKIES_KEY", default="").strip()
# Exécution locale ou distante : « auto » (détection), « local » ou « remote ».
# En local, les navigateurs de la machine sont détectés et utilisables automatiquement.
YTMOVIE_MODE = env.str("YTMOVIE_MODE", default="remote" if TESTING else "auto").strip().lower()
YTMOVIE_COOKIES_MAX_BYTES = env.int("YTMOVIE_COOKIES_MAX_BYTES", default=512 * 1024)
# Durée de validité d'un jeton d'import (extension ou agent), en jours.
YTMOVIE_AGENT_TOKEN_DAYS = max(1, env.int("YTMOVIE_AGENT_TOKEN_DAYS", default=30))
# Par défaut, importer des cookies exige HTTPS ou un accès depuis le serveur lui-même :
# des cookies de session transitent. « True » accepte le HTTP en clair (réseau local de confiance).
YTMOVIE_ALLOW_INSECURE_COOKIES = env.bool("YTMOVIE_ALLOW_INSECURE_COOKIES", default=False)

# Adresse de l'administration (un seul endroit à modifier : DJANGO_ADMIN_URL dans .env).
ADMIN_URL = clean_admin_url(env.str("DJANGO_ADMIN_URL", default=""))

# Authentification de la page Cookies : l'administration Django existante (compte « staff »
# avec la permission « manage_cookies » ; un superutilisateur l'a d'office).
# Comptes : inscription ouverte (YTMOVIE_ALLOW_SIGNUP=False la ferme : les comptes se créent alors avec
# « manage.py createsuperuser » ou dans l'administration), limites contre les essais répétés.
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "downloader:index"
LOGOUT_REDIRECT_URL = "accounts:login"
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


# Fragments HLS/DASH téléchargés en parallèle, par téléchargement (1 = un seul à la fois).
YTMOVIE_FRAGMENT_THREADS = _auto_int(
    "YTMOVIE_FRAGMENT_THREADS", hardware.fragment_threads(YTMOVIE_RESOURCES, YTMOVIE_MAX_CONCURRENT_DOWNLOADS)
)
# Fils FFmpeg d'une conversion H.264 ; None = calculé à chaque conversion d'après les tâches actives.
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
    # Sert les fichiers statiques même avec DJANGO_DEBUG=False (sans serveur web dédié).
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Refus par défaut : toute page exige un compte connecté, sauf celles marquées `login_not_required`
    # (connexion, inscription, réinitialisation, et l'API JSON qui répond elle-même 401).
    "django.contrib.auth.middleware.LoginRequiredMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    # En dernier : remplace la page 404 technique quand DEBUG=True (voir config/errors.py).
    "config.errors.DebugNotFoundMiddleware",
]

# API (Django REST Framework). Refus par défaut : toute nouvelle vue exige un compte connecté.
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
        # Les téléchargements écrivent leur progression depuis des threads :
        # on laisse SQLite patienter plutôt que d'échouer sur un verrou.
        "OPTIONS": {"timeout": 20, "transaction_mode": "IMMEDIATE"},
        # Base de test dans un fichier (et non en mémoire partagée) : les tests
        # lancent de vrais threads de téléchargement.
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


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/6.1/howto/static-files/

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
try:  # WhiteNoise signale un avertissement si le dossier n'existe pas encore
    STATIC_ROOT.mkdir(exist_ok=True)
except OSError:
    pass
# Sans « collectstatic », WhiteNoise sert directement les fichiers des applications.
WHITENOISE_USE_FINDERS = True

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# Content Security Policy : seules nos propres ressources et les miniatures des plateformes
# prises en charge (liste dans core/platforms.py : YouTube, Facebook).
_PLATFORM_IMAGES = [f"https://*.{domain}" for domain in platforms.thumbnail_domains()]
SECURE_CSP = {
    "default-src": [CSP.SELF],
    "script-src": [CSP.SELF],
    "style-src": [CSP.SELF],
    "img-src": [CSP.SELF, "data:", *_PLATFORM_IMAGES],
    "font-src": [CSP.SELF],
    "connect-src": [CSP.SELF],
    "base-uri": [CSP.SELF],
    "form-action": [CSP.SELF],
    "frame-ancestors": [CSP.NONE],
    "object-src": [CSP.NONE],
}


# Email
# https://docs.djangoproject.com/en/6.1/topics/email/#topic-email-configuration

# Réinitialisation du mot de passe : sans YTMOVIE_EMAIL_HOST, le message (avec son lien) s'affiche dans la
# console du serveur ; avec, il part par SMTP (voir .env.example).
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
