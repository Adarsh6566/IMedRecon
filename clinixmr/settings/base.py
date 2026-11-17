"""Settings shared by every environment. Secrets and environment-specific values come ONLY from environment variables; there are no defaults for secrets.

Variables (see docs/platform/P1_SETUP.md):
  DJANGO_SECRET_KEY              required
  CLINIXMR_ALLOWED_HOSTS         comma separated (dev defaults to localhost)
  CLINIXMR_CSRF_TRUSTED_ORIGINS  comma separated origins, e.g. https://app.example.org
  CLINIXMR_DB_NAME / _USER / _PASSWORD / _HOST / _PORT / _SSLMODE   PostgreSQL
"""
import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent.parent


def _secret_from_file(name):
    """`NAME_FILE=/run/secrets/x` reads the value from a file (container and secret-manager mounts), so the secret is not in the process environment of every child, in `docker inspect`
    or in a crash dump of the environment. A file must be a regular, non-empty file; on POSIX it must not be readable by group or others. Setting both NAME and NAME_FILE is refused."""
    path = os.environ.get(name + "_FILE")
    if not path:
        return None
    if os.environ.get(name):
        raise ImproperlyConfigured("set either %s or %s_FILE, not both" % (name, name))
    try:
        st = os.stat(path)
        if not os.path.isfile(path):
            raise ImproperlyConfigured("%s_FILE must name a regular file" % name)
        if os.name == "posix" and st.st_mode & 0o077:
            raise ImproperlyConfigured("%s_FILE must not be readable by group or others (mode 0600 or 0400)" % name)
        with open(path, encoding="utf-8") as fh:
            value = fh.read().strip()
    except OSError:
        raise ImproperlyConfigured("%s_FILE cannot be read" % name)
    if not value:
        raise ImproperlyConfigured("%s_FILE is empty" % name)
    return value


def env(name, default=None, required=False):
    value = _secret_from_file(name) or os.environ.get(name, default)
    if required and not value:
        raise ImproperlyConfigured("environment variable %s is required" % name)
    return value


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def env_list(name, default=""):
    return [x.strip() for x in os.environ.get(name, default).split(",") if x.strip()]


SECRET_KEY = env("DJANGO_SECRET_KEY", required=True)
DEBUG = False
ALLOWED_HOSTS = env_list("CLINIXMR_ALLOWED_HOSTS")
CSRF_TRUSTED_ORIGINS = env_list("CLINIXMR_CSRF_TRUSTED_ORIGINS")

INSTALLED_APPS = [                       # no admin site, no messages framework, no media handling
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.staticfiles",
    "clinixmr.audit",
    "clinixmr.accounts",
    "clinixmr.cases",
    "clinixmr.documents",
    "clinixmr.processing",
    "clinixmr.clinical",
    "clinixmr.web",
]

MIDDLEWARE = [
    "clinixmr.web.logs.RequestLogMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "clinixmr.web.middleware.RequestSizeLimitMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "clinixmr.web.middleware.SessionLifetimeMiddleware",
    "clinixmr.web.middleware.PrivateByDefaultMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "clinixmr.web.middleware.SecurityHeadersMiddleware",
]

ROOT_URLCONF = "clinixmr.urls"
WSGI_APPLICATION = "clinixmr.wsgi.application"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": ["django.template.context_processors.request", "django.contrib.auth.context_processors.auth", "clinixmr.web.context.shell"]},
}]

AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = ["clinixmr.accounts.backends.PasswordBackend"]
PASSWORD_HASHERS = ["django.contrib.auth.hashers.ScryptPasswordHasher", "django.contrib.auth.hashers.PBKDF2PasswordHasher"]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/login/"

# sessions: in the database, random ids, HttpOnly, SameSite=Lax; 30 minutes idle (sliding), 12 hours absolute (SessionLifetimeMiddleware)
SESSION_ENGINE = "django.contrib.sessions.backends.db"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 30 * 60
SESSION_SAVE_EVERY_REQUEST = True
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_ABSOLUTE_SECONDS = 12 * 3600
CSRF_USE_SESSIONS = True                 # the token lives in the session, not in a readable cookie
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = True

# lockout with exponential back-off after repeated failures (accounts.services)
LOCKOUT_THRESHOLD = 5
LOCKOUT_BASE_SECONDS = 30
LOCKOUT_MAX_SECONDS = 15 * 60

SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
CONTENT_SECURITY_POLICY = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; "
                           "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
PERMISSIONS_POLICY = "camera=(), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=()"
DATA_UPLOAD_MAX_MEMORY_SIZE = 1 << 20
DATA_UPLOAD_MAX_NUMBER_FIELDS = 200

