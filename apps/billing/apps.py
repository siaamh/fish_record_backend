from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class BillingConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.billing"
    verbose_name = _("বিলিং (Billing)")

    def ready(self) -> None:
        from . import signals  # noqa: F401  register audit receivers
