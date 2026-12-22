"""Tests for itemized additional costs on slips and party shift summaries/filters."""
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from apps.billing.models import Subscription
from apps.tenants.models import AdditionalCost, Membership, Organization, OrganizationConfig
from apps.trading.models import Party, Product, Sale, ShiftCost, Transaction

User = get_user_model()


@pytest.fixture
def trading_ctx(db):
    user = User.objects.create_user(
        email="owner@example.com",
        full_name="Owner",
        password="Password123!",
    )
    org = Organization.objects.create(name="Test Arot", slug="test-arot")
    Subscription.objects.create(
        organization=org,
        status=Subscription.Status.TRIALING,
        trial_ends_at=timezone.now() + timedelta(days=28),
    )
    Membership.objects.create(user=user, organization=org, role=Membership.Role.OWNER)
    OrganizationConfig.objects.create(organization=org, commission_rate=Decimal("5.00"))

    seller = Party.objects.create(organization=org, type=Party.Type.SELLER, name="Rahim")
    other_seller = Party.objects.create(organization=org, type=Party.Type.SELLER, name="Karim")
    buyer = Party.objects.create(organization=org, type=Party.Type.BUYER, name="Buyer Co")
    product = Product.objects.create(organization=org, name="Hilsa")

    client = APIClient()
    client.force_authenticate(user=user)
    return {
        "user": user,
        "org": org,
        "seller": seller,
        "other_seller": other_seller,
        "buyer": buyer,
        "product": product,
        "client": client,
    }


@pytest.mark.django_db
class TestSlipAdditionalCosts:
    def test_seller_printout_includes_itemized_costs(self, trading_ctx):
        org = trading_ctx["org"]
        seller = trading_ctx["seller"]
        other_seller = trading_ctx["other_seller"]
        buyer = trading_ctx["buyer"]
        product = trading_ctx["product"]
        client = trading_ctx["client"]
        sale_date = date(2026, 12, 10)

        flat_cost = AdditionalCost.objects.create(
            organization=org,
            name="Market Fee",
            cost_type=AdditionalCost.CostType.FLAT,
            amount=Decimal("50.00"),
            is_active=True,
        )
        pct_cost = AdditionalCost.objects.create(
            organization=org,
            name="Bank Charge",
            cost_type=AdditionalCost.CostType.PERCENTAGE,
            amount=Decimal("2.00"),
            is_active=True,
        )
        AdditionalCost.objects.create(
            organization=org,
            name="Inactive Fee",
            cost_type=AdditionalCost.CostType.FLAT,
            amount=Decimal("99.00"),
            is_active=False,
        )

        s1 = Sale.objects.create(
            organization=org,
            seller=seller,
            buyer=buyer,
            product=product,
            sale_date=sale_date,
            shift="morning",
            quantity=Decimal("10.000"),
            price_per_kg=Decimal("100.00"),
        )
        s2 = Sale.objects.create(
            organization=org,
            seller=seller,
            buyer=buyer,
            product=product,
            sale_date=sale_date,
            shift="morning",
            quantity=Decimal("20.000"),
            price_per_kg=Decimal("100.00"),
        )
        # Third sale in same shift batch belongs to another seller
        s3 = Sale.objects.create(
            organization=org,
            seller=other_seller,
            buyer=buyer,
            product=product,
            sale_date=sale_date,
            shift="morning",
            quantity=Decimal("5.000"),
            price_per_kg=Decimal("100.00"),
        )

        shift_cost = ShiftCost.objects.create(
            organization=org,
            date=sale_date,
            shift="morning",
            name="Labour",
            amount=Decimal("300.00"),
        )
        for s in (s1, s2, s3):
            s.save()

        resp = client.get(
            "/api/v1/sales/seller-printout/",
            {"seller": seller.pk, "date": str(sale_date), "shift": "morning"},
        )
        assert resp.status_code == 200
        body = resp.json()

        costs = {(c["source"], c["id"]): c for c in body["additional_costs"]}
        assert len(costs) == 3

        assert costs[("organization", flat_cost.pk)]["name"] == "Market Fee"
        assert costs[("organization", flat_cost.pk)]["amount"] == "100.00"
        assert costs[("organization", flat_cost.pk)]["sales_count"] == 2
        assert costs[("organization", flat_cost.pk)]["per_sale_amount"] == "50.00"

        # 2% of 1000 (=20) + 2% of 2000 (=40) = 60
        assert costs[("organization", pct_cost.pk)]["name"] == "Bank Charge"
        assert costs[("organization", pct_cost.pk)]["amount"] == "60.00"
        assert costs[("organization", pct_cost.pk)]["rate"] == "2.00"

        # Labour 300 / 3 sales = 100 per sale * 2 sales for seller = 200
        assert costs[("shift", shift_cost.pk)]["name"] == "Labour"
        assert costs[("shift", shift_cost.pk)]["total_cost_amount"] == "300.00"
        assert costs[("shift", shift_cost.pk)]["batch_sales_count"] == 3
        assert costs[("shift", shift_cost.pk)]["per_sale_amount"] == "100.00"
        assert costs[("shift", shift_cost.pk)]["sales_count"] == 2
        assert costs[("shift", shift_cost.pk)]["amount"] == "200.00"

        # Per-sale breakdown present on every sale
        assert len(body["sales"]) == 2
        for sale_row in body["sales"]:
            assert len(sale_row["additional_costs"]) == 3

        # PDF endpoint returns valid PDF bytes
        pdf_resp = client.get(
            "/api/v1/sales/seller-printout-pdf/",
            {"seller": seller.pk, "date": str(sale_date), "shift": "morning"},
        )
        assert pdf_resp.status_code == 200
        assert pdf_resp["Content-Type"] == "application/pdf"
        assert pdf_resp.content.startswith(b"%PDF-")

        # Save slip snapshots additional_costs and lists them back
        save_resp = client.post(
            f"/api/v1/sales/save-slip/?seller={seller.pk}&date={sale_date}&shift=morning"
        )
        assert save_resp.status_code == 201
        saved = save_resp.json()
        assert len(saved["additional_costs"]) == 3

        list_resp = client.get("/api/v1/sales/saved-slips/", {"seller": seller.pk})
        assert list_resp.status_code == 200
        assert len(list_resp.json()["results"][0]["additional_costs"]) == 3


