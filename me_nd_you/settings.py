
"""
Django settings for me_nd_you project.
"""

import mimetypes
import sys
from email.utils import formataddr
from pathlib import Path
import dj_database_url
from cryptography.fernet import Fernet
from decouple import config
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

# Security and environment settings
SECRET_KEY = config("SECRET_KEY")
DEBUG = config("DEBUG", default=False, cast=bool)

# Use .env locally and environment variables on Render.
ALLOWED_HOSTS = [
    host.strip()
    for host in config("ALLOWED_HOSTS", default="").split(",")
    if host.strip()
]

# Render sets this automatically to the service's public hostname.
RENDER_EXTERNAL_HOSTNAME = config("RENDER_EXTERNAL_HOSTNAME", default="")
if RENDER_EXTERNAL_HOSTNAME and RENDER_EXTERNAL_HOSTNAME not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)

# HTTPS: Render terminates TLS at its proxy and forwards plain HTTP, marking
# the original scheme in X-Forwarded-Proto. Only enforced outside DEBUG.
CSRF_TRUSTED_ORIGINS = [
    f"https://{host}" for host in ALLOWED_HOSTS if host not in ("localhost", "127.0.0.1")
]
# The site's own address, for links in emails sent outside a request (the
# purge). Production: https:// + the first allowed host.
# Short messages ("Your password is changed") wait in the session, not in a
# cookie of their own: the privacy notice says there are two cookies.
MESSAGE_STORAGE = "django.contrib.messages.storage.session.SessionStorage"
SITE_URL = CSRF_TRUSTED_ORIGINS[0] if CSRF_TRUSTED_ORIGINS else "http://127.0.0.1:8000"
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    # Start short; raise towards 31536000 once HTTPS is confirmed working.
    SECURE_HSTS_SECONDS = config("SECURE_HSTS_SECONDS", default=3600, cast=int)
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True

# The HSTS preload list only accepts registrable domains the owner controls,
# so preloading can't apply to an *.onrender.com subdomain.
SILENCED_SYSTEM_CHECKS = ["security.W021"]

# Content-Security-Policy (me_nd_you.security_headers): sent as Report-Only
# until this is set to True in the environment.
CONTENT_SECURITY_POLICY_ENFORCE = config("CONTENT_SECURITY_POLICY_ENFORCE", default=False, cast=bool)

# Application definition
INSTALLED_APPS = [
    # First, so `runserver` is Daphne's ASGI server and serves WebSockets
    # locally, as production does.
    "daphne",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "accounts",
    "couples",
    "game",
    "play",
    "chat",
    "notifications",
    "insights",
    "rest_framework",
    "channels",
    "anymail",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "me_nd_you.security_headers.SecurityHeadersMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "accounts.middleware.ConsentRequiredMiddleware",
    "accounts.middleware.HourlyPurgeMiddleware",
    "insights.middleware.UsageCountingMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# Email-and-password accounts (accounts.User). Must stay set before any
# production database is created; changing it later is very hard.
AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "/accounts/login/"
LOGIN_REDIRECT_URL = "/space/"
LOGOUT_REDIRECT_URL = "/"

ROOT_URLCONF = "me_nd_you.urls"

# Set to something hard to guess in production, e.g. "backstage-7f3k/".
ADMIN_URL = config("ADMIN_URL", default="admin/")

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "couples.context_processors.space",
                "notifications.context_processors.unread",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "accounts.context_processors.email_delivery",
                "accounts.context_processors.database_reset_notice",
                "accounts.context_processors.time_zone_capture",
                "accounts.context_processors.trail",
            ],
        },
    },
]

ASGI_APPLICATION = "me_nd_you.asgi.application"

# Database: PostgreSQL when DATABASE_URL is set (production), otherwise a
# local SQLite file for development. A deploy check warns if production
# would fall back to SQLite.
DATABASE_URL = config("DATABASE_URL", default="")
if DATABASE_URL:
    DATABASES = {
        "default": dj_database_url.parse(
            DATABASE_URL,
            # Connections are kept in a pool (below), so none is kept per
            # thread as well: Channels runs database work in threads of its own.
            conn_max_age=0,
            conn_health_checks=True,
        )
    }
    # A pool of open connections (owner, 2026-12-24). Opening one costs the
    # server more than most of the queries it then runs, and it used to
    # happen for every page and every chat message. None is kept open while
    # nobody is here, so the database can still go to sleep. Each is checked
    # before use, since a sleeping database drops them. 0 turns the pool off.
    DATABASE_POOL = config("DATABASE_POOL", default=8, cast=int)
    if DATABASE_POOL and DATABASES["default"]["ENGINE"].endswith("postgresql"):
        DATABASES["default"].setdefault("OPTIONS", {})["pool"] = {
            "min_size": 0, "max_size": DATABASE_POOL, "max_idle": 120, "timeout": 20,
        }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]

