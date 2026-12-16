"""Seed plans/system settings and backfill subscriptions for existing orgs."""
from datetime import timedelta

from django.db import migrations
from django.utils import timezone


def seed_and_backfill(apps, schema_editor):
    Plan = apps.get_model("billing", "Plan")
    Subscription = apps.get_model("billing", "Subscription")
    SystemSetting = apps.get_model("billing", "SystemSetting")
    Organization = apps.get_model("tenants", "Organization")

    if not SystemSetting.objects.exists():
        SystemSetting.objects.create(id=1, trial_days=28, trial_enabled=True)

    if not Plan.objects.exists():
        Plan.objects.create(
            code="basic", name="বেসিক", price="500.00", currency="BDT",
            billing_interval="monthly", max_users=3, max_sales_per_month=500,
            features=["parties", "sales", "payments"], is_active=True, sort_order=10,
        )
        Plan.objects.create(
            code="pro", name="প্রো", price="1500.00", currency="BDT",
            billing_interval="monthly", max_users=20, max_sales_per_month=None,
            features=["parties", "sales", "payments", "reports", "api"],
            is_active=True, sort_order=20,
        )

    now = timezone.now()
    trial_days = SystemSetting.objects.first().trial_days
    for org in Organization.objects.all():
        if Subscription.objects.filter(organization_id=org.pk).exists():
            continue
        created_at = getattr(org, "created_at", None) or now
        trial_ends_at = created_at + timedelta(days=trial_days)
        if now >= trial_ends_at:
            # Existing orgs have already used up the trial window – locked now.
            Subscription.objects.create(
                organization_id=org.pk,
                status="expired",
                trial_ends_at=trial_ends_at,
            )
        else:
            Subscription.objects.create(
                organization_id=org.pk,
                status="trialing",
                trial_ends_at=trial_ends_at,
            )


def unseed(apps, schema_editor):
    Subscription = apps.get_model("billing", "Subscription")
    Plan = apps.get_model("billing", "Plan")
    SystemSetting = apps.get_model("billing", "SystemSetting")
    Subscription.objects.all().delete()
    Plan.objects.filter(code__in=["basic", "pro"]).delete()
    SystemSetting.objects.all().delete()


class Migration(migrations.Migration):

    dependencies = [
        ("billing", "0001_initial"),
        ("tenants", "0004_add_additional_cost"),
    ]

    operations = [
        migrations.RunPython(seed_and_backfill, unseed),
    ]
