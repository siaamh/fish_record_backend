"""Subscription state transitions and read models.

Every mutation lives here so the webhook Celery task, the daily scan task and
the Django admin actions all funnel through the same idempotent helpers.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from django.db import transaction
from django.utils import timezone

from apps.core.exceptions import PlanLimitExceededError
from apps.notifications.services import notify_org

from .gateways import get_gateway
from .models import PaymentRecord, Plan, Subscription, SystemSetting, WebhookEvent

# ---------------------------------------------------------------------------
# Trial
# ---------------------------------------------------------------------------


def create_trial_subscription(organization) -> Subscription:
    """Called from registration; creates the 28-day (configurable) trial."""
    setting = SystemSetting.load()
    if not setting.trial_enabled:
        subscription = Subscription.objects.create(
            organization=organization,
            status=Subscription.Status.EXPIRED,
            trial_ends_at=timezone.now(),
        )
        return subscription

    trial_ends_at = timezone.now() + timedelta(days=setting.trial_days)
    subscription = Subscription.objects.create(
        organization=organization,
        status=Subscription.Status.TRIALING,
        trial_ends_at=trial_ends_at,
    )
    arm_trial_expiry(subscription)
    return subscription


def arm_trial_expiry(subscription: Subscription) -> None:
    """Schedule the Celery task that flips the trial to expired at its end."""
    if subscription.status != Subscription.Status.TRIALING or not subscription.trial_ends_at:
        return
    # Imported lazily so the module can load without a broker present.
    from .tasks import expire_trial

    expire_trial.apply_async(args=[subscription.pk], eta=subscription.trial_ends_at)


def extend_trial(subscription: Subscription, days: int) -> Subscription:
    base = subscription.trial_ends_at or timezone.now()
    if base < timezone.now():
        base = timezone.now()
    subscription.trial_ends_at = base + timedelta(days=days)
    if subscription.status == Subscription.Status.EXPIRED and subscription.plan_id is None:
        subscription.status = Subscription.Status.TRIALING
    subscription.trial_extended_count += 1
    subscription.save(
        update_fields=[
            "trial_ends_at",
            "trial_extended_count",
            "status",
            "updated_at",
        ]
    )
    arm_trial_expiry(subscription)
    return subscription


# ---------------------------------------------------------------------------
# State transitions
# ---------------------------------------------------------------------------


def mark_expired(subscription: Subscription) -> bool:
    """Idempotently lock an organization out and notify its members."""
    if subscription.status == Subscription.Status.EXPIRED:
        return False
    subscription.status = Subscription.Status.EXPIRED
    subscription.save(update_fields=["status", "updated_at"])
    window_end = subscription.current_period_end or subscription.trial_ends_at
    notify_org(
        subscription.organization,
        code="subscription_locked",
        dedupe_key=f"subscription_locked:{subscription.pk}:{window_end}",
    )
    return True


def mark_past_due(subscription: Subscription) -> bool:
    if subscription.status == Subscription.Status.PAST_DUE:
        return False
    subscription.status = Subscription.Status.PAST_DUE
    subscription.save(update_fields=["status", "updated_at"])
    return True


def request_cancellation(subscription: Subscription) -> Subscription:
    subscription.cancel_at_period_end = True
    subscription.cancelled_at = timezone.now()
    subscription.save(update_fields=["cancel_at_period_end", "cancelled_at", "updated_at"])
    notify_org(
        subscription.organization,
        code="cancellation_scheduled",
        dedupe_key=f"cancellation_scheduled:{subscription.pk}:{subscription.current_period_end}",
    )
    return subscription


def scan_subscriptions() -> dict[str, int]:
    """Daily reconciliation sweep – the source of truth for every transition."""
    from django.conf import settings as dj_settings

    now = timezone.now()
    grace_days = getattr(dj_settings, "SUBSCRIPTION_GRACE_PERIOD_DAYS", 7)
    counts = {"expired": 0, "past_due": 0, "rearmed": 0}

    trialings = Subscription.objects.filter(
        status=Subscription.Status.TRIALING, trial_ends_at__lte=now
    )
    for subscription in trialings:
        if mark_expired(subscription):
            counts["expired"] += 1

    actives = Subscription.objects.filter(
        status=Subscription.Status.ACTIVE, current_period_end__lte=now
    )
    for subscription in actives:
        grace_end = subscription.current_period_end + timedelta(days=grace_days)
        if now >= grace_end:
            if mark_expired(subscription):
                counts["expired"] += 1
        elif mark_past_due(subscription):
            counts["past_due"] += 1

    past_due = Subscription.objects.filter(
        status=Subscription.Status.PAST_DUE, current_period_end__lte=now
    )
    for subscription in past_due:
        grace_end = subscription.current_period_end + timedelta(days=grace_days)
        if now >= grace_end and mark_expired(subscription):
            counts["expired"] += 1

    cancelled = Subscription.objects.filter(
        status=Subscription.Status.CANCELLED, current_period_end__lte=now
    )
    for subscription in cancelled:
        if mark_expired(subscription):
            counts["expired"] += 1

    # Re-arm ETA tasks for trials that end in the future but have no armed task
    # (e.g. created while the broker was down) – the sweep stays authoritative.
    pending = Subscription.objects.filter(
        status=Subscription.Status.TRIALING, trial_ends_at__gt=now
    )
    for subscription in pending:
        arm_trial_expiry(subscription)
        counts["rearmed"] += 1

    return counts


# ---------------------------------------------------------------------------
# Payments
# ---------------------------------------------------------------------------


def start_checkout(*, organization, plan: Plan) -> tuple[PaymentRecord, dict]:
    """Create a pending PaymentRecord plus a gateway session for it."""
    subscription = getattr(organization, "subscription", None)
    if subscription is None:
        subscription = Subscription.objects.create(
            organization=organization,
            status=Subscription.Status.EXPIRED,
            trial_ends_at=timezone.now(),
        )

    tran_id = f"TXN-{uuid.uuid4().hex[:16].upper()}"
    gateway = get_gateway()
    session = gateway.create_session(
        tran_id=tran_id,
        amount=plan.price,
        currency=plan.currency,
        plan_code=plan.code,
        org_name=organization.name,
    )
    return PaymentRecord.objects.create(
        organization=organization,
        subscription=subscription,
        plan=plan,
        provider=gateway.code,
        amount=plan.price,
        currency=plan.currency,
        session_key=session["session_key"],
        tran_id=tran_id,
        status=PaymentRecord.Status.PENDING,
    ), session  # type: ignore[return-value]


@transaction.atomic
def apply_successful_payment(payment: PaymentRecord, val_id: str | None = None) -> Subscription:
    """Unlock (or renew) the subscription for the payment's plan."""
    payment = PaymentRecord.objects.select_for_update().get(pk=payment.pk)
    if payment.status == PaymentRecord.Status.SUCCEEDED:
        return payment.subscription

    payment.status = PaymentRecord.Status.SUCCEEDED
    payment.val_id = val_id or payment.val_id
    payment.save(update_fields=["status", "val_id", "updated_at"])

    subscription = Subscription.objects.select_for_update().get(pk=payment.subscription_id)
    plan = payment.plan
    now = timezone.now()

    # Renewal: extend from the previous period end when it is still in the future.
    base = now
    if (
        subscription.status in (Subscription.Status.ACTIVE, Subscription.Status.PAST_DUE)
        and subscription.current_period_end
        and subscription.current_period_end > now
    ):
        base = subscription.current_period_end

    subscription.plan = plan
    subscription.status = Subscription.Status.ACTIVE
    subscription.current_period_start = now
    subscription.current_period_end = base + plan.interval_delta
    subscription.cancel_at_period_end = False
    subscription.cancelled_at = None
    subscription.save(
        update_fields=[
            "plan",
            "status",
            "current_period_start",
            "current_period_end",
            "cancel_at_period_end",
            "cancelled_at",
            "updated_at",
        ]
    )
    notify_org(
        subscription.organization,
        code="payment_succeeded",
        dedupe_key=f"payment_succeeded:{payment.pk}",
        data={"plan": plan.code, "amount": str(payment.amount), "tran_id": payment.tran_id},
    )
    return subscription


