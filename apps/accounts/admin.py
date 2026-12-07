from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.utils.translation import gettext_lazy as _

from .models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    ordering = ["email"]
    list_display = ["email", "full_name", "is_active", "is_staff", "created_at"]
    search_fields = ["email", "full_name", "phone"]
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        (_("ব্যক্তিগত তথ্য"), {"fields": ("full_name", "phone")}),
        (_("অনুমতি"), {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        (_("গুরুত্বপূর্ণ তারিখ"), {"fields": ("last_login", "created_at")}),
    )
    add_fieldsets = (
        (None, {"classes": ("wide",), "fields": ("email", "full_name", "password1", "password2")}),
    )
    readonly_fields = ["created_at", "last_login"]