@pytest.mark.django_db
class TestPartyShiftsAndFilters:
    def test_party_detail_shift_summary_and_filters(self, trading_ctx):
        org = trading_ctx["org"]
        seller = trading_ctx["seller"]
        buyer = trading_ctx["buyer"]
        product = trading_ctx["product"]
        client = trading_ctx["client"]

        Sale.objects.create(
            organization=org,
            seller=seller,
            buyer=buyer,
            product=product,
            sale_date=date(2026, 12, 10),
            shift="morning",
            quantity=Decimal("10.000"),
            price_per_kg=Decimal("100.00"),
        )
        Sale.objects.create(
            organization=org,
            seller=seller,
            buyer=buyer,
            product=product,
            sale_date=date(2026, 12, 10),
            shift="evening",
            quantity=Decimal("15.500"),
            price_per_kg=Decimal("100.00"),
        )
        Sale.objects.create(
            organization=org,
            seller=seller,
            buyer=buyer,
            product=product,
            sale_date=date(2026, 12, 11),
            shift="morning",
            quantity=Decimal("20.000"),
            price_per_kg=Decimal("100.00"),
        )
        cancelled = Sale.objects.create(
            organization=org,
            seller=seller,
            buyer=buyer,
            product=product,
            sale_date=date(2026, 12, 12),
            shift="night",
            quantity=Decimal("5.000"),
            price_per_kg=Decimal("100.00"),
        )
        cancelled.cancel()

        # Manual payment should NOT match shift filter
        Transaction.objects.create(
            organization=org,
            party=seller,
            entry_type=Transaction.EntryType.PAYMENT,
            amount=Decimal("-500.00"),
            date=date(2026, 12, 10),
        )

        # Party list includes total_shifts / shifts and supports ?shift= filtering
        plist = client.get("/api/v1/parties/", {"type": "seller"})
        assert plist.status_code == 200
        prows = {p["id"]: p for p in plist.json()["results"]}
        assert prows[seller.pk]["total_shifts"] == 3
        assert prows[seller.pk]["shifts"] == ["evening", "morning"]
        assert prows[trading_ctx["other_seller"].pk]["total_shifts"] == 0
        assert prows[trading_ctx["other_seller"].pk]["shifts"] == []

        pfiltered = client.get("/api/v1/parties/", {"type": "seller", "shift": "evening"})
        assert pfiltered.status_code == 200
        assert [p["id"] for p in pfiltered.json()["results"]] == [seller.pk]
        assert pfiltered.json()["results"][0]["total_shifts"] == 1

        # Party list sorting by total_shifts and shift name
        sort_desc = client.get("/api/v1/parties/", {"type": "seller", "ordering": "-total_shifts"})
        assert sort_desc.status_code == 200
        assert [p["id"] for p in sort_desc.json()["results"]] == [
            seller.pk,
            trading_ctx["other_seller"].pk,
        ]

        sort_asc = client.get("/api/v1/parties/", {"type": "seller", "ordering": "total_shifts"})
        assert sort_asc.status_code == 200
        assert [p["id"] for p in sort_asc.json()["results"]] == [
            trading_ctx["other_seller"].pk,
            seller.pk,
        ]

        sort_shift = client.get("/api/v1/parties/", {"type": "seller", "ordering": "shift"})
        assert sort_shift.status_code == 200
        assert [p["id"] for p in sort_shift.json()["results"]] == [
            seller.pk,
            trading_ctx["other_seller"].pk,
        ]

        sort_shift_desc = client.get("/api/v1/parties/", {"type": "seller", "ordering": "-shift"})
        assert sort_shift_desc.status_code == 200
        assert [p["id"] for p in sort_shift_desc.json()["results"]] == [
            seller.pk,
            trading_ctx["other_seller"].pk,
        ]

        # Party list combined filters: date + shift + party
        date_only = client.get("/api/v1/parties/", {"type": "seller", "date": "2026-12-11"})
        assert date_only.status_code == 200
        assert [p["id"] for p in date_only.json()["results"]] == [seller.pk]
        assert date_only.json()["results"][0]["total_shifts"] == 1

        party_filter = client.get("/api/v1/parties/", {"party": str(seller.pk)})
        assert party_filter.status_code == 200
        assert [p["id"] for p in party_filter.json()["results"]] == [seller.pk]

        bad_party = client.get("/api/v1/parties/", {"party": "abc"})
        assert bad_party.status_code == 200
        assert bad_party.json()["results"] == []

        # Shift dropdown options endpoint
        shifts_resp = client.get("/api/v1/parties/shifts/", {"type": "seller"})
        assert shifts_resp.status_code == 200
        assert shifts_resp.json()["shifts"] == ["evening", "morning"]

        # Sales list supports party= (seller OR buyer) and date=
        sales_party = client.get(
            "/api/v1/sales/",
            {"party": buyer.pk, "date": "2026-12-10", "shift": "evening"},
        )
        assert sales_party.status_code == 200
        assert len(sales_party.json()["results"]) == 1

        # Party detail (seller)
        detail = client.get(f"/api/v1/parties/{seller.pk}/")
        assert detail.status_code == 200
        assert detail.json()["total_shifts"] == 3
        assert detail.json()["shifts"] == ["evening", "morning"]
        summary = detail.json()["shift_summary"]
        assert summary["total_shifts"] == 3
        assert summary["total_shift_names"] == 2
        assert summary["total_sales"] == 3
        assert summary["total_quantity_kg"] == "45.500"
        assert summary["total_amount"] == "4550.00"
        assert len(summary["shifts"]) == 2
        assert len(summary["shift_batches"]) == 3

        # Filtered party detail
        filtered = client.get(f"/api/v1/parties/{seller.pk}/", {"shift": "morning"})
        assert filtered.status_code == 200
        f_summary = filtered.json()["shift_summary"]
        assert f_summary["total_shifts"] == 2
        assert f_summary["total_sales"] == 2
        assert f_summary["total_quantity_kg"] == "30.000"

        # Buyer party detail works too
        buyer_detail = client.get(f"/api/v1/parties/{buyer.pk}/")
        assert buyer_detail.status_code == 200
        assert buyer_detail.json()["shift_summary"]["total_shifts"] == 3

        # Party ledger shift filter
        ledger_resp = client.get(f"/api/v1/parties/{seller.pk}/ledger/", {"shift": "evening"})
        assert ledger_resp.status_code == 200
        results = ledger_resp.json()["results"]
        assert len(results) == 1
        assert results[0]["shift"] == "evening"
        assert results[0]["quantity"] == "15.500"

        # Party transactions shift filter
        txn_resp = client.get(
            f"/api/v1/parties/{seller.pk}/transactions/",
            {"shift": "morning"},
        )
        assert txn_resp.status_code == 200
        txn_results = txn_resp.json()["results"]
        assert len(txn_results) == 2
        assert all(t["shift"] == "morning" for t in txn_results)


