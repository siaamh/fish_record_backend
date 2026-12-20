"""Billing models – plans, subscription lifecycle, payments, webhook ledger."""

from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.models import TimeStampedModel


class SystemSetting(models.Model):
    """Singleton holding admin-editable billing knobs (one row)."""

    trial_days = models.PositiveSmallIntegerField(_("ট্রায়াল দিন"), default=28)
    trial_enabled = models.BooleanField(_("ট্রায়াল সক্রিয়"), default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("সিস্টেম সেটিং")
        verbose_name_plural = _("সিস্টেম সেটিং")

    def __str__(self) -> str:
        return f"trial_days={self.trial_days} enabled={self.trial_enabled}"

    def save(self, *args, **kwargs):  # type: ignore[override]
        self.pk = 1  # singleton semantics: always the single row
        super().save(*args, **kwargs)
        self.__class__.objects.exclude(pk=1).delete()

    @classmethod
    def load(cls) -> "SystemSetting":
        obj = cls.objects.first()
        if obj is None:
            obj = cls.objects.create(
                trial_days=getattr(settings, "TRIAL_DAYS", 28),
            )
        return obj


class Plan(TimeStampedModel):
    """A purchasable package."""

    class Interval(models.TextChoices):
        MONTHLY = "monthly", _("মাসিক")
        YEARLY = "yearly", _("বার্ষিক")

    code = models.SlugField(_("কোড"), unique=True, max_length=50)
    name = models.CharField(_("নাম"), max_length=255)
    price = models.DecimalField(_("মূল্য"), max_digits=10, decimal_places=2)
    currency = models.CharField(_("মুদ্রা"), max_length=8, default="BDT")
    billing_interval = models.CharField(
        _("বিলিং সময়কাল"), max_length=20, choices=Interval.choices, default=Interval.MONTHLY
    )
    max_users = models.PositiveIntegerField(_("সর্বোচ্চ ব্যবহারকারী"), null=True, blank=True)
    max_sales_per_month = models.PositiveIntegerField(
        _("মাসিক সর্বোচ্চ বিক্রয়"), null=True, blank=True
    )
    features = models.JSONField(_("ফিচার"), default=list, blank=True)
    is_active = models.BooleanField(_("সক্রিয়"), default=True)
    sort_order = models.PositiveIntegerField(_("ক্রম"), default=0)

    class Meta:
        verbose_name = _("প্যাকেজ")
        verbose_name_plural = _("প্যাকেজসমূহ")
        ordering = ["sort_order", "price"]

    def __str__(self) -> str:
        return f"{self.name} ({self.price} {self.currency})"

    @property
    def interval_delta(self) -> timedelta:
        return timedelta(days=365 if self.billing_interval == self.Interval.YEARLY else 30)


class Subscription(TimeStampedModel):
    """Per-organization subscription state (one row per org)."""

    class Status(models.TextChoices):
        TRIALING = "trialing", _("ট্রায়াল চলছে")
        ACTIVE = "active", _("সক্রিয়")
        PAST_DUE = "past_due", _("মেয়াদোত্তীর্ণ (অবকাশ)")
        CANCELLED = "cancelled", _("বাতিল")
        EXPIRED = "expired", _("মেয়াদ শেষ")

    organization = models.OneToOneField(
        "tenants.Organization",
        on_delete=models.CASCADE,
        related_name="subscription",
        verbose_name=_("প্রতিষ্ঠান"),
    )
    plan = models.ForeignKey(
        Plan,
        on_delete=models.PROTECT,
        related_name="subscriptions",
        null=True,
        blank=True,
        verbose_name=_("প্যাকেজ"),
    )
    status = models.CharField(
        _("অবস্থা"), max_length=20, choices=Status.choices, default=Status.TRIALING
    )
    trial_ends_at = models.DateTimeField(_("ট্রায়াল শেষ"), null=True, blank=True)
    trial_extended_count = models.PositiveSmallIntegerField(_("ট্রায়াল বৃদ্ধি সংখ্যা"), default=0)
    current_period_start = models.DateTimeField(_("পিরিয়ড শুরু"), null=True, blank=True)
    current_period_end = models.DateTimeField(_("পিরিয়ড শেষ"), null=True, blank=True)
    cancel_at_period_end = models.BooleanField(_("পিরিয়ড শেষে বাতিল"), default=False)
    cancelled_at = models.DateTimeField(_("বাতিলের সময়"), null=True, blank=True)

    class Meta:
        verbose_name = _("সাবস্ক্রিপশন")
        verbose_name_plural = _("সাবস্ক্রিপশনসমূহ")
        ordering = ["organization__name"]

    def __str__(self) -> str:
        return f"{self.organization.name} — {self.status}"

    # ------------------------------------------------------------------
    # Computed access state
    # ------------------------------------------------------------------

    def _grace_end(self):
        grace_days = getattr(settings, "SUBSCRIPTION_GRACE_PERIOD_DAYS", 7)
        return (
            self.current_period_end + timedelta(days=grace_days)
            if self.current_period_end
            else None
        )

    @property
    def locked(self) -> bool:
        """True when the organization must be locked out of all features."""
        now = timezone.now()
        if self.status == self.Status.ACTIVE:
            return bool(
                self.current_period_end and now >= self.current_period_end and self._past_grace()
            )
        if self.status == self.Status.TRIALING:
            return bool(self.trial_ends_at and now >= self.trial_ends_at)
        if self.status == self.Status.PAST_DUE:
            grace_end = self._grace_end()
            return bool(grace_end and now >= grace_end)
        if self.status == self.Status.CANCELLED:
            return bool(self.current_period_end and now >= self.current_period_end)
        return True  # expired / unknown

    def _past_grace(self) -> bool:
        grace_end = self._grace_end()
        return bool(grace_end and timezone.now() >= grace_end)

    @property
    def has_access(self) -> bool:
        return not self.locked

    @property
    def days_remaining(self) -> int | None:
        now = timezone.now()
        if self.status == self.Status.TRIALING and self.trial_ends_at:
            remaining = (self.trial_ends_at - now).total_seconds() / 86400
            return max(0, int(remaining) + (1 if remaining % 1 else 0))
        if self.current_period_end:
            remaining = (self.current_period_end - now).total_seconds() / 86400
            return max(0, int(remaining) + (1 if remaining % 1 else 0))
        return None


class PaymentRecord(TimeStampedModel):
    """One row per payment attempt via a gateway."""

    class Status(models.TextChoices):
        PENDING = "pending", _("অপেক্ষমাণ")
        SUCCEEDED = "succeeded", _("সফল")
        FAILED = "failed", _("ব্যর্থ")
        CANCELLED = "cancelled", _("বাতিল")

    organization = models.ForeignKey(
        "tenants.Organization",
        on_delete=models.CASCADE,
        related_name="payments",
        verbose_name=_("প্রতিষ্ঠান"),
    )
    subscription = models.ForeignKey(
        Subscription,
        on_delete=models.CASCADE,
        related_name="payments",
        verbose_name=_("সাবস্ক্রিপশন"),
    )
    plan = models.ForeignKey(
        Plan, on_delete=models.PROTECT, related_name="payments", verbose_name=_("প্যাকেজ")
    )
    provider = models.CharField(_("প্রোভাইডার"), max_length=30, default="mock")
    amount = models.DecimalField(_("পরিমাণ"), max_digits=10, decimal_places=2)
    currency = models.CharField(_("মুদ্রা"), max_length=8, default="BDT")
    session_key = models.CharField(_("সেশন কী"), max_length=120, db_index=True)
    tran_id = models.CharField(_("লেনদেন আইডি"), max_length=120, unique=True)
    val_id = models.CharField(_("ভ্যালিডেশন আইডি"), max_length=120, blank=True, default="")
    status = models.CharField(
        _("অবস্থা"), max_length=20, choices=Status.choices, default=Status.PENDING
    )
    raw_payload = models.JSONField(_("পেলোড"), default=dict, blank=True)

    class Meta:
        verbose_name = _("পেমেন্ট")
        verbose_name_plural = _("পেমেন্টসমূহ")
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.organization.name} — {self.plan.code} — {self.status}"