# there is deliberately no MEDIA_ROOT / MEDIA_URL: uploaded clinical files are never served by Django's static or media machinery.
# They live under PRIVATE_STORAGE_ROOT, a directory outside the code and static trees, reachable only through authorised views (clinixmr.documents).
PRIVATE_STORAGE_ROOT = env("CLINIXMR_STORAGE_ROOT") or str(BASE_DIR / "private_storage")
# Scratch space for staged copies of uploads (worker). Default: inside the storage root; a worker with a read-only storage mount points this at a tmpfs.
WORK_ROOT = env("CLINIXMR_WORK_ROOT") or None
FILE_UPLOAD_HANDLERS = ["django.core.files.uploadhandler.TemporaryFileUploadHandler"]          # stream to disk, never hold a file in memory
FILE_UPLOAD_TEMP_DIR = str(Path(PRIVATE_STORAGE_ROOT) / "incoming")                              # request temp files stay inside the private area, not in the shared system temp
FILE_UPLOAD_PERMISSIONS = 0o600
FILE_UPLOAD_DIRECTORY_PERMISSIONS = 0o700
MAX_FORM_REQUEST_BYTES = 1 << 20                  # any POST that is not an upload
MAX_UPLOAD_REQUEST_BYTES = (100 << 20) + (1 << 20)  # largest permitted file plus multipart overhead (per-type caps are in clinixmr.documents.validation)
DOCUMENT_QUOTA_BYTES_PER_CASE = 2 << 30
DOCUMENT_MAX_FILES_PER_CASE = 500
# second factor: TOTP (accounts.totp). MFA_REQUIRED makes it mandatory for every account (production requires it). The TOTP secret is encrypted at rest with
# CLINIXMR_FIELD_KEYS (comma separated urlsafe-base64 keys of at least 32 bytes, newest first, for rotation); without keys, development derives one from SECRET_KEY.
MFA_REQUIRED = env_bool("CLINIXMR_MFA_REQUIRED", False)
FIELD_ENCRYPTION_KEYS = [x.strip() for x in (env("CLINIXMR_FIELD_KEYS", "") or "").split(",") if x.strip()]
ALLOW_DERIVED_FIELD_KEY = True
MFA_PENDING_SECONDS = 300
MFA_MAX_TRIES = 5
MFA_FRESH_SECONDS = 600

# the reader of an uploaded file runs in a restricted child process ("process"); "none" reads in the worker itself and is refused in production (settings.prod)
WORKER_ISOLATION = env("CLINIXMR_WORKER_ISOLATION", "process")
# Kernel-enforced filesystem boundary for the decoder child (Linux Landlock): "off", "auto" (apply when the kernel allows it, otherwise run and report the gap) or "required" (never
# start a decoder without it; the worker refuses to start). Production requires "required".
FS_ISOLATION = env("CLINIXMR_FS_ISOLATION", "auto")
if FS_ISOLATION not in ("off", "auto", "required"):
    raise ImproperlyConfigured("CLINIXMR_FS_ISOLATION must be off, auto or required")
# Speech recognition is EXPERIMENTAL and off by default: "off" never opens a recording (an explicit `asr_disabled` result), "experimental" runs the I-4 validated configuration (voice-activity
# gate, per-case medication prompt, provenance) and marks everything derived from speech as needing human review. It was validated on synthetic audio only (docs/benchmark/I-4_asr_validation.md).
ASR_MODE = env("CLINIXMR_ASR_MODE", "off")
if ASR_MODE not in ("off", "experimental"):
    raise ImproperlyConfigured("CLINIXMR_ASR_MODE must be off or experimental")
ASR_MAX_AUDIO_SECONDS = int(env("CLINIXMR_ASR_MAX_SECONDS", "900"))              # longer recordings are refused (audio_too_long) before the model is loaded; the worker also bounds time and memory per job
if ASR_MAX_AUDIO_SECONDS < 1:
    raise ImproperlyConfigured("CLINIXMR_ASR_MAX_SECONDS must be at least 1")
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LANGUAGE_CODE = "en"
TIME_ZONE = "UTC"
USE_TZ = True

# Logging: request bodies and file contents are never logged; our own log lines carry ids only. CLINIXMR_LOG_FORMAT=json (the container default) writes one JSON object per line.
LOG_FORMAT = env("CLINIXMR_LOG_FORMAT", "plain")
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"request_id": {"()": "clinixmr.web.logs.RequestIdFilter"}},
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s [%(request_id)s] %(message)s"}, "json": {"()": "clinixmr.web.logs.JsonFormatter"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "json" if LOG_FORMAT == "json" else "plain", "filters": ["request_id"]}},
    "root": {"handlers": ["console"], "level": env("CLINIXMR_LOG_LEVEL", "INFO")},
    "loggers": {"django.db.backends": {"level": "WARNING"}},
}


def postgres_from_env():
    return {"ENGINE": "django.db.backends.postgresql", "NAME": env("CLINIXMR_DB_NAME", required=True), "USER": env("CLINIXMR_DB_USER", required=True),
            "PASSWORD": env("CLINIXMR_DB_PASSWORD", required=True), "HOST": env("CLINIXMR_DB_HOST", "localhost"), "PORT": env("CLINIXMR_DB_PORT", "5432"),
            "CONN_MAX_AGE": 60, "OPTIONS": {"sslmode": env("CLINIXMR_DB_SSLMODE", "require")}}
