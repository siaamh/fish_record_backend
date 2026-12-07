"""Tenant/membership views – stub; expanded in Deliverable 2."""
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import OrganizationSerializer


class CurrentOrganizationView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        org = request.user.membership.organization  # type: ignore[union-attr]
        serializer = OrganizationSerializer(org)
        return Response(serializer.data)
