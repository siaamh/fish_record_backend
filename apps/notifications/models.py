"""Notification models – per-user messages plus company announcements."""

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.core.models import TimeStampedModel


class Announcement(TimeStampedModel):
    """A company-authored message broadcast to every active user."""

    class Severity(models.TextChoices):
        INFO = "info", _("তথ্য")
        WARNING = "warning", _("সতর্কতা")
        CRITICAL = "critical", _("গুরুত্বপূর্ণ")

    title = models.CharField(_("শিরোনাম"), max_length=255)
    body = models.TextField(_("বার্তা"))
    severity = models.CharField(
        _("গুরুত্ব"), max_length=20, choices=Severity.choices, default=Severity.INFO
    )
    is_published = models.BooleanField(_("প্রকাশিত"), default=False)
    publish_at = models.DateTimeField(_("প্রকাশের সময়"), null=True, blank=True)
    expires_at = models.DateTimeField(_("মেয়াদোত্তীর্ণ"), null=True, blank=True)
    broadcasted_at = models.DateTimeField(_("সম্প্রচারের সময়"), null=True, blank=True, editable=False)

    class Meta:
        verbose_name = _("ঘোষণা")
        verbose_name_plural = _("ঘোষণাসমূহ")
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return self.title

    @property
    def in_publish_window(self) -> bool:
        from django.utils import timezone

        now = timezone.now()
        if self.publish_at and now < self.publish_at:
            return False
        if self.expires_at and now >= self.expires_at:
            return False
        return True


class Notification(TimeStampedModel):
    """One in-app notification row per recipient user."""

    class Kind(models.TextChoices):
        SUBSCRIPTION = "subscription", _("সাবস্ক্রিপশন")
        BILLING = "billing", _("বিলিং")
        ANNOUNCEMENT = "announcement", _("ঘোষণা")
        SYSTEM = "system", _("সিস্টেম")

    class Severity(models.TextChoices):
        INFO = "info", _("তথ্য")
        WARNING = "warning", _("সতর্কতা")
        CRITICAL = "critical", _("গুরুত্বপূর্ণ")

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
        verbose_name=_("প্রাপক"),
    )
    organization = models.ForeignKey(
        "tenants.Organization",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notifications",
        verbose_name=_("প্রতিষ্ঠান"),
    )
    kind = models.CharField(_("ধরন"), max_length=20, choices=Kind.choices, default=Kind.SYSTEM)
    code = models.SlugField(_("কোড"), max_length=64)
    title = models.CharField(_("শিরোনাম"), max_length=255)
    body = models.TextField(_("বার্তা"), blank=True)
    severity = models.CharField(
        _("গুরুত্ব"), max_length=20, choices=Severity.choices, default=Severity.INFO
    )
    action_url = models.CharField(_("অ্যাকশন URL"), max_length=255, blank=True)
    data = models.JSONField(_("ডেটা"), default=dict, blank=True)
    dedupe_key = models.CharField(_("ডুপ্লিকেট কী"), max_length=150, null=True, blank=True)  # noqa: DJ001
    is_read = models.BooleanField(_("পঠিত"), default=False)
    read_at = models.DateTimeField(_("পঠিতের সময়"), null=True, blank=True)

    class Meta:
        verbose_name = _("নোটিফিকেশন")
        verbose_name_plural = _("নোটিফিকেশনসমূহ")
        ordering = ["-created_at"]
        unique_together = [("recipient", "dedupe_key")]
        indexes = [
            models.Index(fields=["recipient", "is_read"]),
            models.Index(fields=["code"]),
        ]

    def __str__(self) -> str:
        return f"{self.code} → {self.recipient}"
