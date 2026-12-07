"""Development settings."""
from .base import *  # noqa: F401, F403
from .base import INSTALLED_APPS, MIDDLEWARE, env

DEBUG = True

# Dev key – overridden by env if set
SECRET_KEY = env("SECRET_KEY", default="django-insecure-dev-only-change-me-in-prod")  # type: ignore[assignment]

ALLOWED_HOSTS = ["*"]  # type: ignore[assignment]

# Debug toolbar
INSTALLED_APPS += ["debug_toolbar", "silk"]  # type: ignore[operator]

MIDDLEWARE = [  # type: ignore[assignment]
    "debug_toolbar.middleware.DebugToolbarMiddleware",
    "silk.middleware.SilkyMiddleware",
] + MIDDLEWARE

INTERNAL_IPS = ["127.0.0.1"]

# Allow all CORS in dev
CORS_ALLOW_ALL_ORIGINS = True

# Faster password hashing in tests / dev
PASSWORD_HASHERS = [  # type: ignore[assignment]
    "django.contrib.auth.hashers.MD5PasswordHasher",  # dev only!
]

# Email to console
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

# django-silk query logging
SILKY_PYTHON_PROFILER = False  # flip to True for profiling a request
SILKY_AUTHENTICATION = False
SILKY_AUTHORISATION = False