def apply_failed_payment(payment: PaymentRecord, outcome: str) -> None:
    payment.status = (
        PaymentRecord.Status.FAILED if outcome == "failed" else PaymentRecord.Status.CANCELLED
    )
    payment.save(update_fields=["status", "updated_at"])
    notify_org(
        payment.organization,
        code="payment_failed",
        dedupe_key=f"payment_failed:{payment.pk}",
        data={"tran_id": payment.tran_id, "outcome": outcome},
    )


def record_webhook_event(*, provider: str, payload: dict) -> tuple[WebhookEvent, bool]:
    """Create (or fetch) the idempotency ledger row for a callback."""
    event_key = str(payload.get("tran_id") or payload.get("val_id") or "")
    if not event_key:
        raise ValueError("webhook payload missing tran_id/val_id")
    event, created = WebhookEvent.objects.get_or_create(
        provider=provider,
        event_key=event_key,
        defaults={"payload": payload},
    )
    return event, created


def subscription_summary(subscription: Subscription | None) -> dict[str, Any]:
    """Shape returned by /billing/subscription/ and embedded in auth payloads."""
    if subscription is None:
        return {
            "status": None,
            "plan": None,
            "plan_name": None,
            "trial_ends_at": None,
            "current_period_start": None,
            "current_period_end": None,
            "cancel_at_period_end": False,
            "locked": True,
            "days_remaining": None,
        }
    return {
        "status": subscription.status,
        "plan": subscription.plan.code if subscription.plan_id else None,
        "plan_name": subscription.plan.name if subscription.plan_id else None,
        "trial_ends_at": subscription.trial_ends_at,
        "current_period_start": subscription.current_period_start,
        "current_period_end": subscription.current_period_end,
        "cancel_at_period_end": subscription.cancel_at_period_end,
        "locked": subscription.locked,
        "days_remaining": subscription.days_remaining,
    }


# ---------------------------------------------------------------------------
# Plan limits
# ---------------------------------------------------------------------------


def assert_sale_allowed(organization) -> None:
    """Raise 402 PlanLimitExceededError when the plan's monthly sale cap is hit."""
    subscription = getattr(organization, "subscription", None)
    if subscription is None or subscription.plan_id is None:
        return
    cap = subscription.plan.max_sales_per_month
    if cap is None:
        return
    now = timezone.now()
    from apps.trading.models import Sale

    used = Sale.objects.filter(
        organization=organization,
        sale_date__year=now.year,
        sale_date__month=now.month,
    ).count()
    if used >= cap:
        raise PlanLimitExceededError()


def assert_member_allowed(organization) -> None:
    """Raise 402 PlanLimitExceededError when the plan's user cap is hit."""
    subscription = getattr(organization, "subscription", None)
    if subscription is None or subscription.plan_id is None:
        return
    cap = subscription.plan.max_users
    if cap is None:
        return
    from apps.tenants.models import Membership

    used = Membership.objects.filter(organization=organization, is_active=True).count()
    if used >= cap:
        raise PlanLimitExceededError()