class WebhookEvent(TimeStampedModel):
    """Idempotency ledger for gateway callbacks."""

    provider = models.CharField(_("প্রোভাইডার"), max_length=30)
    event_key = models.CharField(_("ইভেন্ট কী"), max_length=150)
    payload = models.JSONField(_("পেলোড"), default=dict)
    processed_at = models.DateTimeField(_("প্রসেসের সময়"), null=True, blank=True)

    class Meta:
        verbose_name = _("ওয়েবহুক ইভেন্ট")
        verbose_name_plural = _("ওয়েবহুক ইভেন্টসমূহ")
        unique_together = [("provider", "event_key")]
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.provider}:{self.event_key}"


class SubscriptionLog(TimeStampedModel):
    """Audit trail of subscription status changes (written by signals only)."""

    class Source(models.TextChoices):
        TASK = "task", _("সেলারি টাস্ক")
        WEBHOOK = "webhook", _("ওয়েবহুক")
        ADMIN = "admin", _("অ্যাডমিন")
        API = "api", _("এপিআই")
        SYSTEM = "system", _("সিস্টেম")

    subscription = models.ForeignKey(
        Subscription,
        on_delete=models.CASCADE,
        related_name="logs",
        verbose_name=_("সাবস্ক্রিপশন"),
    )
    organization = models.ForeignKey(
        "tenants.Organization",
        on_delete=models.CASCADE,
        related_name="subscription_logs",
        verbose_name=_("প্রতিষ্ঠান"),
    )
    old_status = models.CharField(_("পুরোনো অবস্থা"), max_length=20, blank=True)
    new_status = models.CharField(_("নতুন অবস্থা"), max_length=20)
    plan = models.ForeignKey(
        Plan,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="subscription_logs",
        verbose_name=_("প্যাকেজ"),
    )
    source = models.CharField(
        _("উৎস"), max_length=20, choices=Source.choices, default=Source.SYSTEM
    )
    task_name = models.CharField(_("টাস্কের নাম"), max_length=150, blank=True, default="")
    task_id = models.CharField(_("টাস্ক আইডি"), max_length=64, blank=True, default="")
    periodic_task_name = models.CharField(
        _("পিরিয়ডিক টাস্কের নাম"), max_length=150, blank=True, default=""
    )
    worker = models.CharField(_("ওয়ার্কার"), max_length=100, blank=True, default="")
    detail = models.JSONField(_("বিস্তারিত"), default=dict, blank=True)

    class Meta:
        verbose_name = _("সাবস্ক্রিপশন লগ")
        verbose_name_plural = _("সাবস্ক্রিপশন লগসমূহ")
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return (
            f"{self.organization.name}: {self.old_status or '—'} → {self.new_status}"
            f" ({self.source})"
        )
