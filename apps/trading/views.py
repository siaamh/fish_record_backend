"""Trading views."""
from decimal import Decimal
from typing import Any

from django.db import models
from django.utils.translation import gettext_lazy as _
from rest_framework import filters, status
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import ModelViewSet

from apps.billing.services import assert_sale_allowed
from apps.core.mixins import TenantQuerysetMixin
from apps.core.pagination import StandardPageNumberPagination
from apps.core.permissions import HasActiveSubscription, IsOrganizationOwner, IsOwnerOrManager
from apps.tenants.models import AdditionalCost, OrganizationConfig

from .models import (
    Party,
    Sale,
    SavedSlip,
    ShiftCost,
    Transaction,
    build_additional_costs_breakdown,
)
from .serializers import (
    AdditionalCostSerializer,
    BulkShiftCostSerializer,
    OrganizationConfigSerializer,
    PartyDetailSerializer,
    PartySerializer,
    SaleSerializer,
    SavedSlipSerializer,
    SellerPrintoutSaleSerializer,
    ShiftCostSerializer,
    TransactionCreateSerializer,
    TransactionSerializer,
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

    def get_serializer_class(self):
        if self.action == "retrieve":
            return PartyDetailSerializer
        return PartySerializer

    _DB_ORDERINGS = {"name", "-name", "credit", "-credit", "debit", "-debit", "created_at", "-created_at"}
    _SHIFT_ORDERINGS = {"total_shifts", "-total_shifts", "shift", "-shift"}

    def get_queryset(self):
        qs = super().get_queryset()

        params = self.request.query_params
        party_type = params.get("type")
        if party_type in (Party.Type.SELLER, Party.Type.BUYER):
            qs = qs.filter(type=party_type)

        is_active = params.get("is_active")
        if is_active is not None:
            qs = qs.filter(is_active=is_active.lower() == "true")

        party_param = params.get("party")
        if party_param:
            try:
                party_ids = [int(i.strip()) for i in party_param.split(",") if i.strip()]
            except ValueError:
                return qs.none()
            if party_ids:
                qs = qs.filter(pk__in=party_ids)

        shift = params.get("shift")
        date = params.get("date")
        date_from = params.get("date_from")
        date_to = params.get("date_to")
        if shift or date or date_from or date_to:
            org = self.request.user.membership.organization
            sale_qs = Sale.objects.filter(
                organization=org,
                is_cancelled=False,
            )
            if shift:
                sale_qs = sale_qs.filter(shift=shift)
            if date:
                sale_qs = sale_qs.filter(sale_date=date)
            if date_from:
                sale_qs = sale_qs.filter(sale_date__gte=date_from)
            if date_to:
                sale_qs = sale_qs.filter(sale_date__lte=date_to)
            qs = qs.filter(
                (
                    models.Q(type=Party.Type.SELLER)
                    & models.Q(pk__in=sale_qs.filter(seller_id__isnull=False).values("seller_id"))
                )
                | (
                    models.Q(type=Party.Type.BUYER)
                    & models.Q(pk__in=sale_qs.filter(buyer_id__isnull=False).values("buyer_id"))
                )
            )

        ordering = params.get("ordering", "").strip()
        if ordering in self._DB_ORDERINGS:
            qs = qs.order_by(ordering, "name", "id")

        return qs

    def _annotate_party_shifts(self, parties, request):
        """Attach _total_shifts and _shift_names in at most 2 queries (no N+1)."""
        parties = list(parties)
        if not parties:
            return parties

        org = request.user.membership.organization
        params = request.query_params
        date = params.get("date")
        date_from = params.get("date_from")
        date_to = params.get("date_to")
        shift = params.get("shift")

        seller_ids = [p.pk for p in parties if p.type == Party.Type.SELLER]
        buyer_ids = [p.pk for p in parties if p.type == Party.Type.BUYER]

        base_qs = Sale.objects.filter(
            organization=org,
            is_cancelled=False,
        ).exclude(shift="")
        if date:
            base_qs = base_qs.filter(sale_date=date)
        if date_from:
            base_qs = base_qs.filter(sale_date__gte=date_from)
        if date_to:
            base_qs = base_qs.filter(sale_date__lte=date_to)
        if shift:
            base_qs = base_qs.filter(shift=shift)

        batches_by_party: dict[int, set[tuple[Any, str]]] = {}
        names_by_party: dict[int, set[str]] = {}

        if seller_ids:
            for row in (
                base_qs.filter(seller_id__in=seller_ids)
                .values("seller_id", "sale_date", "shift")
                .distinct()
            ):
                pid = row["seller_id"]
                batches_by_party.setdefault(pid, set()).add((row["sale_date"], row["shift"]))
                names_by_party.setdefault(pid, set()).add(row["shift"])

        if buyer_ids:
            for row in (
                base_qs.filter(buyer_id__in=buyer_ids)
                .values("buyer_id", "sale_date", "shift")
                .distinct()
            ):
                pid = row["buyer_id"]
                batches_by_party.setdefault(pid, set()).add((row["sale_date"], row["shift"]))
                names_by_party.setdefault(pid, set()).add(row["shift"])

        for party in parties:
            party._total_shifts = len(batches_by_party.get(party.pk, ()))
            party._shift_names = sorted(names_by_party.get(party.pk, ()))

        return parties

    @staticmethod
    def _sort_parties_by_shift(parties, ordering: str):
        if ordering == "total_shifts":
            return sorted(parties, key=lambda p: (p._total_shifts, p.name.lower(), p.pk))
        if ordering == "-total_shifts":
            return sorted(parties, key=lambda p: (-p._total_shifts, p.name.lower(), p.pk))

        without_shift = sorted(
            [p for p in parties if not p._shift_names],
            key=lambda p: (p.name.lower(), p.pk),
        )
        if ordering == "shift":
            with_shift = sorted(
                [p for p in parties if p._shift_names],
                key=lambda p: (p._shift_names[0].lower(), p.name.lower(), p.pk),
            )
            return with_shift + without_shift

        # "-shift": reverse shift name while keeping parties with no shift last
        with_shift = sorted(
            [p for p in parties if p._shift_names],
            key=lambda p: (p.name.lower(), p.pk),
        )
        with_shift.sort(key=lambda p: p._shift_names[0].lower(), reverse=True)
        return with_shift + without_shift

    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())
        ordering = request.query_params.get("ordering", "").strip()

        if ordering in self._SHIFT_ORDERINGS:
            # Sort globally before pagination so every page is in true order
            annotated = self._annotate_party_shifts(queryset, request)
            sorted_parties = self._sort_parties_by_shift(annotated, ordering)
            page = self.paginate_queryset(sorted_parties)
            if page is not None:
                serializer = self.get_serializer(page, many=True)
                return self.get_paginated_response(serializer.data)
            serializer = self.get_serializer(sorted_parties, many=True)
            return Response(serializer.data)

        page = self.paginate_queryset(queryset)
        if page is not None:
            self._annotate_party_shifts(page, request)
            serializer = self.get_serializer(page, many=True)
            return self.get_paginated_response(serializer.data)

        parties = self._annotate_party_shifts(queryset, request)
        serializer = self.get_serializer(parties, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=["get"], url_path="shifts")
    def shifts(self, request):
        """
        GET /api/v1/parties/shifts/?date=&date_from=&date_to=&type=

        Return distinct non-blank shift names for populating filter dropdowns.
        """
        org = request.user.membership.organization
        params = request.query_params

        qs = Sale.objects.filter(organization=org, is_cancelled=False).exclude(shift="")
        party_type = params.get("type")
        if party_type == Party.Type.SELLER:
            qs = qs.filter(seller__isnull=False)
        elif party_type == Party.Type.BUYER:
            qs = qs.filter(buyer__isnull=False)

        date = params.get("date")
        date_from = params.get("date_from")
        date_to = params.get("date_to")
        if date:
            qs = qs.filter(sale_date=date)
        if date_from:
            qs = qs.filter(sale_date__gte=date_from)
        if date_to:
            qs = qs.filter(sale_date__lte=date_to)

        shift_names = sorted(qs.order_by("shift").values_list("shift", flat=True).distinct())
        return Response({"shifts": shift_names})

    def get_permissions(self):
        if self.action in ("create", "partial_update"):
            return [IsAuthenticated(), HasActiveSubscription(), IsOwnerOrManager()]
        return [IsAuthenticated(), HasActiveSubscription()]

    def perform_create(self, serializer):
        organization = self.request.user.membership.organization
        serializer.save(organization=organization)

    @action(detail=True, methods=["get"], url_path="ledger")
    def ledger(self, request, pk=None):
        """GET /api/v1/parties/{id}/ledger/"""
        party = self.get_object()

        entries: list[dict[str, Any]] = []
        date = request.query_params.get("date")
        date_from = request.query_params.get("date_from")
        date_to = request.query_params.get("date_to")
        shift = request.query_params.get("shift")

        # Sales where this party is the seller or buyer
        sales_qs = Sale.objects.filter(
            organization=party.organization,
            is_cancelled=False,
        ).select_related("product").order_by("sale_date", "created_at")

        if party.type == Party.Type.SELLER:
            sales_qs = sales_qs.filter(seller=party)
        else:
            sales_qs = sales_qs.filter(buyer=party)

        if date:
            sales_qs = sales_qs.filter(sale_date=date)
        if date_from:
            sales_qs = sales_qs.filter(sale_date__gte=date_from)
        if date_to:
            sales_qs = sales_qs.filter(sale_date__lte=date_to)
        if shift:
            sales_qs = sales_qs.filter(shift=shift)

        for sale in sales_qs:
            product_name = sale.product.name if sale.product_id else "—"
            entries.append({
                "entry_type": "sale",
                "sale_id": sale.pk,
                "date": str(sale.sale_date),
                "shift": sale.shift,
                "quantity": str(sale.quantity),
                "description": f"{product_name} — {sale.quantity} kg",
                "amount": str(sale.total),
                "running_balance": None,
            })

        # Payments for this party (Payment model added in a later deliverable)
        if not shift:
            try:
                from apps.trading.models import Payment  # noqa: PLC0415
                payments_qs = Payment.objects.filter(
                    organization=party.organization, party=party,
                ).order_by("payment_date", "created_at")
                if date:
                    payments_qs = payments_qs.filter(payment_date=date)
                if date_from:
                    payments_qs = payments_qs.filter(payment_date__gte=date_from)
                if date_to:
                    payments_qs = payments_qs.filter(payment_date__lte=date_to)
                for payment in payments_qs:
                    entries.append({
                        "entry_type": "payment",
                        "date": str(payment.payment_date),
                        "shift": None,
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

        party = params.get("party")
        if party:
            qs = qs.filter(models.Q(seller_id=party) | models.Q(buyer_id=party))

        date = params.get("date")
        if date:
            qs = qs.filter(sale_date=date)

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
        if self.action in ("cancel", "partial_update"):
            return [IsAuthenticated(), HasActiveSubscription(), IsOwnerOrManager()]
        return [IsAuthenticated(), HasActiveSubscription()]

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        ctx["organization"] = self.request.user.membership.organization
        return ctx

    def perform_create(self, serializer):
        organization = self.request.user.membership.organization
        assert_sale_allowed(organization)
        serializer.save(organization=organization, created_by=self.request.user)

    # ------------------------------------------------------------------
    # Custom actions
    # ------------------------------------------------------------------

    def _build_slip_data(self, request):
        """
        Shared query, aggregation, and itemized additional cost builder for
        seller-printout JSON, seller-printout-pdf, and save-slip.

        Returns (data, sales, per_sale_costs, seller, date, shift) or a DRF Response on error.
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

        # Evaluate once — used for serialization, cost breakdown, and aggregation
        sales = list(sales)
        slip_costs, per_sale_costs = build_additional_costs_breakdown(organization, sales)

        gross = sum((s.total for s in sales), Decimal("0"))
        commission = sum((s.commission for s in sales), Decimal("0"))
        additional_costs = sum((s.additional_costs_total for s in sales), Decimal("0"))
        net = sum((s.net_to_seller for s in sales), Decimal("0"))
        qty = sum((s.quantity for s in sales), Decimal("0"))

        data = {
            "organization": {"name": organization.name},
            "seller": {
                "id": seller.pk,
                "name": seller.name,
                "phone": seller.phone,
            },
            "date": date,
            "shift": shift or "all",
            "sales": [
                {
                    "id": s.pk,
                    "buyer_name": s.buyer.name if s.buyer_id else "—",
                    "product_name": s.product.name if s.product_id else "—",
                    "shift": s.shift,
                    "quantity": str(s.quantity),
                    "price_per_kg": str(s.price_per_kg),
                    "total": str(s.total),
                    "commission": str(s.commission),
                    "additional_costs_total": str(s.additional_costs_total),
                    "additional_costs": per_sale_costs.get(s.pk, []),
                    "net_to_seller": str(s.net_to_seller),
                }
                for s in sales
            ],
            "additional_costs": slip_costs,
            "totals": {
                "gross_total": str(gross),
                "commission_total": str(commission),
                "additional_costs_total": str(additional_costs),
                "net_total": str(net),
                "total_quantity_kg": str(qty),
            },
        }
        return data, sales, per_sale_costs, seller, date, (shift or "")

    @action(detail=False, methods=["get"], url_path="seller-printout")
    def seller_printout(self, request):
        """
        GET /api/v1/sales/seller-printout/

        Required params:
          seller  — seller party ID
          date    — YYYY-MM-DD

        Optional filters:
          shift      — shift name
          sale_ids   — comma-separated sale IDs, e.g. sale_ids=1,2,3
                       Returns only those specific sales (must belong to seller+date).
          time_from  — HH:MM  filter by created_at time range
          time_to    — HH:MM  (used together with time_from)
        """
        result = self._build_slip_data(request)
        if isinstance(result, Response):
            return result
        data, sales, per_sale_costs, _seller, _date, _shift = result

        sale_data = SellerPrintoutSaleSerializer(
            sales,
            many=True,
            context={"sale_additional_costs": per_sale_costs},
        ).data

        return Response({
            "seller": data["seller"],
            "date": data["date"],
            "shift": data["shift"],
            "sales": sale_data,
            "additional_costs": data["additional_costs"],
            "totals": data["totals"],
        })

    @action(detail=False, methods=["get"], url_path="seller-printout-pdf")
    def seller_printout_pdf(self, request):
        """
        GET /api/v1/sales/seller-printout-pdf/

        Same params as seller-printout — returns a PDF file instead of JSON.

        Required: seller, date
        Optional: shift, sale_ids, time_from, time_to
        """
        from django.http import HttpResponse

        from .pdf import generate_seller_slip_pdf

        result = self._build_slip_data(request)
        if isinstance(result, Response):
            return result
        data, _sales, _per_sale_costs, seller, date, shift = result

        pdf_bytes = generate_seller_slip_pdf(data)
        filename = f"slip_{seller.name}_{date}{'_' + shift if shift else ''}.pdf"

        response = HttpResponse(pdf_bytes, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response

    @staticmethod
    def _filter_sales_by_shifts(sales, raw_shift, raw_shifts):
        """
        Apply single, multi, or all-shifts filtering to a Sale queryset.

        Returns (filtered_qs, shift_label).
        """
        if raw_shifts is not None:
            cleaned = [str(s).strip() for s in raw_shifts if str(s).strip()]
            if cleaned:
                label = cleaned[0] if len(cleaned) == 1 else "all"
                return sales.filter(shift__in=cleaned), label
            return sales, "all"

        shift_str = str(raw_shift).strip() if raw_shift is not None else ""
        if shift_str and shift_str.lower() != "all":
            return sales.filter(shift=shift_str), shift_str
        return sales, "all"

    @action(detail=False, methods=["post"], url_path="bulk-commission-override")
    def bulk_commission_override(self, request):

        """
        POST /api/v1/sales/bulk-commission-override/

        Overwrite commission on every non-cancelled sale for a given date
        across one shift, multiple shifts, or all shifts together.
        Pass null to revert to org rate.

        Body:
          {
            "date":               "YYYY-MM-DD",        required
            "shift":              "সকাল" | "all",      optional (omit/"all" for all shifts)
            "shifts":             ["সকাল", "বিকাল"],   optional (multiple specific shifts)
            "commission_override": "500.00",           flat amount  (one of these)
            "commission_rate":     "7.50"              percentage % (one of these)
          }

        Send commission_override=null AND omit commission_rate to revert to org rate.
        """
        date = request.data.get("date")
        raw_shift = request.data.get("shift")
        raw_shifts = request.data.get("shifts")
        commission_value = request.data.get("commission_override", "__missing__")
        commission_rate_value = request.data.get("commission_rate")  # optional %

        errors = {}
        if not date:
            errors["date"] = _("এই ক্ষেত্রটি আবশ্যক।")
        if raw_shifts is not None and not isinstance(raw_shifts, list):
            errors["shifts"] = _("shifts অবশ্যই একটি তালিকা হতে হবে।")
        if commission_value == "__missing__" and commission_rate_value is None:
            errors["commission_override"] = _("commission_override অথবা commission_rate প্রয়োজন।")
        if errors:
            return Response(
                {"error": {"code": "missing_params", "message": _("প্রয়োজনীয় ক্ষেত্র নেই।"), "fields": errors}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

        from django.db import transaction as db_transaction

        # Parse flat override
        override = None
        use_rate = False
        rate_value = None

        if commission_rate_value is not None:
            # Percentage mode — compute per-sale from rate
            try:
                rate_value = Decimal(str(commission_rate_value))
                if not (0 <= rate_value <= 100):
                    raise ValueError
                use_rate = True
            except (InvalidOperation, ValueError):
                return Response(
                    {"error": {"code": "invalid_params", "message": _("commission_rate অবশ্যই 0–100 এর মধ্যে হতে হবে।"), "fields": {}}},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        elif commission_value is not None:
            # Flat amount mode
            try:
                override = Decimal(str(commission_value)).quantize(Decimal("0.01"))
                if override < 0:
                    raise ValueError
            except (InvalidOperation, ValueError):
                return Response(
                    {"error": {"code": "invalid_params", "message": _("commission_override অবশ্যই 0 বা তার বেশি সংখ্যা হতে হবে।"), "fields": {}}},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        # else: commission_value is None → revert to org rate (override stays None)

        organization = request.user.membership.organization

        sales = Sale.objects.filter(
            organization=organization,
            sale_date=date,
            is_cancelled=False,
        )
        sales, shift_label = self._filter_sales_by_shifts(sales, raw_shift, raw_shifts)

        count = sales.count()
        if count == 0:
            return Response(
                {"error": {"code": "not_found", "message": _("এই তারিখ ও শিফটে কোনো বিক্রয় পাওয়া যায়নি।"), "fields": {}}},
                status=status.HTTP_404_NOT_FOUND,
            )

        # Update commission_override in bulk, then recompute each sale's financials
        sales_list = list(sales.select_related("organization__config", "product"))
        updated = []

        if use_rate:
            # Percentage mode — each sale gets X% of its own total
            for sale in sales_list:
                sale_total = (sale.quantity * sale.price_per_kg).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                sale.commission_override = (sale_total * rate_value / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                sale.compute_financials()
                updated.append(sale)
        elif override is not None:
            # Flat total mode — split equally across all matched sales
            per_sale = (override / Decimal(count)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            # Give any rounding remainder to the last sale
            remainder = override - (per_sale * count)
            for i, sale in enumerate(sales_list):
                sale.commission_override = per_sale + (remainder if i == count - 1 else Decimal("0"))
                sale.compute_financials()
                updated.append(sale)
        else:
            # Revert to org rate
            for sale in sales_list:
                sale.commission_override = None
                sale.compute_financials()
                updated.append(sale)

        with db_transaction.atomic():
            Sale.objects.bulk_update(
                updated,
                ["commission_override", "commission", "net_to_seller", "additional_costs_total", "total"],
            )

            # Sync transaction entries for updated sales
            for sale in updated:
                if sale.seller_id:
                    Transaction.objects.filter(
                        sale=sale, party_id=sale.seller_id, entry_type=Transaction.EntryType.SALE
                    ).update(amount=sale.net_to_seller)
                if sale.buyer_id:
                    Transaction.objects.filter(
                        sale=sale, party_id=sale.buyer_id, entry_type=Transaction.EntryType.SALE
                    ).update(amount=sale.total)

        updated_shifts = sorted({s.shift for s in updated if s.shift})
        return Response({
            "updated_count": count,
            "date": date,
            "shift": shift_label,
            "shifts": updated_shifts,
            "mode": "percentage" if use_rate else ("flat" if override is not None else "auto"),
            "commission_rate": str(rate_value) if use_rate else None,
            "commission_override": str(override) if (override is not None and not use_rate) else None,
            "message": _("কমিশন সফলভাবে আপডেট হয়েছে।"),
        })

    @action(detail=False, methods=["post"], url_path="bulk-add-shift-costs")
    def bulk_add_shift_costs(self, request):
        """
        POST /api/v1/sales/bulk-add-shift-costs/

        Add one or more named costs to a single shift, multiple shifts,
        or all shifts on a date.

        Body:
        {
          "date": "2026-12-10",
          "shift": "সকাল" | "all",          // optional (omit/"all" for all shifts)
          "shifts": ["সকাল", "বিকাল"],       // optional (multiple specific shifts)
          "apply_mode": "split_all",         // "split_all" (default) | "per_shift"
          "costs": [
            {"name": "শ্রমিক মজুরি", "amount": "300.00"},
            {"name": "পরিবহন",       "amount": "200.00"}
          ]
        }
        """
        from decimal import ROUND_HALF_UP

        from django.db import transaction as db_transaction

        organization = request.user.membership.organization

        serializer = BulkShiftCostSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {"error": {"code": "validation_error", "message": "Invalid data.", "fields": serializer.errors}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        date = serializer.validated_data["date"]
        raw_shift = serializer.validated_data.get("shift")
        raw_shifts = serializer.validated_data.get("shifts")
        apply_mode = serializer.validated_data.get("apply_mode", "split_all")
        costs_data = serializer.validated_data["costs"]

        sales = Sale.objects.filter(
            organization=organization,
            sale_date=date,
            is_cancelled=False,
        ).exclude(shift="")
        sales, shift_label = self._filter_sales_by_shifts(sales, raw_shift, raw_shifts)

        sales_list = list(sales.select_related("organization__config", "product"))
        if not sales_list:
            return Response(
                {"error": {"code": "not_found", "message": _("এই তারিখ ও শিফটে কোনো বিক্রয় পাওয়া যায়নি।"), "fields": {}}},
                status=status.HTTP_404_NOT_FOUND,
            )

        # Count sales per target shift in deterministic order
        shift_counts = {}
        for sale in sales_list:
            shift_counts[sale.shift] = shift_counts.get(sale.shift, 0) + 1
        target_shifts = sorted(shift_counts.keys())
        total_sales_count = len(sales_list)

        created_costs = []
        with db_transaction.atomic():
            for cost_data in costs_data:
                cost_name = cost_data["name"]
                cost_amount = Decimal(str(cost_data["amount"])).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )

                if apply_mode == "per_shift":
                    for sh in target_shifts:
                        sc = ShiftCost.objects.create(
                            organization=organization,
                            date=date,
                            shift=sh,
                            name=cost_name,
                            amount=cost_amount,
                            created_by=request.user,
                        )
                        created_costs.append(sc)
                else:
                    # split_all: distribute proportionally by sale count so total matches
                    # cost_amount exactly and every sale across all shifts gets an equal share
                    allocated = Decimal("0")
                    for idx, sh in enumerate(target_shifts):
                        if idx == len(target_shifts) - 1:
                            sh_amount = cost_amount - allocated
                        else:
                            sh_amount = (
                                cost_amount * Decimal(shift_counts[sh]) / Decimal(total_sales_count)
                            ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                            allocated += sh_amount
                        sc = ShiftCost.objects.create(
                            organization=organization,
                            date=date,
                            shift=sh,
                            name=cost_name,
                            amount=sh_amount,
                            created_by=request.user,
                        )
                        created_costs.append(sc)

            # Recompute financials for all affected sales
            for sale in sales_list:
                sale.compute_financials()

            Sale.objects.bulk_update(
                sales_list,
                ["additional_costs_total", "net_to_seller", "commission", "total"],
            )

            # Update transaction entries
            for sale in sales_list:
                if sale.seller_id:
                    Transaction.objects.filter(
                        sale=sale, party_id=sale.seller_id,
                        entry_type=Transaction.EntryType.SALE,
                    ).update(amount=sale.net_to_seller)

        return Response({
            "date": str(date),
            "shift": shift_label,
            "shifts": target_shifts,
            "apply_mode": apply_mode,
            "sales_updated": len(sales_list),
            "costs_added": ShiftCostSerializer(created_costs, many=True).data,
        }, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=["get"], url_path="shift-costs")
    def shift_costs(self, request):
        """
        GET /api/v1/sales/shift-costs/?date=YYYY-MM-DD&shift=সকাল

        List all shift costs for a given date+shift.
        """
        date = request.query_params.get("date")
        shift = request.query_params.get("shift")
        organization = request.user.membership.organization

        qs = ShiftCost.objects.filter(organization=organization)
        if date:
            qs = qs.filter(date=date)
        if shift:
            qs = qs.filter(shift=shift)

        return Response(ShiftCostSerializer(qs, many=True).data)

    # ------------------------------------------------------------------
    # Saved slips (PDF stored server-side)
    # ------------------------------------------------------------------

    def _build_slip_pdf(self, request):
        """
        Shared builder for PDF generation endpoints.
        Returns (pdf_bytes, data, seller, date, shift) or a Response on error.
        """
        result = self._build_slip_data(request)
        if isinstance(result, Response):
            return result
        data, _sales, _per_sale_costs, seller, date, shift = result

        from .pdf import generate_seller_slip_pdf
        pdf_bytes = generate_seller_slip_pdf(data)
        return pdf_bytes, data, seller, date, shift

    @action(detail=False, methods=["post"], url_path="save-slip")
    def save_slip(self, request):
        """
        POST /api/v1/sales/save-slip/?seller=<id>&date=<YYYY-MM-DD>[&shift=..][&sale_ids=..]

        Generates the slip PDF and stores it as a SavedSlip record.
        """
        result = self._build_slip_pdf(request)
        if isinstance(result, Response):
            return result
        pdf_bytes, data, seller, date, shift = result

        organization = request.user.membership.organization

        from django.core.files.base import ContentFile

        filename = f"slip_{seller.pk}_{date}{'_' + shift if shift else ''}.pdf"
        slip = SavedSlip(
            organization=organization,
            seller=seller,
            date=date,
            shift=shift,
            additional_costs_breakdown=data["additional_costs"],
            created_by=request.user,
        )
        slip.file.save(filename, ContentFile(pdf_bytes), save=False)
        slip.save()

        return Response(SavedSlipSerializer(slip, context={"request": request}).data,
                        status=status.HTTP_201_CREATED)

    @action(detail=False, methods=["get"], url_path="saved-slips")
    def saved_slips(self, request):
        """
        GET /api/v1/sales/saved-slips/?seller=&date=&shift=&page=
        """
        organization = request.user.membership.organization
        qs = SavedSlip.objects.filter(organization=organization).select_related("seller", "created_by")

        params = request.query_params
        seller = params.get("seller")
        if seller:
            qs = qs.filter(seller_id=seller)
        date = params.get("date")
        if date:
            qs = qs.filter(date=date)
        shift = params.get("shift")
        if shift:
            qs = qs.filter(shift=shift)

        paginator = StandardPageNumberPagination()
        page = paginator.paginate_queryset(qs, request)
        serializer = SavedSlipSerializer(page, many=True, context={"request": request})
        return paginator.get_paginated_response(serializer.data)

    @action(detail=False, methods=["get"], url_path=r"saved-slips/(?P<slip_id>\d+)/download")
    def saved_slip_download(self, request, slip_id=None):
        """
        GET /api/v1/sales/saved-slips/{id}/download/
        """
        from django.http import FileResponse

        organization = request.user.membership.organization
        try:
            slip = SavedSlip.objects.get(pk=slip_id, organization=organization)
        except SavedSlip.DoesNotExist:
            return Response(
                {"error": {"code": "not_found", "message": _("স্লিপ পাওয়া যায়নি।"), "fields": {}}},
                status=status.HTTP_404_NOT_FOUND,
            )

        if not slip.file:
            return Response(
                {"error": {"code": "file_missing", "message": _("ফাইল পাওয়া যায়নি।"), "fields": {}}},
                status=status.HTTP_404_NOT_FOUND,
            )

        response = FileResponse(slip.file.open("rb"), content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{slip.file.name.rsplit("/", 1)[-1]}"'
        return response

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
            return [IsAuthenticated(), HasActiveSubscription(), IsOwnerOrManager()]
        return [IsAuthenticated(), HasActiveSubscription()]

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

        date = params.get("date")
        if date:
            qs = qs.filter(date=date)

        date_from = params.get("date_from")
        if date_from:
            qs = qs.filter(date__gte=date_from)

        date_to = params.get("date_to")
        if date_to:
            qs = qs.filter(date__lte=date_to)

        shift = params.get("shift")
        if shift:
            qs = qs.filter(sale__shift=shift)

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
            return [IsAuthenticated(), HasActiveSubscription(), IsOrganizationOwner()]
        return [IsAuthenticated(), HasActiveSubscription()]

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
            return [IsAuthenticated(), HasActiveSubscription(), IsOwnerOrManager()]
        return [IsAuthenticated(), HasActiveSubscription()]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return AdditionalCost.objects.none()
        return super().get_queryset()

    def perform_create(self, serializer):
        serializer.save(organization=self.request.user.membership.organization)
