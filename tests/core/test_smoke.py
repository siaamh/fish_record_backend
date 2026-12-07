"""Smoke tests: settings load, DB round-trip, User creation."""
import pytest
from django.contrib.auth import get_user_model
from django.test import TestCase

User = get_user_model()


@pytest.mark.django_db
class TestUserCreation:
    def test_create_user_stores_email(self):
        u = User.objects.create_user(email="a@b.com", full_name="Alice", password="pass1234")
        assert u.email == "a@b.com"
        assert u.full_name == "Alice"
        assert u.is_active is True
        assert u.is_staff is False

    def test_create_superuser(self):
        su = User.objects.create_superuser(email="admin@example.com", full_name="Admin", password="admin1234")
        assert su.is_staff is True
        assert su.is_superuser is True

    def test_user_str(self):
        u = User.objects.create_user(email="str@test.com", full_name="X", password="pass1234")
        assert str(u) == "str@test.com"
