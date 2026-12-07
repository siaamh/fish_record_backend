"""Tenant-scoped manager / queryset used by all business models."""
from __future__ import annotations

from django.db import models


class TenantScopedQuerySet(models.QuerySet):
    """QuerySet that can be filtered to a specific organization."""

    def for_organization(self, organization) -> "TenantScopedQuerySet":  # type: ignore[return]
        return self.filter(organization=organization)


class TenantScopedManager(models.Manager):
    """Manager that returns a TenantScopedQuerySet."""

    def get_queryset(self) -> TenantScopedQuerySet:
        return TenantScopedQuerySet(self.model, using=self._db)

    def for_organization(self, organization) -> TenantScopedQuerySet:
        return self.get_queryset().for_organization(organization)
