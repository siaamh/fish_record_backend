"""Trading URLs."""
from django.urls import include, path
from rest_framework.routers import DefaultRouter
from rest_framework_nested import routers

from .views import (
    AdditionalCostViewSet,
    OrganizationConfigView,
    PartyViewSet,
    SaleViewSet,
    TransactionViewSet,
)

app_name = "trading"

router = DefaultRouter()
router.register("parties", PartyViewSet, basename="party")
router.register("sales", SaleViewSet, basename="sale")
router.register("transactions", TransactionViewSet, basename="transaction")
router.register("costs", AdditionalCostViewSet, basename="cost")

# Nested: /api/v1/parties/{party_pk}/transactions/
parties_router = routers.NestedDefaultRouter(router, "parties", lookup="party")
parties_router.register("transactions", TransactionViewSet, basename="party-transaction")

urlpatterns = [
    path("", include(router.urls)),
    path("", include(parties_router.urls)),
    path("config/", OrganizationConfigView.as_view(), name="config"),
]
