import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = "skiltrix-assessment-sandbox-key"
DEBUG = True
ALLOWED_HOSTS = ["*"]

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "posts",
]

MIDDLEWARE = [
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "config.urls"
# Database connected to CodeLab SQL Engine (Project-Local Database)
_configured_db = os.environ.get('CODELAB_DJANGO_DATABASE', 'default_db')
# Database connected to CodeLab SQL Engine (Project-Local Database)
_configured_db = os.environ.get('CODELAB_DJANGO_DATABASE', 'default_db')
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'databases' / f'{_configured_db}.sqlite3',
    }
}
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
