from rest_framework.permissions import BasePermission

from apps.core.permissions import has_organization_permission


class EmployeeAccessPermission(BasePermission):
    message = "You do not have permission to access this employee operation."

    def has_permission(self, request, view):
        membership = getattr(request, "membership", None)
        if membership is None:
            return False

        action = getattr(view, "action", "")
        if action in {"list", "retrieve"}:
            return any(
                has_organization_permission(membership, code)
                for code in (
                    "employee.read.all",
                    "employee.read.basic",
                    "employee.read.team",
                    "employee.read.self",
                )
            )
        if action in {"contracts", "history", "contract_expirations", "notifications", "list"}:
            return any(
                has_organization_permission(membership, code)
                for code in (
                    "employee.contracts.read",
                    "employee.contracts.manage",
                    "employee.history.read",
                )
            )
        if action in {"renew_contract"}:
            return has_organization_permission(membership, "employee.contracts.manage")
        if action in {"documents", "document_download"}:
            if request.method == "GET":
                return any(
                    has_organization_permission(membership, code)
                    for code in ("employee.documents.read", "employee.documents.manage")
                )
            return has_organization_permission(membership, "employee.documents.manage")
        if action == "document_delete":
            return has_organization_permission(membership, "employee.documents.manage")
        if action == "status":
            return has_organization_permission(membership, "employee.status.manage")
        if action == "photo":
            if request.method == "GET":
                return any(
                    has_organization_permission(membership, code)
                    for code in (
                        "employee.read.all",
                        "employee.read.basic",
                        "employee.read.team",
                        "employee.read.self",
                    )
                )
            return has_organization_permission(membership, "employee.photo.manage")
        if action in {"mark_notification_read", "mark_read"}:
            return has_organization_permission(membership, "employee.contracts.read") or has_organization_permission(
                membership,
                "employee.contracts.manage",
            )
        if action in {"create", "update", "partial_update"}:
            return has_organization_permission(membership, "employee.write")
        if action == "deactivate":
            return has_organization_permission(membership, "employee.deactivate")
        return False
