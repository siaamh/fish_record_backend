"""Shared DRF permission classes."""
from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView


class IsOrganizationOwner(BasePermission):
    """Allow only the owner role within the current tenant."""

    message = _("শুধুমাত্র মালিক (owner) এই কাজ করতে পারবেন।")

    def has_permission(self, request: Request, view: APIView) -> bool:
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.membership  # type: ignore[union-attr]
            and request.user.membership.role == "owner"  # type: ignore[union-attr]
        )


class IsOwnerOrManager(BasePermission):
    """Allow owner or manager roles."""

    message = _("মালিক বা ম্যানেজার ভূমিকা প্রয়োজন।")

    def has_permission(self, request: Request, view: APIView) -> bool:
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.membership  # type: ignore[union-attr]
            and request.user.membership.role in ("owner", "manager")  # type: ignore[union-attr]
        )


class HasActiveSubscription(BasePermission):
    """
    Gate access based on the organization's subscription status.

    - active / trialing  → full access
    - past_due           → read-only for SUBSCRIPTION_GRACE_PERIOD_DAYS
    - cancelled / expired → write blocked (HTTP 402 via exception, but we
                           return False here and let the exception handler
                           emit 403; services raise 402 when needed)
    """

    message = _("সক্রিয় সাবস্ক্রিপশন প্রয়োজন।")

    def has_permission(self, request: Request, view: APIView) -> bool:
        if not request.user or not request.user.is_authenticated:
            return False

        membership = getattr(request.user, "membership", None)
        if membership is None:
            return False

        org = membership.organization
        subscription = getattr(org, "subscription", None)

        if subscription is None:
            # No subscription at all – block everything
            return False

        status = subscription.status

        if status in ("active", "trialing"):
            return True

        grace_days = getattr(settings, "SUBSCRIPTION_GRACE_PERIOD_DAYS", 7)

        if status == "past_due":
            # Read-only during grace period
            if request.method in ("GET", "HEAD", "OPTIONS"):
                return True
            # Allow writes if still within grace window
            if subscription.current_period_end:
                grace_end = subscription.current_period_end + timedelta(days=grace_days)
                if timezone.now() <= grace_end:
                    return True
            return False

        return False  # cancelled / expired
