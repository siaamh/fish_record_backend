"""Shared abstract base models."""
import uuid

from django.db import models
from django.utils.translation import gettext_lazy as _


class TimeStampedModel(models.Model):
    """Abstract model that adds created_at and updated_at fields."""

    created_at = models.DateTimeField(_("তৈরির সময়"), auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(_("পরিবর্তনের সময়"), auto_now=True)

    class Meta:
        abstract = True


class UUIDModel(models.Model):
    """Abstract model using UUID as primary key."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        abstract = True


class TimeStampedUUIDModel(UUIDModel, TimeStampedModel):
    """Convenience mixin: UUID pk + timestamps."""

    class Meta:
        abstract = True
