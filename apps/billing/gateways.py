"""Payment gateway abstraction.

BILLING_GATEWAY=mock   – always-succeeds sandbox used for development/testing.
BILLING_GATEWAY=sslcommerz – future drop-in (same interface).
"""

from __future__ import annotations

import uuid
from typing import Any

from django.conf import settings


class GatewayError(Exception):
    """Raised when a gateway session cannot be created or verified."""


class BaseGateway:
    """Interface every payment gateway must implement."""

    code: str = "base"

    def create_session(
        self, *, tran_id: str, amount: Any, currency: str, plan_code: str, org_name: str
    ) -> dict:
        """Return {'session_key': str, 'payment_url': str (relative path)}."""
        raise NotImplementedError

    def verify(self, payload: dict) -> dict:
        """Return {'success': bool, 'val_id': str | None, 'status': str}."""
        raise NotImplementedError


class MockGateway(BaseGateway):
    """Local gateway that never talks to an external service.

    The returned `payment_url` points at the mock-pay endpoint, which simulates
    the hosted checkout page and fires the same webhook pipeline a real gateway
    would (see views.MockPayView).
    """

    code = "mock"

    def create_session(
        self, *, tran_id: str, amount: Any, currency: str, plan_code: str, org_name: str
    ) -> dict:
        session_key = uuid.uuid4().hex
        return {
            "session_key": session_key,
            "payment_url": f"/api/v1/billing/mock-pay/{session_key}/",
        }

    def verify(self, payload: dict) -> dict:
        # The mock gateway is trusted by construction; "verification" is a
        # mapping of the simulated outcome onto the normalised result shape.
        status = str(payload.get("status", "")).upper()
        success = status == "SUCCESS"
        return {
            "success": success,
            "val_id": payload.get("val_id"),
            "status": "succeeded"
            if success
            else ("cancelled" if status == "CANCELLED" else "failed"),
        }


_GATEWAYS: dict[str, BaseGateway] = {"mock": MockGateway()}


def get_gateway() -> BaseGateway:
    code = getattr(settings, "BILLING_GATEWAY", "mock")
    gateway = _GATEWAYS.get(code)
    if gateway is None:
        raise GatewayError(f"Unknown billing gateway: {code}")
    return gateway
