"""Trading views."""
from decimal import Decimal

from django.db import models
from django.utils.translation import gettext_lazy as _
from rest_framework import filters, status
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import ModelViewSet, ReadOnlyModelViewSet

from apps.core.mixins import TenantQuerysetMixin
from apps.core.pagination import StandardPageNumberPagination
from apps.core.permissions import IsOrganizationOwner, IsOwnerOrManager
from apps.tenants.models import AdditionalCost, OrganizationConfig

from .models import Party, Product, Sale, Transaction
from .serializers import (
    AdditionalCostSerializer,
    OrganizationConfigSerializer,
    PartySerializer,
    ProductSerializer,
    SaleSerializer,
    SellerPrintoutSaleSerializer,
    TransactionSerializer,
    TransactionCreateSerializer,
)


# ---------------------------------------------------------------------------
# Parties
# ---------------------------------------------------------------------------

class PartyViewSet(TenantQuerysetMixin, ModelViewSet):
    """
    list:           GET   /api/v1/parties/
    create:         POST  /api/v1/parties/
    retrieve:       GET   /api/v1/parties/{id}/
    partial_update: PATCH /api/v1/parties/{id}/
    ledger:         GET   /api/v1/parties/{id}/ledger/
    """

    queryset = Party.objects.all()
    serializer_class = PartySerializer
    pagination_class = StandardPageNumberPagination
    filter_backends = [filters.SearchFilter]
    search_fields = ["name", "phone"]
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        qs = super().get_queryset()

        party_type = self.request.query_params.get("type")
        if party_type in (Party.Type.SELLER, Party.Type.BUYER):
            qs = qs.filter(type=party_type)

        is_active = self.request.query_params.get("is_active")
        if is_active is not None:
            qs = qs.filter(is_active=is_active.lower() == "true")

        return qs

    def get_permissions(self):
        if self.action in ("create", "partial_update"):
            return [IsOwnerOrManager()]
        return [IsAuthenticated()]

    def perform_create(self, serializer):
        organization = self.request.user.membership.organization
        serializer.save(organization=organization)

    @action(detail=True, methods=["get"], url_path="ledger")
    def ledger(self, request, pk=None):
        """GET /api/v1/parties/{id}/ledger/"""
        party = self.get_object()

        entries = []
        date_from = request.query_params.get("date_from")
        date_to = request.query_params.get("date_to")

        # Sales where this party is the seller
        sales_qs = Sale.objects.filter(
            organization=party.organization,
            seller=party,
            is_cancelled=False,
        ).select_related("product").order_by("sale_date", "created_at")

        if date_from:
            sales_qs = sales_qs.filter(sale_date__gte=date_from)
        if date_to:
            sales_qs = sales_qs.filter(sale_date__lte=date_to)

        for sale in sales_qs:
            entries.append({
                "entry_type": "sale",
                "date": str(sale.sale_date),
                "description": f"{sale.product.name} — {sale.quantity} kg",
                "amount": str(sale.total),
                "running_balance": None,
            })

        # Payments for this party (Payment model added in a later deliverable)
        try:
            from apps.trading.models import Payment  # noqa: PLC0415
            payments_qs = Payment.objects.filter(
                organization=party.organization, party=party,
            ).order_by("payment_date", "created_at")
            if date_from:
                payments_qs = payments_qs.filter(payment_date__gte=date_from)
            if date_to:
                payments_qs = payments_qs.filter(payment_date__lte=date_to)
            for payment in payments_qs:
                entries.append({
                    "entry_type": "payment",
                    "date": str(payment.payment_date),
                    "description": payment.reference_note or str(_("পরিশোধ")),
                    "amount": str(-abs(payment.amount)),
                    "running_balance": None,
                })
        except Exception:
            pass

        entries.sort(key=lambda e: e["date"])

        balance = Decimal("0")
        for entry in entries:
            balance += Decimal(entry["amount"])
            entry["running_balance"] = str(balance.quantize(Decimal("0.01")))

        paginator = StandardPageNumberPagination()
        page = paginator.paginate_queryset(entries, request)
        return paginator.get_paginated_response(page)


# ---------------------------------------------------------------------------
# Sales
# ---------------------------------------------------------------------------

