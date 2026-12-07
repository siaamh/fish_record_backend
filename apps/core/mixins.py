"""View mixins shared across apps."""
from __future__ import annotations

from rest_framework.request import Request


class TenantQuerysetMixin:
    """
    Restricts querysets to the current user's organization.

    Requires the view to define `tenant_field = "organization"` (default).
    """

    tenant_field: str = "organization"

    def get_queryset(self):  # type: ignore[override]
        qs = super().get_queryset()  # type: ignore[misc]
        request: Request = self.request  # type: ignore[attr-defined]
        organization = request.user.membership.organization  # type: ignore[union-attr]
        return qs.filter(**{self.tenant_field: organization})
