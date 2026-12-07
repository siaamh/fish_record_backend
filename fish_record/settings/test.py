"""Test settings – fast, in-memory friendly, no external services."""
from .base import *  # noqa: F401, F403
from .base import CELERY_TASK_ALWAYS_EAGER  # noqa: F401

DEBUG = False  # type: ignore[assignment]
SECRET_KEY = "test-secret-key-not-for-production"  # type: ignore[assignment]

DATABASES = {  # type: ignore[assignment]
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": "fish_record_test",
        "USER": "fish_record",
        "PASSWORD": "fish_record",
        "HOST": "localhost",
        "PORT": "5432",
        "CONN_MAX_AGE": 0,
    }
}

# Fast password hashing in tests
PASSWORD_HASHERS = [  # type: ignore[assignment]
    "django.contrib.auth.hashers.MD5PasswordHasher",
]

CELERY_TASK_ALWAYS_EAGER = True  # type: ignore[assignment]
CELERY_TASK_EAGER_PROPAGATES = True

# Disable throttling in tests
REST_FRAMEWORK = {  # type: ignore[assignment]
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_PAGINATION_CLASS": "apps.core.pagination.StandardPageNumberPagination",
    "PAGE_SIZE": 25,
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "EXCEPTION_HANDLER": "apps.core.exceptions.custom_exception_handler",
    # No throttling in tests
    "DEFAULT_THROTTLE_CLASSES": [],
    "DEFAULT_THROTTLE_RATES": {},
}

CACHES = {  # type: ignore[assignment]
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
    }
}

EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
