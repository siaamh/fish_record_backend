"""Billing URLs."""

from django.urls import path

from .views import (
    CheckoutView,
    MockPayView,
    PlanListView,
    SubscriptionCancelView,
    SubscriptionView,
)

app_name = "billing"

urlpatterns = [
    path("plans/", PlanListView.as_view(), name="plans"),
    path("subscription/", SubscriptionView.as_view(), name="subscription"),
    path("subscription/cancel/", SubscriptionCancelView.as_view(), name="subscription-cancel"),
    path("checkout/", CheckoutView.as_view(), name="checkout"),
    path("mock-pay/<str:session_key>/", MockPayView.as_view(), name="mock-pay"),
]