# Internationalization
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

# Static files
mimetypes.add_type("application/manifest+json", ".webmanifest", True)

STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

# Hashed, compressed static files in production. The test runner renders pages
# without running collectstatic first, so it uses plain storage instead.
TESTING = sys.argv[1:2] == ["test"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if TESTING
            else "whitenoise.storage.CompressedManifestStaticFilesStorage"
        )
    },
}

# Test runner only: a fast password hasher. Real hashing (PBKDF2) is slow on
# purpose, about half a second per password, and the suite creates hundreds of
# test users. Never active outside `manage.py test`; a test checks that.
# Gives users created by tests the current consents (accounts.testing).
TEST_RUNNER = "accounts.testing.ConsentingTestRunner"
if TESTING:
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# Default primary key
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# "Your turn" alerts for Who Knows Who Best: on (owner, 2026-12-24; v1 was
# to have none, 2026-12-11, WHO_KNOWS_PLAN §7). WHO_KNOWS_ALERTS=0 stops them.
WHO_KNOWS_ALERTS = config("WHO_KNOWS_ALERTS", default=True, cast=bool)

# The most that photos on wins and thank-yous may take up in the database
# (play.photos), whose free plan holds 1 GB in all. 0 turns new photos off.
PHOTOS_TOTAL_MB = config("PHOTOS_TOTAL_MB", default=300, cast=int)

# Daily Question depth (owner, 2026-12-01; play.daily): depth 2 unlocks after
# this many days both answered at depth 1, depth 3 after this many more at 2.
DAILY_DEPTH_UNLOCK = (10, 10)

# The Daily Question's hourly job also runs from app traffic, in the
# background, as a backup to the GitHub trigger (owner, 2026-12-02). The
# test runner turns it off so tests don't start background jobs; its own
# tests turn it on.
DAILY_JOB_ON_TRAFFIC = config("DAILY_JOB_ON_TRAFFIC", default=True, cast=bool)
# Emergency off switch for explicit questions (owner, 2026-12-04): set
# EXPLICIT_QUESTIONS_OFF=1 in Render's environment to hide every explicit
# question everywhere at once, whatever anyone's switch says, without a
# rollback (play.comfort.explicit_on; games in progress drop theirs the next
# time they're opened or played). The first thing to use if anything looks
# wrong. Not set by default.
EXPLICIT_QUESTIONS_OFF = config("EXPLICIT_QUESTIONS_OFF", default=False, cast=bool)

# Render serves every request through Cloudflare, which says who is asking
# (accounts.limits). Render sets RENDER itself; nowhere else is it believed.
BEHIND_CLOUDFLARE = config("RENDER", default=False, cast=bool)

TRUSTED_PROXY_COUNT = config("TRUSTED_PROXY_COUNT", default=None, cast=lambda v: int(v) if v else None)

# Django REST Framework: JSON only; the browsable HTML API is for development.
REST_FRAMEWORK = {
    # Sessions only (no HTTP Basic). Session auth enforces CSRF for signed-in
    # users on unsafe methods.
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"]
    + (["rest_framework.renderers.BrowsableAPIRenderer"] if DEBUG else []),
    # Per-client limits on everything that takes a secret word, to slow down
    # guessing other couples' secrets and spamming custom questions.
    "DEFAULT_THROTTLE_RATES": {
        "space_custom_questions": "10/min",
        # Phones on one network often share an address, so these leave room
        # for a room full of people; accounts.limits has the other limits.
        "account_login": "20/min",
        "account_register": "20/min",
        # Everyone together, on the pages that hash a password.
        "password_pages": "60/min",
        "account_profile": "20/min",
        "account_data_export": "3/hour",
        # These send mail (provider quota), so they are tighter.
        "account_verify_email": "5/min",
        "account_password_reset": "5/min",
        "space_action": "30/min",
        "space_mode": "30/min",
        "space_daily": "30/min",
        "invite_link": "60/min",
        # Guesses on a shared link's page, and making links (play.link_views).
        "shared_guess": "30/min",
        "share_link": "20/min",
        # The daily purge trigger; one shared bucket until TRUSTED_PROXY_COUNT is set.
        "purge_trigger": "5/min",
        # The Daily Question's hourly job (same token as the purge).
        "daily_trigger": "5/min",
    },
    # How many proxies in front of the app append to X-Forwarded-For. Rate
    # limits identify clients by the address the last trusted proxy added;
    # anything earlier in the header is client-supplied and can be faked.
    # 0 (the default) ignores the header and uses the connecting address,
    # which can't be faked but, behind a proxy, puts every visitor in one
    # bucket. Set TRUSTED_PROXY_COUNT once the deployment's proxy chain is
    # verified (a deploy check warns while it is unset).
    "NUM_PROXIES": TRUSTED_PROXY_COUNT or 0,
}

