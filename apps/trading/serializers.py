"""Trading serializers."""
from rest_framework import serializers

from apps.tenants.models import AdditionalCost, OrganizationConfig
from .models import (
    Party,
    Product,
    Sale,
    SavedSlip,
    ShiftCost,
    Transaction,
    build_party_shift_summary,
)


class PartySerializer(serializers.ModelSerializer):
    total_shifts = serializers.SerializerMethodField()
    shifts = serializers.SerializerMethodField()

    class Meta:
        model = Party
        fields = [
            "id",
            "type",
            "name",
            "phone",
            "address",
            "credit",
            "debit",
            "is_active",
            "total_shifts",
            "shifts",
            "created_at",
        ]
        read_only_fields = ["id", "credit", "debit", "total_shifts", "shifts", "created_at"]

    def get_total_shifts(self, obj):
        return getattr(obj, "_total_shifts", 0)

    def get_shifts(self, obj):
        return getattr(obj, "_shift_names", [])


class PartyDetailSerializer(PartySerializer):
    shift_summary = serializers.SerializerMethodField()

    class Meta(PartySerializer.Meta):
        fields = [*PartySerializer.Meta.fields, "shift_summary"]
        read_only_fields = [*PartySerializer.Meta.read_only_fields, "shift_summary"]

    def _get_summary(self, obj):
        if hasattr(obj, "_cached_shift_summary"):
            return obj._cached_shift_summary
        request = self.context.get("request")
        date = None
        date_from = None
        date_to = None
        shift = None
        if request is not None:
            date = request.query_params.get("date")
            date_from = request.query_params.get("date_from")
            date_to = request.query_params.get("date_to")
            shift = request.query_params.get("shift")
        summary = build_party_shift_summary(
            obj, date=date, date_from=date_from, date_to=date_to, shift=shift
        )
        obj._cached_shift_summary = summary
        return summary

    def get_total_shifts(self, obj):
        return self._get_summary(obj)["total_shifts"]

    def get_shifts(self, obj):
        return [s["shift"] for s in self._get_summary(obj)["shifts"] if s["shift"]]

    def get_shift_summary(self, obj):
        return self._get_summary(obj)


class ProductSerializer(serializers.ModelSerializer):
    class Meta:
        model = Product
        fields = ["id", "name", "is_active"]
        read_only_fields = ["id"]


# ---------------------------------------------------------------------------
# Sale
# ---------------------------------------------------------------------------

