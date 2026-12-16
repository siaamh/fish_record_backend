from django.contrib import admin

from .models import Buyer, Party, Product, Sale, SavedSlip, Seller, ShiftCost, Transaction


@admin.register(Party)
class PartyAdmin(admin.ModelAdmin):
    list_display = ["name", "type", "organization", "phone", "is_active", "created_at"]
    list_filter = ["type", "is_active", "organization"]
    search_fields = ["name", "phone"]


class TransactionInline(admin.TabularInline):
    model = Transaction
    extra = 0
    fields = ["entry_type", "amount", "date", "description", "payment_method"]
    readonly_fields = ["entry_type", "amount", "date", "description"]
    can_delete = False
    ordering = ["-date"]


@admin.register(Seller)
class SellerAdmin(admin.ModelAdmin):
    list_display = ["name", "organization", "phone", "credit", "is_active", "created_at"]
    list_filter = ["is_active", "organization"]
    search_fields = ["name", "phone"]
    readonly_fields = ["credit", "debit", "created_at", "updated_at"]
    fieldsets = (
        (None, {"fields": ("organization", "name", "phone", "address", "is_active")}),
        ("Balances", {"fields": ("credit", "debit")}),
        ("Timestamps", {"fields": ("created_at", "updated_at")}),
    )
    inlines = [TransactionInline]

    def get_queryset(self, request):
        return super().get_queryset(request).filter(type=Party.Type.SELLER)

    def save_model(self, request, obj, form, change):
        obj.type = Party.Type.SELLER
        super().save_model(request, obj, form, change)


@admin.register(Buyer)
class BuyerAdmin(admin.ModelAdmin):
    list_display = ["name", "organization", "phone", "debit", "is_active", "created_at"]
    list_filter = ["is_active", "organization"]
    search_fields = ["name", "phone"]
    readonly_fields = ["credit", "debit", "created_at", "updated_at"]
    fieldsets = (
        (None, {"fields": ("organization", "name", "phone", "address", "is_active")}),
        ("Balances", {"fields": ("credit", "debit")}),
        ("Timestamps", {"fields": ("created_at", "updated_at")}),
    )
    inlines = [TransactionInline]

    def get_queryset(self, request):
        return super().get_queryset(request).filter(type=Party.Type.BUYER)

    def save_model(self, request, obj, form, change):
        obj.type = Party.Type.BUYER
        super().save_model(request, obj, form, change)


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ["name", "organization", "is_active"]
    list_filter = ["is_active", "organization"]
    search_fields = ["name"]


@admin.register(Sale)
class SaleAdmin(admin.ModelAdmin):
    list_display = ["id", "seller", "buyer", "product", "sale_date", "total", "commission", "is_cancelled"]
    list_filter = ["is_cancelled", "sale_date", "organization"]
    search_fields = ["seller__name", "buyer__name", "product__name"]
    readonly_fields = ["total", "commission", "net_to_seller", "cancelled_at", "created_by"]


@admin.register(Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = ["party", "entry_type", "amount", "date", "payment_method", "description", "created_at"]
    list_filter = ["entry_type", "payment_method", "organization", "date"]
    search_fields = ["party__name", "description", "reference_note"]
    readonly_fields = ["sale", "created_by", "created_at"]


@admin.register(ShiftCost)
class ShiftCostAdmin(admin.ModelAdmin):
    list_display = ["name", "organization", "date", "shift", "amount", "created_by", "created_at"]
    list_filter = ["organization", "date", "shift"]
    search_fields = ["name", "organization__name"]
    readonly_fields = ["created_by", "created_at"]


@admin.register(SavedSlip)
class SavedSlipAdmin(admin.ModelAdmin):
    list_display = ["seller", "organization", "date", "shift", "file", "created_by", "created_at"]
    list_filter = ["organization", "date", "shift"]
    search_fields = ["seller__name", "organization__name"]
    readonly_fields = ["created_by", "created_at"]