# Email. EMAIL_PROVIDER picks one of django-anymail's HTTPS API backends, or
# "gmail": the owner's own Gmail, through their Apps Script at EMAIL_SCRIPT_URL
# (accounts.gmail_backend). EMAIL_API_KEY is that provider's key. There is
# deliberately no SMTP option: Render's free tier blocks outgoing SMTP.
# Locally, mail is printed to the console; production fails closed when no
# provider is configured.
EMAIL_PROVIDERS = {
    # name: (backend, the ANYMAIL setting that holds its key)
    "brevo": ("anymail.backends.brevo.EmailBackend", "BREVO_API_KEY"),
    "resend": ("anymail.backends.resend.EmailBackend", "RESEND_API_KEY"),
    "postmark": ("anymail.backends.postmark.EmailBackend", "POSTMARK_SERVER_TOKEN"),
}
EMAIL_PROVIDER = config("EMAIL_PROVIDER", default="").strip().lower()
EMAIL_API_KEY = config("EMAIL_API_KEY", default="")
EMAIL_SCRIPT_URL = config("EMAIL_SCRIPT_URL", default="").strip()
EMAIL_ENABLED = bool(EMAIL_PROVIDER) or DEBUG or TESTING
if not EMAIL_PROVIDER:
    if DEBUG:
        EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
    elif TESTING:
        EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    else:
        EMAIL_BACKEND = "accounts.email_backend.DisabledEmailBackend"
    ANYMAIL = {}
elif EMAIL_PROVIDER == "gmail":
    EMAIL_BACKEND = "accounts.gmail_backend.EmailBackend"
    ANYMAIL = {}
elif EMAIL_PROVIDER in EMAIL_PROVIDERS:
    EMAIL_BACKEND, _key_setting = EMAIL_PROVIDERS[EMAIL_PROVIDER]
    ANYMAIL = {_key_setting: EMAIL_API_KEY}
else:
    raise ImproperlyConfigured(
        f"EMAIL_PROVIDER must be one of {', '.join(sorted([*EMAIL_PROVIDERS, 'gmail']))}, or unset for the console."
    )
