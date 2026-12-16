"""Shared DRF permission classes."""

from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView

from apps.core.exceptions import SubscriptionBlockedError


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

    Allowed states (full read/write access):
      - trialing before trial_ends_at
      - active within the paid period
      - past_due within the grace window (lapsed paid subscription only)
      - cancelled until current_period_end runs out

    Everything else – an ended trial, an expired/cancelled subscription, or a
    missing subscription row – raises SubscriptionBlockedError so the response
    is HTTP 402 with code `subscription_required` instead of a plain 403.

    Auth and billing endpoints never attach this permission, so a locked-out
    owner can still log in, read plans, inspect the subscription and pay.
    """

    message = _("সক্রিয় সাবস্ক্রিপশন প্রয়োজন।")

    def has_permission(self, request: Request, view: APIView) -> bool:
        if not request.user or not request.user.is_authenticated:
            return False

        membership = getattr(request.user, "membership", None)
        if membership is None:
            return False

        organization = membership.organization
        subscription = getattr(organization, "subscription", None)
        if subscription is None:
            raise SubscriptionBlockedError()

        now = timezone.now()
        status = subscription.status

        if status == "active":
            return self._within_period(subscription, now)

        if status == "trialing":
            if subscription.trial_ends_at and now < subscription.trial_ends_at:
                return True
            raise SubscriptionBlockedError()

        if status == "past_due":
            grace_days = getattr(settings, "SUBSCRIPTION_GRACE_PERIOD_DAYS", 7)
            if subscription.current_period_end:
                grace_end = subscription.current_period_end + timedelta(days=grace_days)
                if now < grace_end:
                    return True
            raise SubscriptionBlockedError()

        if status == "cancelled":
            if subscription.current_period_end and now < subscription.current_period_end:
                return True
            raise SubscriptionBlockedError()

        raise SubscriptionBlockedError()  # expired / unknown

    @staticmethod
    def _within_period(subscription, now) -> bool:
        """An active subscription whose period already ended still gets grace."""
        if not subscription.current_period_end or now < subscription.current_period_end:
            return True
        grace_days = getattr(settings, "SUBSCRIPTION_GRACE_PERIOD_DAYS", 7)
        grace_end = subscription.current_period_end + timedelta(days=grace_days)
        if now < grace_end:
            return True
        raise SubscriptionBlockedError()
