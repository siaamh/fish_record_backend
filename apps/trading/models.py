"""Trading models – parties, products, sales, transactions."""
from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings
from django.db import models, transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.models import TimeStampedModel


class Party(TimeStampedModel):
    """A seller or buyer scoped to one organization."""

    class Type(models.TextChoices):
        SELLER = "seller", _("বিক্রেতা")
        BUYER = "buyer", _("ক্রেতা")

    organization = models.ForeignKey(
        "tenants.Organization",
        on_delete=models.CASCADE,
        related_name="parties",
        verbose_name=_("প্রতিষ্ঠান"),
    )
    type = models.CharField(_("ধরন"), max_length=10, choices=Type.choices)
    name = models.CharField(_("নাম"), max_length=255)
    phone = models.CharField(_("ফোন"), max_length=20, blank=True)
    address = models.TextField(_("ঠিকানা"), blank=True)
    credit = models.DecimalField(_("ক্রেডিট"), max_digits=14, decimal_places=2, default=0)
    debit = models.DecimalField(_("ডেবিট"), max_digits=14, decimal_places=2, default=0)
    is_active = models.BooleanField(_("সক্রিয়"), default=True)

    class Meta:
        verbose_name = _("পক্ষ")
        verbose_name_plural = _("পক্ষসমূহ")
        ordering = ["name"]

    def __str__(self) -> str:
        return f"{self.name} ({self.type})"

    @property
    def balance(self) -> Decimal:
        return self.credit - self.debit


class Seller(Party):
    class Meta:
        proxy = True
        verbose_name = _("বিক্রেতা")
        verbose_name_plural = _("বিক্রেতাগণ")


class Buyer(Party):
    class Meta:
        proxy = True
        verbose_name = _("ক্রেতা")
        verbose_name_plural = _("ক্রেতাগণ")


