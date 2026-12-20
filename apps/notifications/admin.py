"""Notifications admin – company announcements + notification audit."""

from django.contrib import admin
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .models import Announcement, Notification
from .tasks import broadcast_announcement


@admin.register(Announcement)
class AnnouncementAdmin(admin.ModelAdmin):
    """Company-wide messages authored and broadcast from here."""

    list_display = [
        "title",
        "severity",
        "is_published",
        "publish_at",
        "expires_at",
        "broadcasted_at",
    ]
    list_filter = ["severity", "is_published"]
    search_fields = ["title", "body"]
    actions = ["broadcast_now"]
    fields = ["title", "body", "severity", "is_published", "publish_at", "expires_at"]

    @admin.action(description=_("এখনই সম্প্রচার করুন (broadcast to all users)"))
    def broadcast_now(self, request, queryset):  # type: ignore[no-untyped-def]
        queued = 0
        for announcement in queryset.filter(is_published=True):
            if announcement.broadcasted_at is None and announcement.in_publish_window:
                broadcast_announcement.apply_async(args=[announcement.pk])
                announcement.broadcasted_at = timezone.now()
                announcement.save(update_fields=["broadcasted_at"])
                queued += 1
        self.message_user(request, _(f"{queued} টি ঘোষণা সম্প্রচার করা হয়েছে।"))


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = [
        "recipient",
        "code",
        "kind",
        "severity",
        "is_read",
        "organization",
        "created_at",
    ]
    list_filter = ["kind", "severity", "is_read", "code"]
    search_fields = ["recipient__email", "title", "body"]
    readonly_fields = [f.name for f in Notification._meta.fields]

    def has_add_permission(self, request):  # type: ignore[no-untyped-def]
        return False

    def has_delete_permission(self, request, obj=None):  # type: ignore[no-untyped-def]
        return False
