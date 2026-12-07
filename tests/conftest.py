"""Global pytest fixtures – expanded per deliverable."""
import pytest
from django.contrib.auth import get_user_model

User = get_user_model()


@pytest.fixture
def user(db):
    return User.objects.create_user(
        email="test@example.com",
        full_name="Test User",
        password="TestPass123!",
    )