class Product(TimeStampedModel):
    organization = models.ForeignKey(
        "tenants.Organization",
        on_delete=models.CASCADE,
        related_name="products",
        verbose_name=_("প্রতিষ্ঠান"),
    )
    name = models.CharField(_("নাম"), max_length=255)
    is_active = models.BooleanField(_("সক্রিয়"), default=True)

    class Meta:
        verbose_name = _("পণ্য")
        verbose_name_plural = _("পণ্যসমূহ")
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Sale(TimeStampedModel):
    """
    A single commission sale.
    total, commission, additional_costs_total, net_to_seller are computed on save.
    """

    organization = models.ForeignKey(
        "tenants.Organization",
        on_delete=models.CASCADE,
        related_name="sales",
        verbose_name=_("প্রতিষ্ঠান"),
    )
    seller = models.ForeignKey(
        Party,
        on_delete=models.PROTECT,
        related_name="sales_as_seller",
        limit_choices_to={"type": Party.Type.SELLER},
        verbose_name=_("বিক্রেতা"),
        null=True,
        blank=True,
    )
    buyer = models.ForeignKey(
        Party,
        on_delete=models.PROTECT,
        related_name="sales_as_buyer",
        limit_choices_to={"type": Party.Type.BUYER},
        verbose_name=_("ক্রেতা"),
        null=True,
        blank=True,
    )
    product = models.ForeignKey(
        Product,
        on_delete=models.PROTECT,
        related_name="sales",
        verbose_name=_("পণ্য"),
        null=True,
        blank=True,
    )
    sale_date = models.DateField(_("বিক্রির তারিখ"), db_index=True, default=timezone.localdate)
    shift = models.CharField(_("শিফট"), max_length=100, blank=True, db_index=True)
    quantity = models.DecimalField(_("পরিমাণ (কেজি)"), max_digits=10, decimal_places=3)
    price_per_kg = models.DecimalField(_("প্রতি কেজি মূল্য"), max_digits=10, decimal_places=2)
    total = models.DecimalField(_("মোট"), max_digits=14, decimal_places=2, default=0)
    commission_override = models.DecimalField(
        _("ম্যানুয়াল কমিশন"), max_digits=14, decimal_places=2,
        null=True, blank=True,
        help_text=_("সেট করলে org-এর হারের বদলে এই পরিমাণ ব্যবহার হবে।"),
    )
    commission = models.DecimalField(_("কমিশন"), max_digits=14, decimal_places=2, default=0)
    additional_costs_total = models.DecimalField(
        _("অতিরিক্ত খরচ মোট"), max_digits=14, decimal_places=2, default=0
    )
    net_to_seller = models.DecimalField(_("বিক্রেতার নিট"), max_digits=14, decimal_places=2, default=0)
    is_cancelled = models.BooleanField(_("বাতিল"), default=False, db_index=True)
    cancelled_at = models.DateTimeField(_("বাতিলের সময়"), null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="sales_created",
        verbose_name=_("তৈরিকারী"),
    )

    class Meta:
        verbose_name = _("বিক্রয়")
        verbose_name_plural = _("বিক্রয়সমূহ")
        ordering = ["-sale_date", "-created_at"]

    def __str__(self) -> str:
        return f"Sale #{self.pk} — {self.seller} → {self.buyer} ({self.sale_date})"

    def _get_commission_rate(self) -> Decimal:
        try:
            return Decimal(str(self.organization.config.commission_rate))
        except Exception:
            return Decimal("0")

    def _get_additional_costs_total(self) -> Decimal:
        """Sum all active org-level additional costs + shift costs for this sale."""
        try:
            from apps.tenants.models import AdditionalCost
            costs = AdditionalCost.objects.filter(
                organization=self.organization, is_active=True
            )
            total = Decimal("0")
            for cost in costs:
                if cost.cost_type == AdditionalCost.CostType.PERCENTAGE:
                    total += (self.total * cost.amount / Decimal("100")).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    )
                else:
                    total += cost.amount
        except Exception:
            total = Decimal("0")

        # Add shift-level costs split across sales in the batch
        try:
            if self.sale_date and self.shift:
                shift_costs = ShiftCost.objects.filter(
                    organization=self.organization,
                    date=self.sale_date,
                    shift=self.shift,
                )
                shift_total = sum((sc.amount for sc in shift_costs), Decimal("0"))
                if shift_total:
                    sale_count = Sale.objects.filter(
                        organization=self.organization,
                        sale_date=self.sale_date,
                        shift=self.shift,
                        is_cancelled=False,
                    ).count() or 1
                    per_sale = (shift_total / Decimal(sale_count)).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    )
                    total += per_sale
        except Exception:
            pass

        return total

    def compute_financials(self) -> None:
        self.total = (self.quantity * self.price_per_kg).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if self.commission_override is not None:
            # User-supplied commission — use as-is
            self.commission = self.commission_override.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        else:
            rate = self._get_commission_rate()
            self.commission = (self.total * rate / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        self.additional_costs_total = self._get_additional_costs_total()
        self.net_to_seller = self.total - self.commission - self.additional_costs_total

    @transaction.atomic
    def save(self, *args, **kwargs):
        # Only recompute financials on full saves, not update_fields (cancel)
        if not kwargs.get("update_fields"):
            old_net = Decimal("0")
            old_total = Decimal("0")
            is_new = self.pk is None
            if not is_new:
                try:
                    old = Sale.objects.get(pk=self.pk)
                    old_net = old.net_to_seller
                    old_total = old.total
                except Sale.DoesNotExist:
                    is_new = True
            self.compute_financials()
            super().save(*args, **kwargs)
            if is_new:
                # New sale — add balances
                if self.seller_id:
                    Party.objects.filter(pk=self.seller_id).update(credit=models.F("credit") + self.net_to_seller)
                if self.buyer_id:
                    Party.objects.filter(pk=self.buyer_id).update(debit=models.F("debit") + self.total)
                product_name = self.product.name if self.product_id else "—"
                if self.seller_id:
                    Transaction.objects.create(
                        organization=self.organization,
                        party_id=self.seller_id,
                        entry_type=Transaction.EntryType.SALE,
                        amount=self.net_to_seller,
                        date=self.sale_date,
                        description=f"{product_name} — {self.quantity} kg",
                        sale=self,
                    )
                if self.buyer_id:
                    Transaction.objects.create(
                        organization=self.organization,
                        party_id=self.buyer_id,
                        entry_type=Transaction.EntryType.SALE,
                        amount=self.total,
                        date=self.sale_date,
                        description=f"{product_name} — {self.quantity} kg",
                        sale=self,
                    )
            else:
                # Edited sale — adjust balance diff
                net_diff = self.net_to_seller - old_net
                total_diff = self.total - old_total
                if self.seller_id and net_diff:
                    Party.objects.filter(pk=self.seller_id).update(credit=models.F("credit") + net_diff)
                if self.buyer_id and total_diff:
                    Party.objects.filter(pk=self.buyer_id).update(debit=models.F("debit") + total_diff)
                # Update existing transaction entries
                product_name = self.product.name if self.product_id else "—"
                if self.seller_id:
                    Transaction.objects.filter(sale=self, party_id=self.seller_id, entry_type=Transaction.EntryType.SALE).update(
                        amount=self.net_to_seller,
                        date=self.sale_date,
                        description=f"{product_name} — {self.quantity} kg",
                    )
                if self.buyer_id:
                    Transaction.objects.filter(sale=self, party_id=self.buyer_id, entry_type=Transaction.EntryType.SALE).update(
                        amount=self.total,
                        date=self.sale_date,
                        description=f"{product_name} — {self.quantity} kg",
                    )
        else:
            super().save(*args, **kwargs)

    @transaction.atomic
    def cancel(self, cancelled_by=None) -> None:
        if self.is_cancelled:
            return
        self.is_cancelled = True
        self.cancelled_at = timezone.now()
        self.save(update_fields=["is_cancelled", "cancelled_at"])
        if self.seller_id:
            Party.objects.filter(pk=self.seller_id).update(credit=models.F("credit") - self.net_to_seller)
            Transaction.objects.create(
                organization=self.organization,
                party_id=self.seller_id,
                entry_type=Transaction.EntryType.ADJUSTMENT,
                amount=-self.net_to_seller,
                date=timezone.localdate(),
                description=f"বিক্রয় বাতিল #{self.pk}",
                sale=self,
            )
        if self.buyer_id:
            Party.objects.filter(pk=self.buyer_id).update(debit=models.F("debit") - self.total)
            Transaction.objects.create(
                organization=self.organization,
                party_id=self.buyer_id,
                entry_type=Transaction.EntryType.ADJUSTMENT,
                amount=-self.total,
                date=timezone.localdate(),
                description=f"বিক্রয় বাতিল #{self.pk}",
                sale=self,
            )


class ShiftCost(TimeStampedModel):
    """
    A named additional cost applied to a specific date + shift batch.
    The total amount is split equally across all non-cancelled sales
    in that batch and stored on each sale's additional_costs_total.

    Multiple ShiftCosts can exist for the same date+shift (e.g. labour + transport).
    """

    organization = models.ForeignKey(
        "tenants.Organization",
        on_delete=models.CASCADE,
        related_name="shift_costs",
        verbose_name=_("প্রতিষ্ঠান"),
    )
    date = models.DateField(_("তারিখ"), db_index=True)
    shift = models.CharField(_("শিফট"), max_length=100, db_index=True)
    name = models.CharField(_("খরচের নাম"), max_length=255)
    amount = models.DecimalField(_("মোট পরিমাণ"), max_digits=14, decimal_places=2)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="shift_costs_created",
        verbose_name=_("তৈরিকারী"),
    )

    class Meta:
        verbose_name = _("শিফট খরচ")
        verbose_name_plural = _("শিফট খরচসমূহ")
        ordering = ["-date", "shift", "name"]

    def __str__(self) -> str:
        return f"{self.name} — {self.date} {self.shift} ({self.amount})"