@pytest.mark.django_db
class TestBulkAllShiftsActions:
    def test_bulk_commission_and_costs_for_all_and_multiple_shifts(self, trading_ctx):
        org = trading_ctx["org"]
        seller = trading_ctx["seller"]
        buyer = trading_ctx["buyer"]
        product = trading_ctx["product"]
        client = trading_ctx["client"]
        sale_date = date(2026, 12, 15)

        s1 = Sale.objects.create(
            organization=org,
            seller=seller,
            buyer=buyer,
            product=product,
            sale_date=sale_date,
            shift="morning",
            quantity=Decimal("10.000"),
            price_per_kg=Decimal("100.00"),
        )
        s2 = Sale.objects.create(
            organization=org,
            seller=seller,
            buyer=buyer,
            product=product,
            sale_date=sale_date,
            shift="morning",
            quantity=Decimal("10.000"),
            price_per_kg=Decimal("100.00"),
        )
        s3 = Sale.objects.create(
            organization=org,
            seller=seller,
            buyer=buyer,
            product=product,
            sale_date=sale_date,
            shift="evening",
            quantity=Decimal("10.000"),
            price_per_kg=Decimal("100.00"),
        )

        # Commission override for ALL shifts (omitting shift) — flat 300 -> 100 each
        resp = client.post(
            "/api/v1/sales/bulk-commission-override/",
            {"date": str(sale_date), "commission_override": "300.00"},
            format="json",
        )
        assert resp.status_code == 200
        assert resp.json()["updated_count"] == 3
        assert resp.json()["shift"] == "all"
        assert resp.json()["shifts"] == ["evening", "morning"]
        for s in (s1, s2, s3):
            s.refresh_from_db()
            assert s.commission == Decimal("100.00")

        # Commission override for multiple specific shifts — percentage 10%
        resp2 = client.post(
            "/api/v1/sales/bulk-commission-override/",
            {
                "date": str(sale_date),
                "shifts": ["morning", "evening"],
                "commission_rate": "10.00",
            },
            format="json",
        )
        assert resp2.status_code == 200
        assert resp2.json()["mode"] == "percentage"
        for s in (s1, s2, s3):
            s.refresh_from_db()
            assert s.commission == Decimal("100.00")

        # Bulk shift costs split_all across all shifts: 300 -> morning 200 (2 sales), evening 100 (1 sale)
        cost_resp = client.post(
            "/api/v1/sales/bulk-add-shift-costs/",
            {
                "date": str(sale_date),
                "shift": "all",
                "costs": [{"name": "Labour", "amount": "300.00"}],
            },
            format="json",
        )
        assert cost_resp.status_code == 201
        cbody = cost_resp.json()
        assert cbody["sales_updated"] == 3
        assert cbody["apply_mode"] == "split_all"
        assert cbody["shifts"] == ["evening", "morning"]
        by_shift = {c["shift"]: c["amount"] for c in cbody["costs_added"]}
        assert by_shift == {"evening": "100.00", "morning": "200.00"}
        for s in (s1, s2, s3):
            s.refresh_from_db()
            assert s.additional_costs_total == Decimal("100.00")

        # Bulk shift costs per_shift across all shifts: 50 full to EACH shift
        per_shift_resp = client.post(
            "/api/v1/sales/bulk-add-shift-costs/",
            {
                "date": str(sale_date),
                "shifts": ["morning", "evening"],
                "apply_mode": "per_shift",
                "costs": [{"name": "Gate Fee", "amount": "50.00"}],
            },
            format="json",
        )
        assert per_shift_resp.status_code == 201
        ps_amounts = {c["shift"]: c["amount"] for c in per_shift_resp.json()["costs_added"]}
        assert ps_amounts == {"evening": "50.00", "morning": "50.00"}
        s1.refresh_from_db()
        s3.refresh_from_db()
        assert s1.additional_costs_total == Decimal("125.00")
        assert s3.additional_costs_total == Decimal("150.00")
