"""Notification background tasks (Celery)."""

from __future__ import annotations

import logging

from celery import shared_task
from django.utils import timezone

logger = logging.getLogger(__name__)


@shared_task(name="apps.notifications.tasks.broadcast_announcement", time_limit=600)
def broadcast_announcement(announcement_id: int) -> dict:
    """Fan a published Announcement out to every active user (idempotent)."""
    from django.contrib.auth import get_user_model

    from .models import Announcement
    from .services import notify

    try:
        announcement = Announcement.objects.get(pk=announcement_id)
    except Announcement.DoesNotExist:
        logger.warning("broadcast_announcement: announcement %s missing", announcement_id)
        return {"outcome": "missing_announcement"}

    if not announcement.is_published:
        return {"outcome": "not_published"}
    if announcement.broadcasted_at:
        return {"outcome": "already_broadcast"}

    User = get_user_model()
    users = User.objects.filter(is_active=True)
    for user in users:
        notify(
            recipient=user,
            organization=getattr(getattr(user, "membership", None), "organization", None),
            code="announcement",
            title=announcement.title,
            body=announcement.body,
            severity=announcement.severity,
            action_url="/notifications/",
            dedupe_key=f"announcement:{announcement.pk}",
        )

    announcement.broadcasted_at = timezone.now()
    announcement.save(update_fields=["broadcasted_at"])
    logger.info("Announcement %s broadcast to %s users", announcement.pk, users.count())
    return {"outcome": "broadcast", "recipients": users.count()}


@shared_task(name="apps.notifications.tasks.publish_pending_announcements")
def publish_pending_announcements() -> dict:
    """Daily sweep: broadcast every published-but-not-yet-sent announcement."""
    from .models import Announcement
    from .tasks import broadcast_announcement

    pending = Announcement.objects.filter(is_published=True, broadcasted_at__isnull=True)
    broadcasted = 0
    for announcement in pending:
        if announcement.in_publish_window:
            broadcast_announcement.apply_async(args=[announcement.pk])
            broadcasted += 1
    return {"queued": broadcasted}


@shared_task(name="apps.notifications.tasks.prune_read_notifications")
def prune_read_notifications(days: int = 90) -> dict:
    """Housekeeping: delete read notifications older than the retention window."""
    from datetime import timedelta

    from .models import Notification

    cutoff = timezone.now() - timedelta(days=days)
    deleted, _ = Notification.objects.filter(is_read=True, read_at__lt=cutoff).delete()
    return {"deleted": deleted}