class SavedSlip(TimeStampedModel):
    """
    A generated seller slip stored as a PDF file.

    Records keep the org / seller / date / shift that produced the PDF
    so slips can be re-listed and re-downloaded later.
    """

    organization = models.ForeignKey(
        "tenants.Organization",
        on_delete=models.CASCADE,
        related_name="saved_slips",
        verbose_name=_("প্রতিষ্ঠান"),
    )
    seller = models.ForeignKey(
        Party,
        on_delete=models.SET_NULL,
        null=True,
        related_name="saved_slips",
        verbose_name=_("বিক্রেতা"),
    )
    date = models.DateField(_("তারিখ"), db_index=True)
    shift = models.CharField(_("শিফট"), max_length=100, blank=True)
    file = models.FileField(_("PDF ফাইল"), upload_to="slips/%Y/%m/")
    additional_costs_breakdown = models.JSONField(
        _("অতিরিক্ত খরচের বিবরণ"), default=list, blank=True
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="saved_slips",
        verbose_name=_("তৈরিকারী"),
    )

    class Meta:
        verbose_name = _("সংরক্ষিত স্লিপ")
        verbose_name_plural = _("সংরক্ষিত স্লিপসমূহ")
        ordering = ["-date", "-created_at"]

    def __str__(self) -> str:
        return f"Slip — {self.seller} {self.date} {self.shift}"


