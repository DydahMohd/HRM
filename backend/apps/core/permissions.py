from django.db import models
from rest_framework.permissions import BasePermission, IsAuthenticated

from apps.accounts.models import Membership


class IsOrganizationMember(BasePermission):
    message = "An active organization membership is required."

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False

        organization_id = getattr(request.auth, "get", lambda _key, _default=None: None)(
            "organization_id",
        )
        if not organization_id:
            return False

        membership = (
            Membership.objects.select_related("organization")
            .filter(
                organization_id=organization_id,
                user_id=request.user.pk,
                status=Membership.Status.ACTIVE,
                organization__status="active",
            )
            .first()
        )
        if membership is None:
            return False

        request.membership = membership
        request.organization = membership.organization
        return True


class HasOrganizationPermission(BasePermission):
    message = "You do not have permission to perform this action."

    def has_permission(self, request, view):
        membership = getattr(request, "membership", None)
        required = getattr(view, "required_permission", None)
        if membership is None or required is None:
            return False

        codes = [required] if isinstance(required, str) else list(required)
        assigned = {
            code
            for code in codes
            if has_organization_permission(membership, code)
        }
        if getattr(view, "require_all_permissions", False):
            return set(codes).issubset(assigned)
        return bool(assigned.intersection(codes))

class OrganizationScopedPermission(IsAuthenticated, IsOrganizationMember):
    pass


def has_organization_permission(membership, code: str) -> bool:
    return membership.roles.filter(
        models.Q(organization__isnull=True)
        | models.Q(organization_id=membership.organization_id),
        permissions__code=code,
    ).exists()
