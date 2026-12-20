"""Subscription audit signals.

Whenever `Subscription.status` changes — from registration, Celery tasks
(expire_trial, scan_subscriptions, process_payment_event) or Django admin
edits — a `SubscriptionLog` row is written here. Services stay untouched.
"""

from __future__ import annotations

import logging

from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from .models import Subscription, SubscriptionLog

logger = logging.getLogger(__name__)

_PREVIOUS_STATUS = "_fish_previous_status"
_PREVIOUS_PLAN = "_fish_previous_plan_id"


def _celery_context() -> tuple[str, str, str, str, str]:
    """Return (source, task_name, task_id, periodic_task_name, worker)."""
    try:
        from celery import current_task

        task = current_task._get_current_object() if current_task else None  # type: ignore[attr-defined]
        if task is not None and getattr(task, "request", None) is not None:
            request = task.request
            name = getattr(task, "name", "") or ""
            task_id = getattr(request, "id", None) or ""
            if name or task_id:
                source = (
                    SubscriptionLog.Source.WEBHOOK
                    if "process_payment" in name
                    else SubscriptionLog.Source.TASK
                )
                properties = getattr(request, "properties", None) or {}
                periodic_task_name = (
                    getattr(request, "periodic_task_name", None)
                    or properties.get("periodic_task_name")
                    or ""
                )
                worker = getattr(request, "hostname", None) or ""
                return (
                    source,
                    name,
                    str(task_id),
                    str(periodic_task_name or ""),
                    str(worker or ""),
                )
    except Exception:  # pragma: no cover – never let logging break a task
        pass
    return "", "", "", "", ""


def _request_context() -> str:
    """Attribute admin/API edits to a coarse source when no task is running."""
    return SubscriptionLog.Source.SYSTEM


@receiver(pre_save, sender=Subscription)
def stash_previous_subscription_state(sender, instance: Subscription, **kwargs) -> None:
    if not instance.pk:
        instance._fish_previous_status = None  # type: ignore[attr-defined]
        instance._fish_previous_plan_id = None  # type: ignore[attr-defined]
        return
    previous = Subscription.objects.filter(pk=instance.pk).values_list("status", "plan_id").first()
    instance._fish_previous_status = previous[0] if previous else None  # type: ignore[attr-defined]
    instance._fish_previous_plan_id = previous[1] if previous else None  # type: ignore[attr-defined]


@receiver(post_save, sender=Subscription)
def write_subscription_log(
    sender, instance: Subscription, created: bool, raw: bool, **kwargs
) -> None:
    if raw:  # loaddata / migrations – do not audit fixture restores
        return

    old_status = getattr(instance, "_fish_previous_status", None)
    old_plan_id = getattr(instance, "_fish_previous_plan_id", None)

    if not created and old_status == instance.status and old_plan_id == instance.plan_id:
        return  # nothing meaningful changed

    source, task_name, task_id, periodic_task_name, worker = _celery_context()
    if not source:
        source = _request_context()

    SubscriptionLog.objects.create(
        subscription=instance,
        organization_id=instance.organization_id,
        old_status=old_status or "",
        new_status=instance.status,
        plan_id=instance.plan_id,
        source=source,
        task_name=task_name,
        task_id=task_id,
        periodic_task_name=periodic_task_name,
        worker=worker,
        detail={
            "created": created,
            "plan_changed": old_plan_id != instance.plan_id,
            "trial_ends_at": instance.trial_ends_at.isoformat() if instance.trial_ends_at else None,
            "current_period_end": (
                instance.current_period_end.isoformat() if instance.current_period_end else None
            ),
        },
    )
    logger.info(
        "SubscriptionLog: org=%s %s → %s via %s%s",
        instance.organization_id,
        old_status or "(new)",
        instance.status,
        source,
        f" task={task_name}" if task_name else "",
    )