class SaleSerializer(serializers.ModelSerializer):
    """
    Accepts either an ID or a name for seller / buyer / product.

    Priority:
      - seller      (FK id)  takes precedence over seller_name
      - seller_name (string) → get_or_create Party(type=SELLER) in the org
      Same logic for buyer / buyer_name and product / product_name.

    All three must be resolvable (by id OR by name) — at least one of the
    pair must be provided.
    """

    # Write-only name fields — used when the client provides a name instead of an id
    seller_name = serializers.CharField(required=False, allow_blank=False, write_only=False)
    buyer_name = serializers.CharField(required=False, allow_blank=False, write_only=False)
    product_name = serializers.CharField(required=False, allow_blank=False, write_only=False)

    class Meta:
        model = Sale
        fields = [
            "id",
            "seller",
            "seller_name",
            "buyer",
            "buyer_name",
            "product",
            "product_name",
            "sale_date",
            "shift",
            "quantity",
            "price_per_kg",
            "total",
            "commission_override",
            "commission",
            "additional_costs_total",
            "net_to_seller",
            "is_cancelled",
            "cancelled_at",
            "created_by",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "total",
            "commission",
            "additional_costs_total",
            "net_to_seller",
            "is_cancelled",
            "cancelled_at",
            "created_by",
            "created_at",
        ]
        extra_kwargs = {
            "seller": {"required": False},
            "buyer": {"required": False},
            "product": {"required": False},
            "sale_date": {"required": False},
            "shift": {"required": False},
            "commission_override": {"required": False, "allow_null": True},
        }

    # ------------------------------------------------------------------
    # Read: annotate name fields from related objects
    # ------------------------------------------------------------------

    def to_representation(self, instance):
        rep = super().to_representation(instance)
        # Overwrite name fields with the actual related-object names on read
        rep["seller_name"] = instance.seller.name if instance.seller_id else None
        rep["buyer_name"] = instance.buyer.name if instance.buyer_id else None
        rep["product_name"] = instance.product.name if instance.product_id else None
        return rep

    # ------------------------------------------------------------------
    # Write: resolve id-or-name → Party / Product instance
    # ------------------------------------------------------------------

    def _resolve_party(self, attrs, id_field, name_field, party_type, organization):
        """
        Return a Party instance for the given field pair.
        Raises ValidationError if neither is provided, or if the id doesn't belong to the org.
        """
        party = attrs.pop(id_field, None)
        name = attrs.pop(name_field, None)

        if party is not None:
            # ID was given — validate it
            if party.organization_id != organization.pk:
                raise serializers.ValidationError(
                    {id_field: "এই পক্ষটি আপনার প্রতিষ্ঠানের নয়।"}
                )
            if party.type != party_type:
                type_label = "বিক্রেতা" if party_type == Party.Type.SELLER else "ক্রেতা"
                raise serializers.ValidationError(
                    {id_field: f"নির্বাচিত পক্ষটি {type_label} নয়।"}
                )
            return party

        if name:
            # Name was given — get or create
            party, _ = Party.objects.get_or_create(
                organization=organization,
                type=party_type,
                name=name.strip(),
            )
            return party

        # Neither provided — allow null
        return None

    def _resolve_product(self, attrs, organization):
        """
        Return a Product instance. Accepts id via 'product' or name via 'product_name'.
        """
        product = attrs.pop("product", None)
        name = attrs.pop("product_name", None)

        if product is not None:
            if product.organization_id != organization.pk:
                raise serializers.ValidationError({"product": "এই পণ্য আপনার প্রতিষ্ঠানের নয়।"})
            return product

        if name:
            product, _ = Product.objects.get_or_create(
                organization=organization,
                name=name.strip(),
            )
            return product

        # Neither provided — allow null
        return None

    def validate(self, attrs):
        organization = self.context["organization"]

        seller = self._resolve_party(attrs, "seller", "seller_name", Party.Type.SELLER, organization)
        buyer = self._resolve_party(attrs, "buyer", "buyer_name", Party.Type.BUYER, organization)
        product = self._resolve_product(attrs, organization)

        attrs["seller"] = seller
        attrs["buyer"] = buyer
        attrs["product"] = product
        return attrs


# ---------------------------------------------------------------------------
# Seller printout
# ---------------------------------------------------------------------------

class SellerPrintoutSaleSerializer(serializers.ModelSerializer):
    buyer_name = serializers.CharField(source="buyer.name", read_only=True)
    product_name = serializers.CharField(source="product.name", read_only=True)
    additional_costs = serializers.SerializerMethodField()

    class Meta:
        model = Sale
        fields = [
            "id",
            "buyer_name",
            "product_name",
            "shift",
            "quantity",
            "price_per_kg",
            "total",
            "commission",
            "additional_costs_total",
            "additional_costs",
            "net_to_seller",
        ]

    def get_additional_costs(self, obj):
        return self.context.get("sale_additional_costs", {}).get(obj.pk, [])


class SellerPrintoutSerializer(serializers.Serializer):
    seller = serializers.SerializerMethodField()
    date = serializers.DateField()
    sales = SellerPrintoutSaleSerializer(many=True)
    totals = serializers.SerializerMethodField()

    def get_seller(self, obj):
        party = obj["seller"]
        return {"id": party.pk, "name": party.name, "phone": party.phone}

    def get_totals(self, obj):
        from decimal import Decimal
        sales = obj["sales"]
        gross = sum((s.total for s in sales), Decimal("0"))
        commission = sum((s.commission for s in sales), Decimal("0"))
        net = sum((s.net_to_seller for s in sales), Decimal("0"))
        qty = sum((s.quantity for s in sales), Decimal("0"))
        return {
            "gross_total": str(gross),
            "commission_total": str(commission),
            "net_total": str(net),
            "total_quantity_kg": str(qty),
        }


# ---------------------------------------------------------------------------
# Transaction
# ---------------------------------------------------------------------------

