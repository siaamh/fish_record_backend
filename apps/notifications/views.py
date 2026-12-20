"""Notification views – always reachable (never gated by the subscription lock)."""

from __future__ import annotations

from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.pagination import StandardPageNumberPagination

from .models import Notification
from .serializers import NotificationSerializer


class NotificationListView(APIView):
    """GET /api/v1/notifications/ — the current user's notification feed."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        qs = Notification.objects.filter(recipient=request.user).order_by("-created_at")

        is_read = request.query_params.get("is_read")
        if is_read is not None:
            qs = qs.filter(is_read=is_read.lower() == "true")

        kind = request.query_params.get("kind")
        if kind:
            qs = qs.filter(kind=kind)

        code = request.query_params.get("code")
        if code:
            qs = qs.filter(code=code)

        paginator = StandardPageNumberPagination()
        page = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response(NotificationSerializer(page, many=True).data)


class UnreadCountView(APIView):
    """GET /api/v1/notifications/unread-count/ — badge counter for the app."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(
            {"count": Notification.objects.filter(recipient=request.user, is_read=False).count()}
        )


class MarkReadView(APIView):
    """POST /api/v1/notifications/{id}/read/ — mark one notification read."""

    permission_classes = [IsAuthenticated]

    def post(self, request, pk=None):
        try:
            notification = Notification.objects.get(pk=pk, recipient=request.user)
        except Notification.DoesNotExist:
            return Response(
                {
                    "error": {
                        "code": "not_found",
                        "message": _("নোটিফিকেশন পাওয়া যায়নি।"),
                        "fields": {},
                    }
                },
                status=status.HTTP_404_NOT_FOUND,
            )
        if not notification.is_read:
            notification.is_read = True
            notification.read_at = timezone.now()
            notification.save(update_fields=["is_read", "read_at", "updated_at"])
        return Response(NotificationSerializer(notification).data)


class MarkAllReadView(APIView):
    """POST /api/v1/notifications/read-all/ — clear the whole badge."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        updated = Notification.objects.filter(recipient=request.user, is_read=False).update(
            is_read=True, read_at=timezone.now()
        )
        return Response({"updated": updated})
