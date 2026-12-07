"""Custom User model for AUTH_USER_MODEL."""
from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin
from django.contrib.auth.base_user import BaseUserManager
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.core.models import TimeStampedModel


class UserManager(BaseUserManager):
    def create_user(self, email: str, password: str | None = None, **extra_fields):
        if not email:
            raise ValueError(_("ইমেইল ঠিকানা প্রয়োজন।"))
        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email: str, password: str, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)
        return self.create_user(email, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin, TimeStampedModel):
    """Email-based user.  One user may belong to multiple organizations (via Membership)."""

    email = models.EmailField(_("ইমেইল"), unique=True)
    full_name = models.CharField(_("পূর্ণ নাম"), max_length=255)
    phone = models.CharField(_("ফোন নম্বর"), max_length=20, blank=True)
    is_active = models.BooleanField(_("সক্রিয়"), default=True)
    is_staff = models.BooleanField(_("স্টাফ"), default=False)
    # Track failed logins for lockout
    failed_login_attempts = models.PositiveSmallIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        verbose_name = _("ব্যবহারকারী")
        verbose_name_plural = _("ব্যবহারকারীগণ")

    def __str__(self) -> str:
        return self.email

    @property
    def membership(self):
        """Return the first (currently only) active membership, or None."""
        return self.memberships.select_related("organization").first()
