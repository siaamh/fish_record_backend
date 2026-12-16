"""Billing serializers."""

from rest_framework import serializers

from .models import Plan, Subscription
from .services import subscription_summary


class PlanSerializer(serializers.ModelSerializer):
    class Meta:
        model = Plan
        fields = [
            "id",
            "code",
            "name",
            "price",
            "currency",
            "billing_interval",
            "max_users",
            "max_sales_per_month",
            "features",
            "is_active",
            "sort_order",
        ]


class SubscriptionSerializer(serializers.Serializer):
    """Serializes the subscription summary dict produced by services."""

    status = serializers.CharField()
    plan = serializers.CharField(allow_null=True)
    plan_name = serializers.CharField(allow_null=True)
    trial_ends_at = serializers.DateTimeField(allow_null=True)
    current_period_start = serializers.DateTimeField(allow_null=True)
    current_period_end = serializers.DateTimeField(allow_null=True)
    cancel_at_period_end = serializers.BooleanField()
    locked = serializers.BooleanField()
    days_remaining = serializers.IntegerField(allow_null=True)

    @classmethod
    def for_subscription(cls, subscription: Subscription | None) -> dict:
        return subscription_summary(subscription)


class CheckoutSerializer(serializers.Serializer):
    plan_id = serializers.IntegerField()


class MockPaySerializer(serializers.Serializer):
    outcome = serializers.ChoiceField(choices=["success", "failed", "cancelled"], default="success")
