import os
import secrets
from pathlib import Path

from personalos import __version__

BASE_DIR = Path(__file__).resolve().parent.parent
PROFILE = os.getenv("PERSONALOS_PROFILE", "test")
PROFILES = {"test": ("本地开发副本", 8781), "local": ("本地部署版", 8780),
            "peer-test": ("测试同步站", 8783), "peer-local": ("本地同步演练站", 8782)}
PROFILE_LABEL, PORT = PROFILES[PROFILE]
RELEASE = __version__
DATA_ROOT = Path(os.getenv("PERSONALOS_DATA_ROOT") or
                 (Path(os.getenv("LOCALAPPDATA", Path.home())) / "PersonalOS" / "data")) / PROFILE
DATA_ROOT.mkdir(parents=True, exist_ok=True)
# launch.py records the original checkout even if the formal code is an archived tag.
TRADFI_PROJECT_DATA = (Path(source) if (source := os.getenv("PERSONALOS_CHECKOUT_ROOT")) else BASE_DIR) / "data"


def private_value(name):
    path = DATA_ROOT / name
    if not path.exists():
        candidate = path.with_name(name + "." + secrets.token_hex(6))
        candidate.write_text(secrets.token_urlsafe(48), encoding="ascii")
        try:
            os.link(candidate, path)
        except FileExistsError:
            pass
        finally:
            candidate.unlink()
    return path.read_text(encoding="ascii").strip()


SECRET_KEY = private_value("secret.key")
DEBUG = False
ALLOWED_HOSTS = ["127.0.0.1", "localhost", "[::1]"]
RECIPE_SYNC_WRITES = os.getenv("PERSONALOS_RECIPE_SYNC_WRITES", "1" if PROFILE == "peer-test" else "0") == "1"
HTTPS_HOST = os.getenv("PERSONALOS_HTTPS_HOST", "").strip()
if HTTPS_HOST and PROFILE == "peer-local":
    ALLOWED_HOSTS.append(HTTPS_HOST)
    CSRF_TRUSTED_ORIGINS = [f"https://{HTTPS_HOST}"]
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    WAGTAILADMIN_BASE_URL = f"https://{HTTPS_HOST}"
SESSION_COOKIE_NAME = "personalos_" + PROFILE + "_session"
SESSION_COOKIE_AGE = 8 * 60 * 60
CSRF_COOKIE_NAME = "personalos_" + PROFILE + "_csrf"
INSTALLED_APPS = [
    "portal", "wagtail.users", "wagtail.snippets", "wagtail.documents", "wagtail.images",
    "wagtail.search", "wagtail.admin", "wagtail", "modelcluster", "taggit",
    "django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions",
    "django.contrib.messages", "django.contrib.staticfiles",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware", "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware", "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware", "portal.access.OwnerSessionMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "personalos.urls"
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "APP_DIRS": True,
              "OPTIONS": {"context_processors": ["django.template.context_processors.request",
                         "django.contrib.auth.context_processors.auth", "django.contrib.messages.context_processors.messages",
                         "portal.public.navigation"]}}]
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": DATA_ROOT / "personalos.sqlite3",
                         "OPTIONS": {"timeout": 20, "transaction_mode": "IMMEDIATE"}}}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
TIME_ZONE = "Asia/Shanghai"
LANGUAGE_CODE = "zh-hans"
USE_I18N = USE_TZ = True
STATIC_URL = "/static/"
STATIC_ROOT = DATA_ROOT / "static" / RELEASE
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.ManifestStaticFilesStorage"},
}
MEDIA_ROOT = DATA_ROOT / "private-files"
FILE_UPLOAD_PERMISSIONS = 0o600
MAX_ASSET_BYTES = 32 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = MAX_ASSET_BYTES + 1024 * 1024
LOGIN_URL = "/admin/login/"
LOGIN_REDIRECT_URL = "/admin/"
WAGTAIL_SITE_NAME = "PersonalOS"
if not HTTPS_HOST or PROFILE != "peer-local":
    WAGTAILADMIN_BASE_URL = f"http://127.0.0.1:{PORT}"
WAGTAILADMIN_PERMITTED_LANGUAGES = [("zh-hans", "简体中文")]
WAGTAIL_ENABLE_UPDATE_CHECK = False
WAGTAIL_PASSWORD_RESET_ENABLED = False