class TransactionSerializer(serializers.ModelSerializer):
    party_name = serializers.CharField(source="party.name", read_only=True)
    party_type = serializers.CharField(source="party.type", read_only=True)
    shift = serializers.SerializerMethodField()
    running_balance = serializers.SerializerMethodField()

    class Meta:
        model = Transaction
        fields = [
            "id",
            "party",
            "party_name",
            "party_type",
            "entry_type",
            "amount",
            "date",
            "description",
            "reference_note",
            "payment_method",
            "sale",
            "shift",
            "created_by",
            "created_at",
            "running_balance",
        ]
        read_only_fields = [
            "id",
            "party_name",
            "party_type",
            "sale",
            "shift",
            "created_by",
            "created_at",
            "running_balance",
        ]
        extra_kwargs = {
            "party": {"required": False},  # injected from URL in create
            "date": {"required": False},
        }

    def get_shift(self, obj):
        return obj.sale.shift if obj.sale_id else None

    def get_running_balance(self, obj):
        # Injected by the view when listing — None on individual retrieve
        return getattr(obj, "_running_balance", None)


class TransactionCreateSerializer(serializers.ModelSerializer):
    """Used only for creating manual payment / adjustment entries."""

    class Meta:
        model = Transaction
        fields = [
            "entry_type",
            "amount",
            "date",
            "description",
            "reference_note",
            "payment_method",
        ]
        extra_kwargs = {
            "date": {"required": False},
            "entry_type": {"required": False},
        }

    def validate_entry_type(self, value):
        if value == Transaction.EntryType.SALE:
            raise serializers.ValidationError("বিক্রয় এন্ট্রি সরাসরি তৈরি করা যাবে না।")
        return value


# ---------------------------------------------------------------------------
# Additional Costs
# ---------------------------------------------------------------------------

class AdditionalCostSerializer(serializers.ModelSerializer):
    class Meta:
        model = AdditionalCost
        fields = ["id", "name", "cost_type", "amount", "is_active", "created_at"]
        read_only_fields = ["id", "created_at"]


# ---------------------------------------------------------------------------
# Organization Config (commission rate)
# ---------------------------------------------------------------------------

class OrganizationConfigSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrganizationConfig
        fields = ["id", "commission_rate", "updated_at"]
        read_only_fields = ["id", "updated_at"]


# ---------------------------------------------------------------------------
# Shift Costs
# ---------------------------------------------------------------------------

class ShiftCostSerializer(serializers.ModelSerializer):
    class Meta:
        model = ShiftCost
        fields = ["id", "date", "shift", "name", "amount", "created_by", "created_at"]
        read_only_fields = ["id", "created_by", "created_at"]
        extra_kwargs = {
            "date": {"required": False},
            "shift": {"required": False},
        }


class BulkShiftCostSerializer(serializers.Serializer):
    """For POST /api/v1/sales/bulk-add-shift-costs/"""
    date = serializers.DateField()
    shift = serializers.CharField(
        max_length=100, required=False, allow_blank=True, allow_null=True
    )
    shifts = serializers.ListField(
        child=serializers.CharField(max_length=100, allow_blank=False),
        required=False,
    )
    apply_mode = serializers.ChoiceField(
        choices=["split_all", "per_shift"],
        default="split_all",
        required=False,
    )
    costs = ShiftCostSerializer(many=True)


# ---------------------------------------------------------------------------
# Saved Slips
# ---------------------------------------------------------------------------

class SavedSlipSerializer(serializers.ModelSerializer):
    seller_name = serializers.CharField(source="seller.name", read_only=True)
    file_url = serializers.SerializerMethodField()
    additional_costs = serializers.JSONField(source="additional_costs_breakdown", read_only=True)

    class Meta:
        model = SavedSlip
        fields = [
            "id",
            "seller",
            "seller_name",
            "date",
            "shift",
            "file_url",
            "additional_costs",
            "created_by",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "seller_name",
            "file_url",
            "additional_costs",
            "created_by",
            "created_at",
        ]

    def get_file_url(self, obj):
        request = self.context.get("request")
        if obj.file and hasattr(obj.file, "url"):
            url = obj.file.url
            if request is not None:
                return request.build_absolute_uri(url)
            return url
        return None
