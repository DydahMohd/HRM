from django.db.models import Count
from uuid import UUID
from rest_framework import filters
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import ModelViewSet

from apps.core.permissions import HasOrganizationPermission, IsOrganizationMember, has_organization_permission
from apps.departments.models import Branch, Department, JobGrade, Position, WorkLocation
from apps.departments.serializers import (
    BranchSerializer,
    DepartmentSerializer,
    JobGradeSerializer,
    PositionSerializer,
    WorkLocationSerializer,
)
from apps.employees.models import Employee


class DepartmentAccessPermission(HasOrganizationPermission):
    def has_permission(self, request, view):
        if getattr(view, "action", "") in {"list", "retrieve"}:
            view.required_permission = "department.read"
        else:
            view.required_permission = "department.manage"
        return super().has_permission(request, view)


class OrganizationModelViewSet(ModelViewSet):
    permission_classes = [IsAuthenticated, IsOrganizationMember, DepartmentAccessPermission]
    http_method_names = ["get", "post", "put", "patch", "head", "options"]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    pagination_class = None

    class Pagination(PageNumberPagination):
        page_size = 25
        page_size_query_param = "page_size"
        max_page_size = 100

    pagination_class = Pagination

    def perform_create(self, serializer):
        serializer.save(organization=self.request.organization)

    def get_queryset(self):
        queryset = self.queryset.filter(organization_id=self.request.organization.pk)
        status_value = self.request.query_params.get("status")
        if status_value:
            if status_value not in {"active", "inactive"}:
                raise ValidationError({"status": "Choose a valid status."})
            queryset = queryset.filter(status=status_value)
        department_id = self.request.query_params.get("department")
        if department_id and hasattr(self.queryset.model, "department"):
            try:
                UUID(department_id)
            except ValueError as exc:
                raise ValidationError({"department": "Provide a valid department UUID."}) from exc
            queryset = queryset.filter(department_id=department_id)
        return queryset


class DepartmentViewSet(OrganizationModelViewSet):
    queryset = Department.objects.select_related("parent", "manager").annotate(
        employee_count=Count("employees")
    ).order_by("name", "pk")
    serializer_class = DepartmentSerializer
    search_fields = ["name", "code", "description"]
    ordering_fields = ["name", "code", "status"]


class PositionViewSet(OrganizationModelViewSet):
    queryset = Position.objects.select_related("department", "grade", "reporting_position").order_by("title", "pk")
    serializer_class = PositionSerializer
    search_fields = ["title", "code", "description", "required_qualifications"]
    ordering_fields = ["title", "code", "status"]


class BranchViewSet(OrganizationModelViewSet):
    queryset = Branch.objects.select_related("manager").order_by("name", "pk")
    serializer_class = BranchSerializer
    search_fields = ["name", "code", "address"]
    ordering_fields = ["name", "code", "status"]


class JobGradeViewSet(OrganizationModelViewSet):
    queryset = JobGrade.objects.order_by("code", "pk")
    serializer_class = JobGradeSerializer
    search_fields = ["name", "code", "description"]
    ordering_fields = ["code", "name", "status"]


class WorkLocationViewSet(OrganizationModelViewSet):
    queryset = WorkLocation.objects.select_related("branch").order_by("name", "pk")
    serializer_class = WorkLocationSerializer
    search_fields = ["name", "address"]
    ordering_fields = ["name", "kind", "status"]


class OrganizationChartView(APIView):
    permission_classes = [IsAuthenticated, IsOrganizationMember]

    def get(self, request):
        if not has_organization_permission(request.membership, "department.read"):
            from rest_framework.exceptions import PermissionDenied

            raise PermissionDenied("You do not have permission to view the organization chart.")

        organization_id = request.organization.pk
        departments = Department.objects.filter(organization_id=organization_id).select_related(
            "parent", "manager"
        ).prefetch_related("positions").order_by("name")
        department_rows = [
            {
                "id": str(department.pk),
                "name": department.name,
                "code": department.code,
                "parent_id": str(department.parent_id) if department.parent_id else None,
                "manager": (
                    " ".join(
                        part
                        for part in (
                            department.manager.first_name,
                            department.manager.middle_name,
                            department.manager.last_name,
                        )
                        if part
                    )
                    if department.manager_id
                    else None
                ),
                "employee_count": department.employees.count(),
                "positions": [
                    {
                        "id": str(position.pk),
                        "title": position.title,
                        "reports_to": position.reporting_position.title if position.reporting_position_id else None,
                    }
                    for position in department.positions.all()
                ],
            }
            for department in departments
        ]
        employee_rows = []
        if has_organization_permission(request.membership, "employee.read.all"):
            employee_rows = [
                {
                    "id": str(employee.pk),
                    "name": " ".join(part for part in (employee.first_name, employee.last_name) if part),
                    "department_id": str(employee.department_id) if employee.department_id else None,
                    "manager_id": str(employee.manager_id) if employee.manager_id else None,
                    "manager": (
                        " ".join(part for part in (employee.manager.first_name, employee.manager.last_name) if part)
                        if employee.manager_id
                        else None
                    ),
                    "position": employee.position.title if employee.position_id else None,
                }
                for employee in Employee.objects.filter(organization_id=organization_id)
                .select_related("position", "manager")
                .order_by("last_name", "first_name")
            ]
        leadership = [employee for employee in employee_rows if employee["manager_id"] is None]
        return Response(
            {
                "organization": request.organization.name,
                "departments": department_rows,
                "employees": employee_rows,
                "leadership": leadership,
            }
        )
