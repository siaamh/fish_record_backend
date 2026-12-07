"""Auth views – thin wrappers over simplejwt + custom logic."""
from django.utils.translation import gettext_lazy as _
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView

from .serializers import CustomTokenObtainPairSerializer, RegisterSerializer


class LoginView(TokenObtainPairView):
    """POST /api/v1/auth/login/"""

    serializer_class = CustomTokenObtainPairSerializer
    # Throttle applied by name in settings: "auth"
    throttle_scope = "auth"


class RegisterView(APIView):
    """POST /api/v1/auth/register/ – create user + organization, return tokens."""

    permission_classes = [AllowAny]
    throttle_scope = "auth"

    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {"error": {"code": "validation_error", "message": _("ইনপুট ডেটা সঠিক নয়।"), "fields": serializer.errors}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        data = serializer.save()
        return Response(data, status=status.HTTP_201_CREATED)


class LogoutView(APIView):
    """POST /api/v1/auth/logout/ – blacklists the refresh token."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        refresh_token = request.data.get("refresh")
        if not refresh_token:
            return Response(
                {"error": {"code": "missing_token", "message": _("refresh টোকেন প্রয়োজন।"), "fields": {}}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            token = RefreshToken(refresh_token)
            token.blacklist()
        except TokenError:
            pass  # Already blacklisted or invalid; still return 200
        return Response(status=status.HTTP_204_NO_CONTENT)
