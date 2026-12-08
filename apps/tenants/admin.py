from django.contrib import admin

from .models import AdditionalCost, Membership, Organization, OrganizationConfig


class MembershipInline(admin.TabularInline):
    model = Membership
    extra = 0
    fields = ["user", "role", "is_active"]


class OrganizationConfigInline(admin.StackedInline):
    model = OrganizationConfig
    can_delete = False
    verbose_name = "Configuration"
    fields = ["commission_rate"]


class AdditionalCostInline(admin.TabularInline):
    model = AdditionalCost
    extra = 0
    fields = ["name", "cost_type", "amount", "is_active"]


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ["name", "slug", "get_commission_rate", "is_active", "created_at"]
    search_fields = ["name", "slug"]
    prepopulated_fields = {"slug": ("name",)}
    inlines = [OrganizationConfigInline, AdditionalCostInline, MembershipInline]

    @admin.display(description="Commission Rate (%)")
    def get_commission_rate(self, obj):
        try:
            return f"{obj.config.commission_rate}%"
        except OrganizationConfig.DoesNotExist:
            return "—"


@admin.register(OrganizationConfig)
class OrganizationConfigAdmin(admin.ModelAdmin):
    list_display = ["organization", "commission_rate", "updated_at"]
    search_fields = ["organization__name"]
    fields = ["organization", "commission_rate"]


@admin.register(AdditionalCost)
class AdditionalCostAdmin(admin.ModelAdmin):
    list_display = ["name", "organization", "cost_type", "amount", "is_active"]
    list_filter = ["cost_type", "is_active", "organization"]
    search_fields = ["name", "organization__name"]


@admin.register(Membership)
class MembershipAdmin(admin.ModelAdmin):
    list_display = ["user", "organization", "role", "is_active"]
    list_filter = ["role", "is_active"]
    search_fields = ["user__email", "organization__name"]
