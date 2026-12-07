"""Celery application entry point."""
import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "fish_record.settings.dev")

app = Celery("fish_record")

# Read config from Django settings, namespace CELERY_
app.config_from_object("django.conf:settings", namespace="CELERY")

# Auto-discover tasks from installed apps
app.autodiscover_tasks()


@app.task(bind=True, ignore_result=True)
def debug_task(self):  # type: ignore[no-untyped-def]
    print(f"Request: {self.request!r}")  # noqa: T201
