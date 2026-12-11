from rest_framework.permissions import IsAuthenticated
from rest_framework.viewsets import ReadOnlyModelViewSet

from apps.audit.models import AuditLog
from apps.audit.serializers import AuditLogSerializer
from apps.core.permissions import HasOrganizationPermission, IsOrganizationMember
from apps.core.tenancy import organization_queryset


class AuditLogViewSet(ReadOnlyModelViewSet):
    serializer_class = AuditLogSerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember, HasOrganizationPermission]
    required_permission = "audit.read"

    def get_queryset(self):
        return (
            organization_queryset(self.request, AuditLog.objects.all())
            .select_related("actor")
            .order_by("-created_at")
        )
