"""Consistent error response format for the entire API.

All errors follow:
  {"error": {"code": "...", "message": "...", "fields": {...}}}
"""
from django.utils.translation import gettext_lazy as _
from rest_framework import status
from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.views import exception_handler


def custom_exception_handler(exc: Exception, context: dict) -> Response | None:
    """Wrap DRF default handler output in our standard error envelope."""
    response = exception_handler(exc, context)

    if response is not None:
        code = getattr(exc, "default_code", "error")
        message = str(exc.detail) if hasattr(exc, "detail") else str(exc)  # type: ignore[union-attr]
        fields: dict = {}

        # Flatten field-level validation errors
        if hasattr(exc, "detail") and isinstance(exc.detail, dict):  # type: ignore[union-attr]
            fields = {k: str(v[0]) if isinstance(v, list) else str(v) for k, v in exc.detail.items()}  # type: ignore[union-attr]
            message = "Validation error."  # generic; front-end inspects fields
            code = "validation_error"
        elif hasattr(exc, "detail") and isinstance(exc.detail, list):  # type: ignore[union-attr]
            message = str(exc.detail[0]) if exc.detail else str(exc)  # type: ignore[union-attr]

        response.data = {
            "error": {
                "code": code,
                "message": message,
                "fields": fields,
            }
        }

    return response


class SubscriptionBlockedError(APIException):
    status_code = status.HTTP_402_PAYMENT_REQUIRED
    default_detail = _("সক্রিয় সাবস্ক্রিপশন প্রয়োজন।")
    default_code = "subscription_required"


class PlanLimitExceededError(APIException):
    status_code = status.HTTP_402_PAYMENT_REQUIRED
    default_detail = _("পরিকল্পনার সীমা অতিক্রম করেছে।")
    default_code = "plan_limit_exceeded"


class TenantPermissionDenied(APIException):
    status_code = status.HTTP_403_FORBIDDEN
    default_detail = _("এই তথ্যে আপনার অ্যাক্সেস নেই।")
    default_code = "tenant_permission_denied"
