from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from django.db import transaction

from apps.core.permissions import IsOrganizationMember, has_organization_permission
from apps.organizations.serializers import OrganizationSerializer


class OrganizationProfileView(APIView):
    permission_classes = [IsAuthenticated, IsOrganizationMember]

    def _check_manage_permission(self, request):
        if not has_organization_permission(request.membership, "organization.manage"):
            raise PermissionDenied("You do not have permission to manage organization settings.")

    def get(self, request):
        if not has_organization_permission(request.membership, "organization.manage") and not has_organization_permission(
            request.membership, "department.read"
        ):
            raise PermissionDenied("You do not have permission to view organization settings.")
        return Response(OrganizationSerializer(request.organization, context={"request": request}).data)

    @transaction.atomic
    def patch(self, request):
        self._check_manage_permission(request)
        serializer = OrganizationSerializer(
            request.organization,
            data=request.data,
            partial=True,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)
