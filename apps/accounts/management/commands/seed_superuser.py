"""Management command to seed the default superuser.

Usage:
    python manage.py seed_superuser
    python manage.py seed_superuser --email admin@gmail.com --password 12345678

Idempotent: re-running updates the password if the user already exists.
"""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

User = get_user_model()

DEFAULT_EMAIL = "admin@gmail.com"
DEFAULT_PASSWORD = "12345678"


class Command(BaseCommand):
    help = "Seed a superuser account (idempotent)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--email",
            default=DEFAULT_EMAIL,
            help=f"Superuser email (default: {DEFAULT_EMAIL})",
        )
        parser.add_argument(
            "--password",
            default=DEFAULT_PASSWORD,
            help="Superuser password (default: 12345678)",
        )
        parser.add_argument(
            "--full-name",
            default="Admin",
            dest="full_name",
            help="Superuser full name (default: Admin)",
        )

    def handle(self, *args, **options):
        email = options["email"].lower()
        password = options["password"]
        full_name = options["full_name"]

        user, created = User.objects.get_or_create(
            email=email,
            defaults={
                "full_name": full_name,
                "is_staff": True,
                "is_superuser": True,
                "is_active": True,
            },
        )

        if created:
            user.set_password(password)
            user.save(update_fields=["password"])
            self.stdout.write(self.style.SUCCESS(f"Superuser created: {email}"))
        else:
            # Update flags and password in case the existing account was demoted
            updated = False
            if not user.is_superuser or not user.is_staff or not user.is_active:
                user.is_superuser = True
                user.is_staff = True
                user.is_active = True
                updated = True
            user.set_password(password)
            user.save(update_fields=["password", "is_superuser", "is_staff", "is_active"])
            self.stdout.write(self.style.WARNING(f"Superuser already exists, password reset: {email}"))
