"""Notification serializers."""

from rest_framework import serializers

from .models import Announcement, Notification


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = [
            "id",
            "kind",
            "code",
            "title",
            "body",
            "severity",
            "action_url",
            "data",
            "organization",
            "is_read",
            "read_at",
            "created_at",
        ]
        read_only_fields = fields


class AnnouncementSerializer(serializers.ModelSerializer):
    class Meta:
        model = Announcement
        fields = [
            "id",
            "title",
            "body",
            "severity",
            "is_published",
            "publish_at",
            "expires_at",
            "created_at",
        ]
        read_only_fields = ["id", "created_at"]
