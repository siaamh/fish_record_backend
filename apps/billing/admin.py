"""Billing admin – plans, subscription lifecycle actions, payment audit."""

from django.contrib import admin
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from . import services
from .models import PaymentRecord, Plan, Subscription, SubscriptionLog, SystemSetting, WebhookEvent


@admin.register(SystemSetting)
class SystemSettingAdmin(admin.ModelAdmin):
    """Singleton form – edit the global trial length here."""

    list_display = ["trial_days", "trial_enabled", "updated_at"]
    fields = ["trial_days", "trial_enabled"]

    def has_add_permission(self, request):  # type: ignore[no-untyped-def]
        return not SystemSetting.objects.exists()

    def has_delete_permission(self, request, obj=None):  # type: ignore[no-untyped-def]
        return False


@admin.register(Plan)
class PlanAdmin(admin.ModelAdmin):
    list_display = [
        "name",
        "code",
        "price",
        "currency",
        "billing_interval",
        "max_users",
        "max_sales_per_month",
        "is_active",
        "sort_order",
    ]
    list_filter = ["is_active", "billing_interval"]
    search_fields = ["name", "code"]
    prepopulated_fields = {"code": ("name",)}


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = [
        "organization",
        "status",
        "plan",
        "trial_ends_at",
        "current_period_end",
        "cancel_at_period_end",
        "locked",
    ]
    list_filter = ["status", "plan"]
    search_fields = ["organization__name", "organization__slug"]
    actions = ["extend_trial_7_days", "extend_trial_28_days", "mark_expired", "activate_now"]
    fields = [
        "organization",
        "plan",
        "status",
        "trial_ends_at",
        "current_period_start",
        "current_period_end",
        "cancel_at_period_end",
        "cancelled_at",
    ]
    readonly_fields = ["organization", "cancelled_at"]

    @admin.display(boolean=True, description=_("লকড"))
    def locked(self, obj):  # type: ignore[no-untyped-def]
        return obj.locked

    @admin.action(description=_("ট্রায়াল ৭ দিন বাড়ান"))
    def extend_trial_7_days(self, request, queryset):  # type: ignore[no-untyped-def]
        for subscription in queryset:
            services.extend_trial(subscription, days=7)

    @admin.action(description=_("ট্রায়াল ২৮ দিন বাড়ান"))
    def extend_trial_28_days(self, request, queryset):  # type: ignore[no-untyped-def]
        for subscription in queryset:
            services.extend_trial(subscription, days=28)

    @admin.action(description=_("এখনই মেয়াদ শেষ করুন (lock)"))
    def mark_expired(self, request, queryset):  # type: ignore[no-untyped-def]
        for subscription in queryset:
            services.mark_expired(subscription)

    @admin.action(description=_("ম্যানুয়াল সক্রিয় করুন (এক মাস)"))
    def activate_now(self, request, queryset):  # type: ignore[no-untyped-def]
        for subscription in queryset:
            subscription.status = Subscription.Status.ACTIVE
            if subscription.plan_id:
                subscription.current_period_start = timezone.now()
                subscription.current_period_end = timezone.now() + subscription.plan.interval_delta
            subscription.cancel_at_period_end = False
            subscription.cancelled_at = None
            subscription.save()


@admin.register(SubscriptionLog)
class SubscriptionLogAdmin(admin.ModelAdmin):
    list_display = [
        "organization",
        "old_status",
        "new_status",
        "plan",
        "source",
        "task_name",
        "task_id",
        "periodic_task_name",
        "worker",
        "created_at",
    ]
    list_filter = ["new_status", "source"]
    search_fields = ["organization__name", "task_name", "task_id", "periodic_task_name", "worker"]
    readonly_fields = [f.name for f in SubscriptionLog._meta.fields]

    def has_add_permission(self, request):  # type: ignore[no-untyped-def]
        return False

    def has_delete_permission(self, request, obj=None):  # type: ignore[no-untyped-def]
        return False


@admin.register(PaymentRecord)
class PaymentRecordAdmin(admin.ModelAdmin):
    list_display = ["organization", "plan", "provider", "amount", "status", "tran_id", "created_at"]
    list_filter = ["status", "provider", "plan"]
    search_fields = ["tran_id", "session_key", "organization__name"]
    readonly_fields = [f.name for f in PaymentRecord._meta.fields]

    def has_add_permission(self, request):  # type: ignore[no-untyped-def]
        return False

    def has_delete_permission(self, request, obj=None):  # type: ignore[no-untyped-def]
        return False


@admin.register(WebhookEvent)
class WebhookEventAdmin(admin.ModelAdmin):
    list_display = ["provider", "event_key", "processed_at", "created_at"]
    list_filter = ["provider"]
    search_fields = ["event_key"]
    readonly_fields = [f.name for f in WebhookEvent._meta.fields]

    def has_add_permission(self, request):  # type: ignore[no-untyped-def]
        return False

    def has_delete_permission(self, request, obj=None):  # type: ignore[no-untyped-def]
        return False