DEFAULT_FROM_EMAIL_ADDRESS = config("DEFAULT_FROM_EMAIL", default="")
DEFAULT_FROM_EMAIL = formataddr(("Me & You", DEFAULT_FROM_EMAIL_ADDRESS or "no-reply@localhost"))
# Shown on the privacy policy and terms as the address for privacy requests.
PRIVACY_CONTACT_EMAIL = config("PRIVACY_CONTACT_EMAIL", default="")
# Push notifications (notifications.push). Generate a pair once with
# `python manage.py generate_vapid_keys` and set both in the environment;
# without them push is off and everything else works. Keep the private key
# secret, and keep it stable: changing it unsubscribes every device. The
# subject is a contact URL push services may use about problems.
VAPID_PUBLIC_KEY = config("VAPID_PUBLIC_KEY", default="")
VAPID_PRIVATE_KEY = config("VAPID_PRIVATE_KEY", default="")
VAPID_SUBJECT = config(
    "VAPID_SUBJECT",
    default=f"mailto:{PRIVACY_CONTACT_EMAIL}" if PRIVACY_CONTACT_EMAIL else "https://me-nd-you.onrender.com",
)
# The daily purge trigger (accounts.views.purge_trigger): a scheduled GitHub
# Actions job POSTs to /internal/purge/ with this as a bearer token. Unset or
# shorter than 32 characters, the trigger is disabled (deploy check W005/W006).
PURGE_TOKEN = config("PURGE_TOKEN", default="")
# The version of the privacy notice and terms that sign-up consents refer to.
# Change it when the policy changes so everyone is asked to agree again. A
# version containing "draft" marks the pages as under review.
POLICY_VERSION = "beta-2026-12-26-1"
# Said on the re-consent screen when the version changes (2026-12-24, draft for the owner; the first
# half is his approved wording of 13 December). Re-date both to the day it ships.
POLICY_WHATS_NEW = (
    "links you can send from a game, which let anyone who has one try a question of ours or, only if you choose to share it, "
    "see a drawing you made, for 30 days. If you last agreed before 26 December, also: a short version at the top of the privacy notice, terms of use, emails to reset a forgotten password (once "
    "switched on, sent from our Gmail, by Google), a line on our two cookies, chat messages that are end-to-end encrypted, so that only the two of "
    "you can open them, and a note of which screens and buttons you use, under a code and never what you write, so we can fix "
    "problems. If you last agreed before 24 December, also: a new game, Who Knows Who Best, which can use your saved Daily answers only if you turn that on, hearts you can "
    "put on a guess in the last round of both guessing games, three games that keep what you write or draw until the game ends "
    "(Same Wavelength, Two Truths and a Lie, and the drawing game), Moments for wins, thank-yous, photos and dates, three quick "
    "picks that anyone with your invitation link can guess, and telling us privately what you like to talk about"
)
# The database plan's size (Neon's free plan), for the admin site's Health page.
# Times there, until the owner's own zone is known.
OWNER_TIME_ZONE = config("OWNER_TIME_ZONE", default="Africa/Lagos")
DATABASE_LIMIT_MB = config("DATABASE_LIMIT_MB", default=1024, cast=int)
# Temporary beta notice shown after replacing the PostgreSQL database. Set to
# false after users have had time to create accounts on the new database.
DATABASE_RESET_NOTICE = config("DATABASE_RESET_NOTICE", default=True, cast=bool)
# Chat message text is encrypted at rest (chat.crypto). CHAT_ENCRYPTION_KEYS
# is one or more Fernet keys separated by commas: the first encrypts, all
# decrypt (see `manage.py rotate_chat_keys`). It comes only from the
# environment, never from the repository or SECRET_KEY. Losing every key
# permanently loses every chat message: keep a copy outside Render.
CHAT_ENCRYPTION_KEYS = [
    key.strip() for key in config("CHAT_ENCRYPTION_KEYS", default="").split(",") if key.strip()
]
for _chat_key in CHAT_ENCRYPTION_KEYS:
    try:
        Fernet(_chat_key)
    except (ValueError, TypeError):
        # Never echo the value: it may be a real key with a typo.
        raise ImproperlyConfigured("CHAT_ENCRYPTION_KEYS contains a value that isn't a valid Fernet key.") from None
if not CHAT_ENCRYPTION_KEYS and not DEBUG:
    raise ImproperlyConfigured(
        "CHAT_ENCRYPTION_KEYS must be set in production (see docs/DEPLOYMENT.md)."
    )

# How long verification links work, in seconds.
EMAIL_VERIFICATION_TIMEOUT = 3 * 24 * 60 * 60
PASSWORD_RESET_TIMEOUT = 60 * 60

# Django Channels
CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels.layers.InMemoryChannelLayer",
    }
}

# Logging
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "INFO",
    },
}


# -------------------------------------------------------------------
# Previous production overrides — intentionally disabled.
#
# These settings were overriding the .env values and preventing
# local access. Render should provide DEBUG and ALLOWED_HOSTS as
# environment variables through its dashboard or render.yaml.
# -------------------------------------------------------------------

# DEBUG = False
# ALLOWED_HOSTS = ["me-nd-you.onrender.com"]

# The middleware list is defined once above, so the old replacement
# block is intentionally disabled.
#
# MIDDLEWARE = [
#     "whitenoise.middleware.WhiteNoiseMiddleware",
#     "django.middleware.security.SecurityMiddleware",
#     "django.contrib.sessions.middleware.SessionMiddleware",
#     "django.middleware.common.CommonMiddleware",
#     "django.middleware.csrf.CsrfViewMiddleware",
#     "django.contrib.auth.middleware.AuthenticationMiddleware",
#     "django.contrib.messages.middleware.MessageMiddleware",
#     "django.middleware.clickjacking.XFrameOptionsMiddleware",
# ]

# STATIC_ROOT = os.path.join(BASE_DIR, "staticfiles")
# STATICFILES_STORAGE = "whitenoise.storage.CompressedManifestStaticFilesStorage"