class Transaction(TimeStampedModel):
    """
    A financial ledger entry for a party.

    entry_type:
      sale       — auto-created when a Sale is saved
      payment    — manually recorded payment (cash/bank/bkash etc.)
      adjustment — manual correction

    amount > 0 : money owed TO the party (sale credit, incoming payment)
    amount < 0 : money paid out / debt cleared
    """

    class EntryType(models.TextChoices):
        SALE = "sale", _("বিক্রয়")
        PAYMENT = "payment", _("পেমেন্ট")
        ADJUSTMENT = "adjustment", _("সমন্বয়")

    class PaymentMethod(models.TextChoices):
        CASH = "cash", _("নগদ")
        BANK = "bank", _("ব্যাংক")
        BKASH = "bkash", _("বিকাশ")
        NAGAD = "nagad", _("নগদ (অ্যাপ)")
        OTHER = "other", _("অন্যান্য")

    organization = models.ForeignKey(
        "tenants.Organization",
        on_delete=models.CASCADE,
        related_name="transactions",
        verbose_name=_("প্রতিষ্ঠান"),
    )
    party = models.ForeignKey(
        Party,
        on_delete=models.CASCADE,
        related_name="transactions",
        verbose_name=_("পক্ষ"),
    )
    entry_type = models.CharField(_("এন্ট্রি ধরন"), max_length=20, choices=EntryType.choices)
    amount = models.DecimalField(_("পরিমাণ"), max_digits=14, decimal_places=2)
    date = models.DateField(_("তারিখ"), default=timezone.localdate, db_index=True)
    description = models.CharField(_("বিবরণ"), max_length=500, blank=True)
    reference_note = models.CharField(_("রেফারেন্স নোট"), max_length=255, blank=True)
    payment_method = models.CharField(
        _("পেমেন্ট পদ্ধতি"), max_length=20, choices=PaymentMethod.choices, blank=True,
    )
    sale = models.ForeignKey(
        Sale,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="transactions",
        verbose_name=_("বিক্রয়"),
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="transactions_created",
        verbose_name=_("তৈরিকারী"),
    )

    class Meta:
        verbose_name = _("লেনদেন")
        verbose_name_plural = _("লেনদেনসমূহ")
        ordering = ["-date", "-created_at"]

    def __str__(self) -> str:
        return f"{self.party.name} | {self.entry_type} | {self.amount} | {self.date}"


