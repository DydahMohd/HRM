from rest_framework.exceptions import PermissionDenied


def get_active_membership(request):
    membership = getattr(request, "membership", None)
    if membership is None or membership.status != "active":
        raise PermissionDenied("An active organization membership is required.")
    return membership


def organization_queryset(request, queryset):
    membership = get_active_membership(request)
    return queryset.filter(organization_id=membership.organization_id)