class SaleViewSet(TenantQuerysetMixin, ModelViewSet):
    """
    list:     GET  /api/v1/sales/
    create:   POST /api/v1/sales/
    retrieve: GET  /api/v1/sales/{id}/
    cancel:   POST /api/v1/sales/{id}/cancel/
    seller_printout: GET /api/v1/sales/seller-printout/
    """

    queryset = Sale.objects.all()  # required by TenantQuerysetMixin; filtered in get_queryset
    serializer_class = SaleSerializer
    pagination_class = StandardPageNumberPagination
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Sale.objects.none()
        qs = super().get_queryset().select_related(
            "seller", "buyer", "product", "created_by"
        )

        params = self.request.query_params

        seller = params.get("seller")
        if seller:
            qs = qs.filter(seller_id=seller)

        buyer = params.get("buyer")
        if buyer:
            qs = qs.filter(buyer_id=buyer)

        product = params.get("product")
        if product:
            qs = qs.filter(product_id=product)

        date_from = params.get("date_from")
        if date_from:
            qs = qs.filter(sale_date__gte=date_from)

        date_to = params.get("date_to")
        if date_to:
            qs = qs.filter(sale_date__lte=date_to)

        is_cancelled = params.get("is_cancelled")
        if is_cancelled is not None:
            qs = qs.filter(is_cancelled=is_cancelled.lower() == "true")

        shift = params.get("shift")
        if shift:
            qs = qs.filter(shift=shift)

        return qs

    def get_permissions(self):
        if self.action == "cancel":
            return [IsOwnerOrManager()]
        if self.action == "partial_update":
            return [IsOwnerOrManager()]
        return [IsAuthenticated()]

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        ctx["organization"] = self.request.user.membership.organization
        return ctx

    def perform_create(self, serializer):
        organization = self.request.user.membership.organization
        serializer.save(organization=organization, created_by=self.request.user)

    # ------------------------------------------------------------------
    # Custom actions
    # ------------------------------------------------------------------

    @action(detail=False, methods=["get"], url_path="seller-printout")
    def seller_printout(self, request):
        """
        GET /api/v1/sales/seller-printout/

        Required params:
          seller  — seller party ID
          date    — YYYY-MM-DD

        Optional filters (use one):
          sale_ids   — comma-separated sale IDs, e.g. sale_ids=1,2,3
                       Returns only those specific sales (must belong to seller+date).
          time_from  — HH:MM  filter by created_at time range
          time_to    — HH:MM  (used together with time_from)
        """
        seller_id = request.query_params.get("seller")
        date = request.query_params.get("date")

        errors = {}
        if not seller_id:
            errors["seller"] = _("এই ক্ষেত্রটি আবশ্যক।")
        if not date:
            errors["date"] = _("এই ক্ষেত্রটি আবশ্যক।")
        if errors:
            return Response(
                {"error": {"code": "missing_params", "message": _("প্রয়োজনীয় প্যারামিটার নেই।"), "fields": errors}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        organization = request.user.membership.organization

        try:
            seller = Party.objects.get(pk=seller_id, organization=organization, type=Party.Type.SELLER)
        except Party.DoesNotExist:
            return Response(
                {"error": {"code": "not_found", "message": _("বিক্রেতা পাওয়া যায়নি।"), "fields": {}}},
                status=status.HTTP_404_NOT_FOUND,
            )

        sales = Sale.objects.filter(
            organization=organization,
            seller=seller,
            sale_date=date,
            is_cancelled=False,
        ).select_related("buyer", "product").order_by("created_at")

        # --- optional: filter by shift ---
        shift = request.query_params.get("shift")
        if shift:
            sales = sales.filter(shift=shift)

        # --- optional: filter by specific sale IDs ---
        sale_ids_param = request.query_params.get("sale_ids")
        if sale_ids_param:
            try:
                id_list = [int(i.strip()) for i in sale_ids_param.split(",") if i.strip()]
            except ValueError:
                return Response(
                    {"error": {"code": "invalid_params", "message": _("sale_ids অবশ্যই কমা-বিচ্ছিন্ন সংখ্যা হতে হবে।"), "fields": {}}},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            sales = sales.filter(pk__in=id_list)

        # --- optional: filter by time window (based on created_at) ---
        time_from = request.query_params.get("time_from")  # e.g. "06:00"
        time_to = request.query_params.get("time_to")      # e.g. "12:00"
        if time_from:
            sales = sales.filter(created_at__time__gte=time_from)
        if time_to:
            sales = sales.filter(created_at__time__lte=time_to)

        # Evaluate once — used for both serialization and aggregation
        sales = list(sales)

        sale_data = SellerPrintoutSaleSerializer(sales, many=True).data

        gross = sum((s.total for s in sales), Decimal("0"))
        commission = sum((s.commission for s in sales), Decimal("0"))
        additional_costs = sum((s.additional_costs_total for s in sales), Decimal("0"))
        net = sum((s.net_to_seller for s in sales), Decimal("0"))
        qty = sum((s.quantity for s in sales), Decimal("0"))

        return Response({
            "seller": {
                "id": seller.pk,
                "name": seller.name,
                "phone": seller.phone,
            },
            "date": date,
            "shift": shift or "all",
            "sales": sale_data,
            "totals": {
                "gross_total": str(gross),
                "commission_total": str(commission),
                "additional_costs_total": str(additional_costs),
                "net_total": str(net),
                "total_quantity_kg": str(qty),
            },
        })

    @action(detail=True, methods=["post"], url_path="cancel")
    def cancel(self, request, pk=None):
        """POST /api/v1/sales/{id}/cancel/"""
        sale = self.get_object()

        if sale.is_cancelled:
            return Response(
                {"error": {"code": "already_cancelled", "message": _("এই বিক্রয়টি ইতিমধ্যে বাতিল করা হয়েছে।"), "fields": {}}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        sale.cancel(cancelled_by=request.user)
        serializer = self.get_serializer(sale)
        return Response(serializer.data)


# ---------------------------------------------------------------------------
# Transactions
# ---------------------------------------------------------------------------

class TransactionViewSet(TenantQuerysetMixin, ModelViewSet):
    """
    GET  /api/v1/parties/{party_id}/transactions/        — list all entries for a party
    POST /api/v1/parties/{party_id}/transactions/        — record a payment/adjustment
    GET  /api/v1/parties/{party_id}/transactions/{id}/   — retrieve one entry
    GET  /api/v1/transactions/                           — list all transactions (all parties)
    """

    queryset = Transaction.objects.all()
    pagination_class = StandardPageNumberPagination
    tenant_field = "organization"
    http_method_names = ["get", "post", "head", "options"]

    def get_serializer_class(self):
        if self.request.method == "POST":
            return TransactionCreateSerializer
        return TransactionSerializer

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsOwnerOrManager()]
        return [IsAuthenticated()]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Transaction.objects.none()

        qs = super().get_queryset().select_related("party", "sale", "created_by")

        # If accessed via nested /parties/{party_id}/transactions/
        party_id = self.kwargs.get("party_pk") or self.request.query_params.get("party")
        if party_id:
            qs = qs.filter(party_id=party_id)

        # Filters
        params = self.request.query_params
        entry_type = params.get("entry_type")
        if entry_type:
            qs = qs.filter(entry_type=entry_type)

        date_from = params.get("date_from")
        if date_from:
            qs = qs.filter(date__gte=date_from)

        date_to = params.get("date_to")
        if date_to:
            qs = qs.filter(date__lte=date_to)

        return qs.order_by("date", "created_at")

    def list(self, request, *args, **kwargs):
        """Override list to inject running_balance onto each entry."""
        qs = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(qs)
        entries = page if page is not None else qs

        # Compute running balance
        balance = Decimal("0")
        for entry in entries:
            balance += entry.amount
            entry._running_balance = str(balance.quantize(Decimal("0.01")))

        serializer = TransactionSerializer(entries, many=True, context=self.get_serializer_context())
        if page is not None:
            return self.get_paginated_response(serializer.data)
        return Response(serializer.data)

    def perform_create(self, serializer):
        organization = self.request.user.membership.organization
        party_id = self.kwargs.get("party_pk") or self.request.data.get("party")

        # Validate party belongs to org
        try:
            party = Party.objects.get(pk=party_id, organization=organization)
        except Party.DoesNotExist:
            from rest_framework.exceptions import ValidationError
            raise ValidationError({"party": "পক্ষটি পাওয়া যায়নি।"})

        entry_type = serializer.validated_data.get("entry_type", Transaction.EntryType.PAYMENT)

        instance = serializer.save(
            organization=organization,
            party=party,
            entry_type=entry_type,
            created_by=self.request.user,
        )

        # Update party balance: positive amount increases credit for sellers,
        # decreases debit (clears debt) for buyers
        if party.type == Party.Type.SELLER:
            Party.objects.filter(pk=party.pk).update(credit=models.F("credit") + instance.amount)
        else:
            Party.objects.filter(pk=party.pk).update(debit=models.F("debit") - instance.amount)


# ---------------------------------------------------------------------------
# Organization Config — commission rate (owner only)
# ---------------------------------------------------------------------------

class OrganizationConfigView(APIView):
    """
    GET  /api/v1/config/   — retrieve commission rate
    PATCH /api/v1/config/  — update commission rate (owner only)
    """

    def get_permissions(self):
        if self.request.method == "PATCH":
            return [IsOrganizationOwner()]
        return [IsOwnerOrManager()]

    def _get_or_create_config(self, organization):
        config, _ = OrganizationConfig.objects.get_or_create(
            organization=organization,
            defaults={"commission_rate": 0},
        )
        return config

    def get(self, request):
        config = self._get_or_create_config(request.user.membership.organization)
        return Response(OrganizationConfigSerializer(config).data)

    def patch(self, request):
        config = self._get_or_create_config(request.user.membership.organization)
        serializer = OrganizationConfigSerializer(config, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(
            {"error": {"code": "validation_error", "message": "Invalid data.", "fields": serializer.errors}},
            status=status.HTTP_400_BAD_REQUEST,
        )


# ---------------------------------------------------------------------------
# Additional Costs (owner/manager)
# ---------------------------------------------------------------------------

class AdditionalCostViewSet(TenantQuerysetMixin, ModelViewSet):
    """
    GET    /api/v1/costs/        — list all additional costs
    POST   /api/v1/costs/        — create a cost
    GET    /api/v1/costs/{id}/   — retrieve
    PATCH  /api/v1/costs/{id}/   — update
    DELETE /api/v1/costs/{id}/   — delete
    """

    queryset = AdditionalCost.objects.all()
    serializer_class = AdditionalCostSerializer
    tenant_field = "organization"
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_permissions(self):
        if self.action in ("create", "partial_update", "destroy"):
            return [IsOwnerOrManager()]
        return [IsAuthenticated()]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return AdditionalCost.objects.none()
        return super().get_queryset()

    def perform_create(self, serializer):
        serializer.save(organization=self.request.user.membership.organization)
