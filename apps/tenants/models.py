"""Organization (tenant) and Membership models."""
from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.core.models import TimeStampedModel


class Organization(TimeStampedModel):
    """A tenant.  Every business data model FK points here."""

    name = models.CharField(_("নাম"), max_length=255)
    slug = models.SlugField(_("স্লাগ"), unique=True, max_length=100)
    address = models.TextField(_("ঠিকানা"), blank=True)
    postal_code = models.CharField(_("পোস্টাল কোড"), max_length=20, blank=True)
    is_active = models.BooleanField(_("সক্রিয়"), default=True)

    class Meta:
        verbose_name = _("প্রতিষ্ঠান")
        verbose_name_plural = _("প্রতিষ্ঠানসমূহ")
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class OrganizationConfig(TimeStampedModel):
    """Per-organization business configuration (one row per org)."""

    organization = models.OneToOneField(
        Organization,
        on_delete=models.CASCADE,
        related_name="config",
        verbose_name=_("প্রতিষ্ঠান"),
    )
    commission_rate = models.DecimalField(
        _("কমিশন হার (%)"),
        max_digits=5,
        decimal_places=2,
        default=0,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )

    class Meta:
        verbose_name = _("কনফিগারেশন")
        verbose_name_plural = _("কনফিগারেশনসমূহ")

    def __str__(self) -> str:
        return f"{self.organization.name} — {self.commission_rate}%"


class Membership(TimeStampedModel):
    """Links a User to an Organization with a role."""

    class Role(models.TextChoices):
        OWNER = "owner", _("মালিক")
        MANAGER = "manager", _("ম্যানেজার")
        STAFF = "staff", _("স্টাফ")

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="memberships",
        verbose_name=_("ব্যবহারকারী"),
    )
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="memberships",
        verbose_name=_("প্রতিষ্ঠান"),
    )
    role = models.CharField(_("ভূমিকা"), max_length=20, choices=Role.choices, default=Role.STAFF)
    is_active = models.BooleanField(_("সক্রিয়"), default=True)

    class Meta:
        verbose_name = _("সদস্যপদ")
        verbose_name_plural = _("সদস্যপদসমূহ")
        unique_together = [("user", "organization")]
        ordering = ["organization", "user"]

    def __str__(self) -> str:
        return f"{self.user} @ {self.organization} ({self.role})"
