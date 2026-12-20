"""Billing background tasks (Celery)."""

from __future__ import annotations

import logging

from celery import shared_task
from django.utils import timezone

from apps.notifications.services import notify_org

from . import services
from .gateways import get_gateway
from .models import PaymentRecord, WebhookEvent

logger = logging.getLogger(__name__)


@shared_task(bind=True, ignore_result=True, name="apps.billing.tasks.expire_trial")
def expire_trial(self, subscription_id: int) -> None:  # type: ignore[no-untyped-def]
    """Flip a trialing subscription to expired once its trial window is over."""
    from .models import Subscription

    try:
        subscription = Subscription.objects.get(pk=subscription_id)
    except Subscription.DoesNotExist:
        logger.warning("expire_trial: subscription %s missing", subscription_id)
        return

    should_expire = (
        subscription.status == Subscription.Status.TRIALING
        and bool(subscription.trial_ends_at)
        and timezone.now() >= subscription.trial_ends_at
    )
    if should_expire and services.mark_expired(subscription):
        logger.info("Trial expired for subscription %s (org locked)", subscription_id)


@shared_task(name="apps.billing.tasks.scan_subscriptions", time_limit=300)
def scan_subscriptions() -> dict:
    """Daily reconciliation sweep – authoritative for every status transition."""
    counts = services.scan_subscriptions()
    logger.info("billing.scan_subscriptions: %s", counts)
    return counts


@shared_task(
    bind=True,
    name="apps.billing.tasks.process_payment_event",
    max_retries=3,
    default_retry_delay=10,
)
def process_payment_event(self, webhook_event_id: int) -> dict:  # type: ignore[no-untyped-def]
    """Verify a gateway callback and mutate subscription/payment state."""
    try:
        event = WebhookEvent.objects.get(pk=webhook_event_id)
    except WebhookEvent.DoesNotExist:
        logger.warning("process_payment_event: event %s missing", webhook_event_id)
        return {"outcome": "missing_event"}

    if event.processed_at:
        return {"outcome": "already_processed"}

    payload = event.payload or {}
    tran_id = str(payload.get("tran_id") or "")
    result = get_gateway().verify(payload)

    try:
        payment = PaymentRecord.objects.get(tran_id=tran_id, provider=event.provider)
    except PaymentRecord.DoesNotExist:
        logger.warning("process_payment_event: no payment for tran_id=%s", tran_id)
        event.processed_at = timezone.now()
        event.save(update_fields=["processed_at"])
        return {"outcome": "unknown_tran_id"}

    payment.raw_payload = payload

    if result["success"]:
        subscription = services.apply_successful_payment(payment, val_id=result.get("val_id"))
        outcome = {"outcome": "activated", "status": subscription.status}
    else:
        services.apply_failed_payment(payment, result["status"])
        outcome = {"outcome": result["status"]}

    event.processed_at = timezone.now()
    event.save(update_fields=["processed_at"])
    logger.info("process_payment_event tran_id=%s → %s", tran_id, outcome)
    return outcome


@shared_task(name="apps.billing.tasks.send_trial_reminders")
def send_trial_reminders() -> dict:
    """Create trial-ending and renewal-due notifications (deduped per day)."""
    from datetime import timedelta

    from django.utils import timezone

    from .models import Subscription

    today = timezone.localdate()
    horizon = timezone.now() + timedelta(days=3)

    counts = {"trial_ending": 0, "renewal_due": 0}

    for subscription in Subscription.objects.filter(
        status=Subscription.Status.TRIALING, trial_ends_at__lte=horizon
    ):
        before = subscription.organization.notifications.count()
        notify_org(
            subscription.organization,
            code="trial_ending",
            dedupe_key=f"trial_ending:{subscription.pk}:{today}",
        )
        counts["trial_ending"] += subscription.organization.notifications.count() - before

    for subscription in Subscription.objects.filter(
        status=Subscription.Status.ACTIVE, current_period_end__lte=horizon
    ):
        before = subscription.organization.notifications.count()
        notify_org(
            subscription.organization,
            code="renewal_due",
            dedupe_key=f"renewal_due:{subscription.pk}:{today}",
        )
        counts["renewal_due"] += subscription.organization.notifications.count() - before



    return counts
