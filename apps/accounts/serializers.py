"""Auth serializers."""

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils.text import slugify
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework_simplejwt.tokens import RefreshToken

from apps.billing.services import (
    create_trial_subscription,
    subscription_summary,
)
from apps.notifications.services import notify, unread_count
from apps.tenants.models import Membership, Organization

User = get_user_model()


class CustomTokenObtainPairSerializer(TokenObtainPairSerializer):
    """Add user info (and subscription lock state) to the token response."""

    def validate(self, attrs):
        data = super().validate(attrs)
        data["user"] = {
            "id": self.user.pk,
            "email": self.user.email,
            "full_name": self.user.full_name,
        }
        membership = getattr(self.user, "membership", None)
        subscription = (
            getattr(membership.organization, "subscription", None) if membership else None
        )
        data["subscription"] = subscription_summary(subscription)
        data["unread_notifications"] = unread_count(self.user)
        return data


class RegisterSerializer(serializers.Serializer):
    """Register a new owner together with their organization."""

    email = serializers.EmailField()
    full_name = serializers.CharField(max_length=255)
    password = serializers.CharField(write_only=True, min_length=8)
    org_name = serializers.CharField(max_length=255, label=_("প্রতিষ্ঠানের নাম"))
    address = serializers.CharField(required=False, allow_blank=True, default="", label=_("ঠিকানা"))
    postal_code = serializers.CharField(
        max_length=20, required=False, allow_blank=True, default="", label=_("পোস্টাল কোড")
    )

    def validate_email(self, value):
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError(_("এই ইমেইল ঠিকানা ইতিমধ্যে ব্যবহৃত হয়েছে।"))
        return value.lower()

    @transaction.atomic
    def create(self, validated_data):
        org_name = validated_data.pop("org_name")
        address = validated_data.pop("address", "")
        postal_code = validated_data.pop("postal_code", "")

        user = User.objects.create_user(
            email=validated_data["email"],
            password=validated_data["password"],
            full_name=validated_data["full_name"],
        )

        # Generate a unique slug from org name
        base_slug = slugify(org_name) or "org"
        slug = base_slug
        counter = 1
        while Organization.objects.filter(slug=slug).exists():
            slug = f"{base_slug}-{counter}"
            counter += 1

        organization = Organization.objects.create(
            name=org_name, slug=slug, address=address, postal_code=postal_code
        )
        Membership.objects.create(user=user, organization=organization, role=Membership.Role.OWNER)

        # Trial subscription – 28 days by default (admin editable via SystemSetting)
        subscription = create_trial_subscription(organization)

        # Welcome notification (deduped per user)
        notify(
            recipient=user,
            organization=organization,
            code="welcome_trial",
            dedupe_key=f"welcome_trial:{user.pk}",
        )

        # Build token pair for immediate login
        refresh = RefreshToken.for_user(user)
        return {
            "access": str(refresh.access_token),
            "refresh": str(refresh),
            "user": {
                "id": user.pk,
                "email": user.email,
                "full_name": user.full_name,
            },
            "subscription": subscription_summary(subscription),
            "unread_notifications": unread_count(user),
        }
