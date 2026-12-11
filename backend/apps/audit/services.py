from apps.audit.models import AuditLog


def record_audit_event(*, request, action, entity_type, object_id=None, metadata=None):
    membership = getattr(request, "membership", None)
    if membership is None:
        return None

    return AuditLog.objects.create(
        organization=membership.organization,
        actor=request.user if request.user.is_authenticated else None,
        action=action,
        entity_type=entity_type,
        object_id=object_id,
        metadata=metadata or {},
        ip_address=request.META.get("REMOTE_ADDR"),
    )