def build_additional_costs_breakdown(organization, sales):
    """
    Build itemized additional cost details for a list of sales.

    Returns a tuple:
      (slip_costs, per_sale_costs)
        - slip_costs: list of dicts, one per distinct org AdditionalCost or
          ShiftCost applied across the given sales, with aggregated `amount`.
        - per_sale_costs: dict mapping sale.pk -> list of cost detail dicts.
    """
    if not sales:
        return [], {}

    from apps.tenants.models import AdditionalCost

    org_costs = list(
        AdditionalCost.objects.filter(organization=organization, is_active=True).order_by(
            "name", "id"
        )
    )

    batches = {(s.sale_date, s.shift) for s in sales if s.sale_date and s.shift}
    shift_costs_by_batch = {}
    batch_counts = {}

    if batches:
        dates = {d for d, _ in batches}
        shifts = {sh for _, sh in batches}

        for sc in ShiftCost.objects.filter(
            organization=organization,
            date__in=dates,
            shift__in=shifts,
        ).order_by("date", "shift", "name", "id"):
            key = (sc.date, sc.shift)
            if key in batches:
                shift_costs_by_batch.setdefault(key, []).append(sc)

        for row in (
            Sale.objects.filter(
                organization=organization,
                sale_date__in=dates,
                shift__in=shifts,
                is_cancelled=False,
            )
            .values("sale_date", "shift")
            .annotate(count=models.Count("id"))
        ):
            key = (row["sale_date"], row["shift"])
            if key in batches:
                batch_counts[key] = row["count"]

    slip_map = {}
    per_sale = {}

    for sale in sales:
        sale_items = []

        for cost in org_costs:
            if cost.cost_type == AdditionalCost.CostType.PERCENTAGE:
                amt = (sale.total * cost.amount / Decimal("100")).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                per_sale_amt = None
            else:
                amt = cost.amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                per_sale_amt = amt

            sale_items.append({
                "source": "organization",
                "id": cost.pk,
                "name": cost.name,
                "cost_type": cost.cost_type,
                "rate": str(cost.amount),
                "shift": None,
                "date": None,
                "batch_sales_count": None,
                "total_cost_amount": None,
                "per_sale_amount": str(per_sale_amt) if per_sale_amt is not None else None,
                "amount": str(amt),
            })

            map_key = ("organization", cost.pk)
            if map_key not in slip_map:
                slip_map[map_key] = {
                    "source": "organization",
                    "id": cost.pk,
                    "name": cost.name,
                    "cost_type": cost.cost_type,
                    "rate": str(cost.amount),
                    "shift": None,
                    "date": None,
                    "batch_sales_count": None,
                    "total_cost_amount": None,
                    "per_sale_amount": str(per_sale_amt) if per_sale_amt is not None else None,
                    "sales_count": 0,
                    "_amount": Decimal("0"),
                }
            slip_map[map_key]["sales_count"] += 1
            slip_map[map_key]["_amount"] += amt

        if sale.sale_date and sale.shift:
            batch_key = (sale.sale_date, sale.shift)
            sale_count = batch_counts.get(batch_key, 0) or 1
            for sc in shift_costs_by_batch.get(batch_key, []):
                per_sale_amt = (sc.amount / Decimal(sale_count)).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )

                sale_items.append({
                    "source": "shift",
                    "id": sc.pk,
                    "name": sc.name,
                    "cost_type": "shift",
                    "rate": None,
                    "shift": sc.shift,
                    "date": str(sc.date),
                    "batch_sales_count": sale_count,
                    "total_cost_amount": str(sc.amount),
                    "per_sale_amount": str(per_sale_amt),
                    "amount": str(per_sale_amt),
                })

                map_key = ("shift", sc.pk)
                if map_key not in slip_map:
                    slip_map[map_key] = {
                        "source": "shift",
                        "id": sc.pk,
                        "name": sc.name,
                        "cost_type": "shift",
                        "rate": None,
                        "shift": sc.shift,
                        "date": str(sc.date),
                        "batch_sales_count": sale_count,
                        "total_cost_amount": str(sc.amount),
                        "per_sale_amount": str(per_sale_amt),
                        "sales_count": 0,
                        "_amount": Decimal("0"),
                    }
                slip_map[map_key]["sales_count"] += 1
                slip_map[map_key]["_amount"] += per_sale_amt

        per_sale[sale.pk] = sale_items

    slip_costs = []
    for entry in slip_map.values():
        amount_total = entry.pop("_amount")
        entry["amount"] = str(amount_total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        slip_costs.append(entry)

    return slip_costs, per_sale


def build_party_shift_summary(party, date=None, date_from=None, date_to=None, shift=None):
    """
    Aggregate non-cancelled sales for a party (seller or buyer) by shift and date.
    """
    qs = Sale.objects.filter(organization=party.organization, is_cancelled=False)
    qs = qs.filter(seller=party) if party.type == Party.Type.SELLER else qs.filter(buyer=party)

    if date:
        qs = qs.filter(sale_date=date)
    if date_from:
        qs = qs.filter(sale_date__gte=date_from)
    if date_to:
        qs = qs.filter(sale_date__lte=date_to)
    if shift:
        qs = qs.filter(shift=shift)

    rows = (
        qs.values("sale_date", "shift")
        .annotate(
            sales_count=models.Count("id"),
            total_quantity_kg=models.Sum("quantity"),
            total_amount=models.Sum("total"),
        )
        .order_by("-sale_date", "shift")
    )

    shift_batches = []
    by_shift = {}
    total_shifts = 0
    total_sales = 0
    total_qty = Decimal("0")
    total_amount = Decimal("0")

    for row in rows:
        sale_date = row["sale_date"]
        shift_name = row["shift"] or ""
        sales_count = row["sales_count"] or 0
        qty = row["total_quantity_kg"] or Decimal("0")
        amount = row["total_amount"] or Decimal("0")

        shift_batches.append({
            "date": str(sale_date),
            "shift": shift_name,
            "sales_count": sales_count,
            "total_quantity_kg": str(qty.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)),
            "total_amount": str(amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        })

        if shift_name:
            total_shifts += 1

        total_sales += sales_count
        total_qty += qty
        total_amount += amount

        bucket = by_shift.setdefault(
            shift_name,
            {
                "shift": shift_name,
                "sales_count": 0,
                "_dates": set(),
                "_qty": Decimal("0"),
                "_amount": Decimal("0"),
            },
        )
        bucket["sales_count"] += sales_count
        bucket["_dates"].add(sale_date)
        bucket["_qty"] += qty
        bucket["_amount"] += amount

    shifts_list = []
    for bucket in sorted(by_shift.values(), key=lambda b: (b["shift"] == "", b["shift"])):
        shifts_list.append({
            "shift": bucket["shift"],
            "sales_count": bucket["sales_count"],
            "dates_count": len(bucket["_dates"]),
            "total_quantity_kg": str(
                bucket["_qty"].quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
            ),
            "total_amount": str(
                bucket["_amount"].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            ),
        })

    non_blank_shift_names = sum(1 for name in by_shift if name)

    return {
        "total_shifts": total_shifts,
        "total_shift_names": non_blank_shift_names,
        "total_sales": total_sales,
        "total_quantity_kg": str(total_qty.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)),
        "total_amount": str(total_amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        "shifts": shifts_list,
        "shift_batches": shift_batches,
    }
