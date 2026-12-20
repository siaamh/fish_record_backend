"""Standalone staff-only HTML page auditing subscription status changes."""

from __future__ import annotations

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import Paginator
from django.utils.translation import gettext_lazy as _
from django.views.generic import TemplateView

from .models import SubscriptionLog

STATUS_LABELS = {
    "trialing": _("ট্রায়াল চলছে"),
    "active": _("সক্রিয়"),
    "past_due": _("মেয়াদোত্তীর্ণ (অবকাশ)"),
    "cancelled": _("বাতিল"),
    "expired": _("মেয়াদ শেষ"),
}


def _load_task_results(task_ids: list[str]):
    """Fetch django-celery-results rows for the displayed logs, if installed."""
    if not task_ids:
        return {}
    try:
        from django_celery_results.models import TaskResult
    except ImportError:
        return {}
    results = TaskResult.objects.filter(task_id__in=task_ids)
    return {result.task_id: result for result in results}


def _recent_task_results(limit: int = 20):
    """Recent Celery results for billing/notifications tasks, if installed."""
    try:
        from django_celery_results.models import TaskResult
    except ImportError:
        return []
    return list(
        TaskResult.objects.filter(task_name__startswith="apps.")
        .exclude(task_name__icontains="debug")
        .order_by("-date_created")[:limit]
    )


class SubscriptionLogView(LoginRequiredMixin, TemplateView):
    """GET /billing/logs/ — which subscriptions locked and which activated."""

    template_name = "billing/subscription_log.html"

    def get(self, request, *args, **kwargs):
        if not request.user.is_staff:
            from django.core.exceptions import PermissionDenied

            raise PermissionDenied(_("স্টাফ অ্যাকাউন্ট প্রয়োজন।"))
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        request = self.request

        logs = SubscriptionLog.objects.select_related(
            "organization", "subscription", "plan"
        ).order_by("-created_at")

        organization_id = request.GET.get("organization")
        if organization_id:
            logs = logs.filter(organization_id=organization_id)

        change = request.GET.get("change")
        if change == "locked":
            logs = logs.filter(new_status="expired")
        elif change == "activated":
            logs = logs.filter(new_status="active")

        source = request.GET.get("source")
        if source:
            logs = logs.filter(source=source)

        paginator = Paginator(logs, 50)
        page = paginator.get_page(request.GET.get("page"))

        page_logs = list(page.object_list)
        task_ids = [log.task_id for log in page_logs if log.task_id]
        task_results = _load_task_results(task_ids)
        for log in page_logs:
            log.task_result = task_results.get(log.task_id)  # type: ignore[attr-defined]

        totals = SubscriptionLog.objects.all()
        context.update(
            {
                "logs": page,
                "recent_task_results": _recent_task_results(),
                "total_logs": totals.count(),
                "locked_count": totals.filter(new_status="expired").count(),
                "activated_count": totals.filter(new_status="active").count(),
                "status_labels": STATUS_LABELS,
                "source_choices": SubscriptionLog.Source.choices,
                "filters": {
                    "organization": organization_id or "",
                    "change": change or "",
                    "source": source or "",
                },
            }
        )
        return context
