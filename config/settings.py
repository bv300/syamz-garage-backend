from datetime import timedelta
import os
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlparse

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def load_local_env(path):
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        os.environ.setdefault(name.strip(), value.strip().strip("\"'"))


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_list(name, default):
    value = os.environ.get(name)
    if value is None:
        return list(default)
    return [item.strip() for item in value.split(",") if item.strip()]


load_local_env(BASE_DIR / ".env")

DEBUG = env_bool("SYAMZ_DEBUG", default=False)
SECRET_KEY = os.environ["SYAMZ_DJANGO_SECRET_KEY"]
JWT_SIGNING_KEY = os.environ["SYAMZ_JWT_SIGNING_KEY"]

if len(SECRET_KEY) < 50 or len(set(SECRET_KEY)) < 5:
    raise ImproperlyConfigured("SYAMZ_DJANGO_SECRET_KEY must be a strong, unique secret.")
if len(JWT_SIGNING_KEY) < 64 or SECRET_KEY == JWT_SIGNING_KEY:
    raise ImproperlyConfigured("SYAMZ_JWT_SIGNING_KEY must be an independent secret of at least 64 characters.")

ALLOWED_HOSTS = env_list("SYAMZ_ALLOWED_HOSTS", ["localhost", "127.0.0.1"])
FRONTEND_ORIGINS = env_list("SYAMZ_FRONTEND_ORIGINS", ["http://127.0.0.1:5173", "http://localhost:5173"])
if not DEBUG and any(not os.environ.get(name, "").strip() for name in ("SYAMZ_ALLOWED_HOSTS", "SYAMZ_FRONTEND_ORIGINS")):
    raise ImproperlyConfigured("Production requires explicit SYAMZ_ALLOWED_HOSTS and SYAMZ_FRONTEND_ORIGINS.")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "corsheaders",
    "django_filters",
    "drf_spectacular",
    "axes",
    "django_otp",
    "django_otp.plugins.otp_static",
    "django_otp.plugins.otp_totp",
    "two_factor",
    "accounts",
    "workshop",
    "engagement",
    "crm",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django_otp.middleware.OTPMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "axes.middleware.AxesMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"
AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "two_factor:login"
LOGIN_REDIRECT_URL = "two_factor:profile"
LOGOUT_REDIRECT_URL = "two_factor:login"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

SYAMZ_DATABASE_URL = os.environ.get("SYAMZ_DATABASE_URL", "").strip()
if SYAMZ_DATABASE_URL:
    parsed_database = urlparse(SYAMZ_DATABASE_URL)
    if parsed_database.scheme in {"postgres", "postgresql"}:
        DATABASES = {
            "default": {
                "ENGINE": "django.db.backends.postgresql",
                "NAME": unquote(parsed_database.path.lstrip("/")),
                "USER": unquote(parsed_database.username or ""),
                "PASSWORD": unquote(parsed_database.password or ""),
                "HOST": parsed_database.hostname or "",
                "PORT": parsed_database.port or "",
                "CONN_MAX_AGE": 60,
                "CONN_HEALTH_CHECKS": True,
                "OPTIONS": dict(parse_qsl(parsed_database.query)),
            }
        }
    elif parsed_database.scheme == "sqlite":
        sqlite_name = unquote(parsed_database.path)
        if sqlite_name in {"/:memory:", ":memory:"}:
            sqlite_name = ":memory:"
        elif os.name == "nt" and sqlite_name.startswith("/") and len(sqlite_name) > 3 and sqlite_name[2] == ":":
            sqlite_name = sqlite_name[1:]
        elif os.name == "nt" and sqlite_name.startswith("//") and len(sqlite_name) > 4 and sqlite_name[3] == ":":
            sqlite_name = sqlite_name[2:]
        DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": sqlite_name}}
    else:
        raise ImproperlyConfigured("SYAMZ_DATABASE_URL must point to PostgreSQL or SQLite.")
elif DEBUG:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }
else:
    raise ImproperlyConfigured("Production requires a new project-specific SYAMZ_DATABASE_URL.")

SYAMZ_REDIS_URL = os.environ.get("SYAMZ_REDIS_URL", "").strip()
if SYAMZ_REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django_redis.cache.RedisCache",
            "LOCATION": SYAMZ_REDIS_URL,
            "OPTIONS": {"CLIENT_CLASS": "django_redis.client.DefaultClient"},
            "KEY_PREFIX": "syamz_garage",
        }
    }
elif DEBUG:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "syamz-garage-local",
        }
    }
else:
    raise ImproperlyConfigured("Production requires a shared Redis cache for throttling.")

AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",
    "django.contrib.auth.backends.ModelBackend",
]
AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = timedelta(minutes=15)
AXES_LOCKOUT_PARAMETERS = [["username", "ip_address"]]
AXES_RESET_ON_SUCCESS = True
AXES_HTTP_RESPONSE_CODE = 429

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en"
TIME_ZONE = "Asia/Dubai"
USE_I18N = True
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

CORS_ALLOWED_ORIGINS = FRONTEND_ORIGINS
CORS_ALLOW_CREDENTIALS = True
CSRF_TRUSTED_ORIGINS = FRONTEND_ORIGINS
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = False
CSRF_COOKIE_SECURE = not DEBUG
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SECURE = not DEBUG
SECURE_SSL_REDIRECT = env_bool("SYAMZ_SECURE_SSL_REDIRECT", default=not DEBUG)
SECURE_HSTS_SECONDS = 0 if DEBUG else 15_552_000
SECURE_HSTS_INCLUDE_SUBDOMAINS = not DEBUG
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
X_FRAME_OPTIONS = "DENY"
if env_bool("SYAMZ_TRUST_PROXY_SSL_HEADER", default=False):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

API_NUM_PROXIES = int(os.environ.get("SYAMZ_API_NUM_PROXIES", "0"))
if API_NUM_PROXIES < 0:
    raise ImproperlyConfigured("SYAMZ_API_NUM_PROXIES cannot be negative.")

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
        "rest_framework.throttling.ScopedRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": "120/min",
        "user": "1200/hour",
        "auth_login": "8/min",
        "registration": "5/hour",
        "booking": "20/hour",
        "public": "120/min",
        "estimates": "60/min",
        "billing": "30/min",
        "referrals": "20/hour",
        "support": "5/hour",
        "reports": "30/hour",
        "engagement_admin": "60/hour",
        "crm_write": "60/hour",
        "feedback": "10/hour",
        "profile": "30/min",
        "privacy_export": "1/day",
        "privacy_request": "3/day",
        "notifications": "120/min",
        "inventory": "60/hour",
    },
    "NUM_PROXIES": API_NUM_PROXIES,
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 25,
    "DEFAULT_FILTER_BACKENDS": ["django_filters.rest_framework.DjangoFilterBackend"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=5),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": False,
    "CHECK_REVOKE_TOKEN": True,
    "ALGORITHM": "HS512",
    "SIGNING_KEY": JWT_SIGNING_KEY,
    "ISSUER": "syamz-garage",
    "AUDIENCE": "syamz-garage-web",
    "AUTH_HEADER_TYPES": ("Bearer",),
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Syamz Garage API",
    "DESCRIPTION": "Versioned API for the independent Syamz Garage platform.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
}
