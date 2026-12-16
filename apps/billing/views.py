"""Billing views – plans, subscription status, checkout, mock gateway endpoints."""

from __future__ import annotations

import uuid

from django.utils.translation import gettext_lazy as _
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.exceptions import SubscriptionBlockedError
from apps.core.permissions import IsOrganizationOwner

from . import services
from .models import PaymentRecord, Plan, Subscription
from .serializers import (
    CheckoutSerializer,
    MockPaySerializer,
    PlanSerializer,
    SubscriptionSerializer,
)


def _error(code: str, message: str, fields: dict | None = None, http: int = 400):
    return Response(
        {"error": {"code": code, "message": message, "fields": fields or {}}},
        status=http,
    )


def _current_subscription(request) -> Subscription | None:
    membership = getattr(request.user, "membership", None)
    if membership is None:
        return None
    organization = membership.organization
    return getattr(organization, "subscription", None)


class PlanListView(APIView):
    """GET /api/v1/billing/plans/ – always available (paywall needs it)."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        qs = Plan.objects.filter(is_active=True)
        data = PlanSerializer(qs, many=True).data
        return Response({"count": len(data), "results": data})


class SubscriptionView(APIView):
    """GET /api/v1/billing/subscription/ – current subscription status."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        subscription = _current_subscription(request)
        if subscription is None:
            raise SubscriptionBlockedError()
        return Response(SubscriptionSerializer.for_subscription(subscription))


class SubscriptionCancelView(APIView):
    """POST /api/v1/billing/subscription/cancel/ – schedule cancellation at period end."""

    permission_classes = [IsAuthenticated, IsOrganizationOwner]

    def post(self, request):
        subscription = _current_subscription(request)
        if subscription is None:
            return _error("not_found", _("সাবস্ক্রিপশন পাওয়া যায়নি।"), http=status.HTTP_404_NOT_FOUND)
        if subscription.status != Subscription.Status.ACTIVE:
            return _error(
                "no_active_subscription",
                _("শুধুমাত্র সক্রিয় সাবস্ক্রিপশন বাতিল করা যায়।"),
                http=status.HTTP_400_BAD_REQUEST,
            )
        services.request_cancellation(subscription)
        return Response(SubscriptionSerializer.for_subscription(subscription))


class CheckoutView(APIView):
    """POST /api/v1/billing/checkout/ – initiate a gateway payment session."""

    permission_classes = [IsAuthenticated, IsOrganizationOwner]

    def post(self, request):
        serializer = CheckoutSerializer(data=request.data)
        if not serializer.is_valid():
            return _error(
                "validation_error",
                _("ইনপুট ডেটা সঠিক নয়।"),
                serializer.errors,
                status.HTTP_400_BAD_REQUEST,
            )
        try:
            plan = Plan.objects.get(pk=serializer.validated_data["plan_id"], is_active=True)
        except Plan.DoesNotExist:
            return _error("not_found", _("প্যাকেজ পাওয়া যায়নি।"), http=status.HTTP_404_NOT_FOUND)

        membership = request.user.membership  # type: ignore[union-attr]
        organization = membership.organization

        payment, session = services.start_checkout(organization=organization, plan=plan)
        payment_url = request.build_absolute_uri(session["payment_url"])
        return Response(
            {
                "payment_url": payment_url,
                "session_key": session["session_key"],
                "tran_id": payment.tran_id,
                "amount": str(payment.amount),
                "currency": payment.currency,
                "gateway": payment.provider,
            }
        )


class MockPayView(APIView):
    """
    POST /api/v1/billing/mock-pay/<session_key>/ – simulate the hosted checkout.

    Stands in for the gateway's redirect/IPN while BILLING_GATEWAY=mock: it
    resolves the pending payment and feeds the normal webhook pipeline.
    """

    permission_classes = [AllowAny]
    throttle_scope = "webhook"

    def post(self, request, session_key: str):
        serializer = MockPaySerializer(data=request.data)
        if not serializer.is_valid():
            return _error(
                "validation_error",
                _("ইনপুট ডেটা সঠিক নয়।"),
                serializer.errors,
                status.HTTP_400_BAD_REQUEST,
            )
        outcome = serializer.validated_data["outcome"]

        try:
            payment = PaymentRecord.objects.select_related("plan").get(
                session_key=session_key, status=PaymentRecord.Status.PENDING
            )
        except PaymentRecord.DoesNotExist:
            return _error("not_found", _("সেশন পাওয়া যায়নি।"), http=status.HTTP_404_NOT_FOUND)

        status_value = {"success": "SUCCESS", "failed": "FAILED", "cancelled": "CANCELLED"}[outcome]
        payload = {
            "provider": "mock",
            "tran_id": payment.tran_id,
            "status": status_value,
            "val_id": f"MOCKVAL-{uuid.uuid4().hex[:12].upper()}",
            "amount": str(payment.amount),
            "currency": payment.currency,
        }

        event, created = services.record_webhook_event(provider="mock", payload=payload)
        from .tasks import process_payment_event

        process_payment_event.apply_async(args=[event.pk])

        payment.refresh_from_db()
        return Response(
            {
                "status": "received",
                "payment_status": payment.status,
                "subscription": SubscriptionSerializer.for_subscription(
                    getattr(payment.organization, "subscription", None)
                ),
                "duplicate_event": not created,
            }
        )


class GatewayWebhookView(APIView):
    """POST /api/v1/webhooks/<provider>/ – gateway callback entry point."""

    permission_classes = [AllowAny]
    throttle_scope = "webhook"

    def post(self, request, provider: str):
        payload = (
            dict(request.data) if isinstance(request.data, dict) else {"raw": str(request.data)}
        )
        payload.setdefault("provider", provider)
        try:
            event, _created = services.record_webhook_event(provider=provider, payload=payload)
        except ValueError:
            return _error("invalid_payload", _("tran_id অথবা val_id প্রয়োজন।"))
        from .tasks import process_payment_event

        process_payment_event.apply_async(args=[event.pk])
        return Response({"status": "received"})
