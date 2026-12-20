"""Notification creation helpers – one funnel for every producer.

`notify()` is idempotent whenever a `dedupe_key` is supplied (unique per
recipient), which makes reminder tasks and webhook retries safe to re-run.
"""

from __future__ import annotations

from typing import Any

from django.utils.translation import gettext_lazy as _

from .models import Notification


def _t(message) -> str:
    return str(message)


# code -> (kind, severity, title, body, action_url)
DEFAULTS: dict[str, tuple[str, str, str, str, str]] = {
    "welcome_trial": (
        "subscription",
        "info",
        _t(_("স্বাগতম!")),
        _t(_("আপনার ২৮ দিনের ফ্রি ট্রায়াল শুরু হয়েছে। সব ফিচার এখন খোলা।")),
        "/billing/subscription/",
    ),
    "trial_ending": (
        "subscription",
        "warning",
        _t(_("ট্রায়াল শেষ হচ্ছে")),
        _t(_("আপনার ফ্রি ট্রায়াল শীঘ্রই শেষ হবে। চালিয়ে যেতে প্যাকেজ কিনুন।")),
        "/billing/plans/",
    ),
    "subscription_locked": (
        "subscription",
        "critical",
        _t(_("সাবস্ক্রিপশন মেয়াদোত্তীর্ণ")),
        _t(_("আপনার ট্রায়াল/প্যাকেজের মেয়াদ শেষ। ব্যবহার চালিয়ে যেতে একটি প্যাকেজ কিনুন।")),
        "/billing/plans/",
    ),
    "payment_succeeded": (
        "billing",
        "info",
        _t(_("পেমেন্ট সফল")),
        _t(_("প্যাকেজ সক্রিয় করা হয়েছে। ধন্যবাদ!")),
        "/billing/subscription/",
    ),
    "payment_failed": (
        "billing",
        "warning",
        _t(_("পেমেন্ট ব্যর্থ")),
        _t(_("পেমেন্ট সম্পন্ন হয়নি। আবার চেষ্টা করুন।")),
        "/billing/plans/",
    ),
    "renewal_due": (
        "subscription",
        "warning",
        _t(_("নবায়ন প্রয়োজন")),
        _t(_("আপনার প্যাকেজের মেয়াদ শীঘ্রই শেষ হবে। নবায়ন করুন।")),
        "/billing/plans/",
    ),
    "cancellation_scheduled": (
        "subscription",
        "info",
        _t(_("বাতিল নির্ধারিত")),
        _t(_("পিরিয়ড শেষ হলে সাবস্ক্রিপশন বাতিল হবে। ততদিন পর্যন্ত সব ফিচার ব্যবহারযোগ্য থাকবে।")),
        "/billing/subscription/",
    ),
    "announcement": ("announcement", "info", _t(_("ঘোষণা")), "", ""),
}


def notify(
    *,
    recipient,
    code: str,
    organization=None,
    title: str | None = None,
    body: str | None = None,
    kind: str | None = None,
    severity: str | None = None,
    action_url: str | None = None,
    data: dict[str, Any] | None = None,
    dedupe_key: str | None = None,
) -> Notification:
    """Create (or fetch, when deduped) a notification for one user."""
    kind_default, severity_default, title_default, body_default, url_default = DEFAULTS.get(
        code, ("system", "info", _t(_("নোটিফিকেশন")), "", "")
    )
    payload = {
        "organization": organization,
        "code": code,
        "kind": kind or kind_default,
        "severity": severity or severity_default,
        "title": title or title_default,
        "body": body if body is not None else body_default,
        "action_url": action_url if action_url is not None else url_default,
        "data": data or {},
    }

    if dedupe_key:
        notification, _created = Notification.objects.get_or_create(
            recipient=recipient,
            dedupe_key=dedupe_key,
            defaults={**payload, "dedupe_key": dedupe_key},
        )
        return notification
    return Notification.objects.create(recipient=recipient, **payload)


def notify_org(organization, *, code: str, dedupe_key: str | None = None, **kwargs) -> int:
    """Deliver one notification to every active member of the organization."""
    memberships = organization.memberships.filter(is_active=True).select_related("user")
    delivered = 0
    for membership in memberships:
        notify(
            recipient=membership.user,
            organization=organization,
            code=code,
            dedupe_key=dedupe_key,
            **kwargs,
        )
        delivered += 1
    return delivered


def unread_count(user) -> int:
    return Notification.objects.filter(recipient=user, is_read=False).count()
