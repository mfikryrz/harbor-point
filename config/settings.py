import os
from pathlib import Path
import dj_database_url
from dotenv import load_dotenv
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env", override=False)
load_dotenv(BASE_DIR / ".env.local", override=False)
HOSTED = bool(os.getenv("VERCEL")) or os.getenv("O2C_ENV") == "production"
DEBUG = not HOSTED and os.getenv("DJANGO_DEBUG", "0") == "1"
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY") or ("" if HOSTED else "insecure-local-development-key")
if not SECRET_KEY:
    raise ImproperlyConfigured("Configure DJANGO_SECRET_KEY in the deployment environment.")
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]", "testserver"]
for variable in ("VERCEL_URL", "VERCEL_PROJECT_PRODUCTION_URL", "DJANGO_ALLOWED_HOSTS"):
    ALLOWED_HOSTS.extend(value.strip() for value in os.getenv(variable, "").split(",") if value.strip())
PUBLIC_ORIGIN = os.getenv("O2C_PUBLIC_ORIGIN", "").rstrip("/")
CSRF_TRUSTED_ORIGINS = ["https://" + host for host in ALLOWED_HOSTS if host.endswith(".vercel.app")]
if PUBLIC_ORIGIN:
    CSRF_TRUSTED_ORIGINS.append(PUBLIC_ORIGIN)
if HOSTED:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
INSTALLED_APPS = [
    "django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions",
    "django.contrib.messages", "django.contrib.staticfiles",
    "o2c.erp", "o2c.workflow", "o2c.ingest", "o2c.agent", "o2c.jobs", "o2c.console",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware", "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware", "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware", "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware", "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "APP_DIRS": True, "OPTIONS": {
    "context_processors": ["django.template.context_processors.request", "django.contrib.auth.context_processors.auth",
                           "django.contrib.messages.context_processors.messages"]}}]
DATABASES = {"default": dj_database_url.config(default="postgresql://harbor:harbor@localhost:5432/harbor", conn_max_age=0)}
DATABASES["default"]["DISABLE_SERVER_SIDE_CURSORS"] = True
if HOSTED and not os.getenv("DATABASE_URL"):
    raise ImproperlyConfigured("Configure the Neon DATABASE_URL in Vercel.")
TIME_ZONE = "UTC"
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
            "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"}}
LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/login/"
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
PRICE_AUTO_MAX_PERCENT = os.getenv("PRICE_AUTO_MAX_PERCENT", "10")
PRICE_AUTO_MAX_USD = os.getenv("PRICE_AUTO_MAX_USD", "25")
