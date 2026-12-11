import calendar
from datetime import date, timedelta

from django.db.models import Count, Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import HasOrganizationPermission, IsOrganizationMember, has_organization_permission
from apps.employees.models import Employee, EmploymentContract


class DashboardQuerySerializer(serializers.Serializer):
    period = serializers.ChoiceField(
        choices=["week", "month", "quarter"],
        default="month",
        required=False,
    )


def _month_ends(today: date, count: int = 6):
    current_month = today.year * 12 + today.month - 1
    for offset in range(count - 1, -1, -1):
        year, month_zero_based = divmod(current_month - offset, 12)
        month = month_zero_based + 1
        yield min(date(year, month, calendar.monthrange(year, month)[1]), today)


def _workforce_trend(organization_id, today):
    entries = []
    for period_end in _month_ends(today):
        employee_count = (
            Employee.objects.filter(
                organization_id=organization_id,
                employment_contracts__status__in=[
                    EmploymentContract.Status.ACTIVE,
                    EmploymentContract.Status.COMPLETED,
                    EmploymentContract.Status.TERMINATED,
                ],
                employment_contracts__start_date__lte=period_end,
            )
            .filter(
                Q(employment_contracts__end_date__isnull=True)
                | Q(employment_contracts__end_date__gt=period_end)
            )
            .values("pk")
            .distinct()
            .count()
        )
        entries.append({"period": period_end.strftime("%Y-%m"), "headcount": employee_count})
    return entries if any(entry["headcount"] for entry in entries) else []


class DashboardSummaryView(APIView):
    permission_classes = [
        IsAuthenticated,
        IsOrganizationMember,
        HasOrganizationPermission,
    ]
    required_permission = "dashboard.view"

    def get(self, request):
        query = DashboardQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        today = timezone.localdate()
        period_days = {"week": 7, "month": 30, "quarter": 90}
        start_date = today - timedelta(days=period_days[query.validated_data["period"]])
        employees = Employee.objects.filter(organization_id=request.organization.pk)

        department_rows = (
            employees.filter(
                status__in=[Employee.Status.ACTIVE, Employee.Status.ON_LEAVE],
                department__isnull=False,
            )
            .values("department_id", "department__name")
            .annotate(employee_count=Count("pk"))
            .order_by("department__name")
        )

        recent_hires = []
        can_view_hire_names = (
            has_organization_permission(request.membership, "employee.read.all")
            or has_organization_permission(request.membership, "employee.read.team")
        )
        if can_view_hire_names:
            hires = employees.filter(hire_date__gte=start_date, hire_date__lte=today).select_related(
                "department",
                "position",
            )
            if not has_organization_permission(request.membership, "employee.read.all"):
                hires = hires.filter(manager__user_id=request.user.pk)
            recent_hires = [
                {
                    "id": str(employee.pk),
                    "name": f"{employee.first_name} {employee.last_name}",
                    "position": employee.position.title if employee.position else "",
                    "department": employee.department.name if employee.department else "",
                    "startDate": employee.hire_date.isoformat(),
                }
                for employee in hires.order_by("-hire_date", "last_name", "first_name")[:8]
            ]

        data = {
            "asOf": timezone.now().isoformat(),
            "metrics": {
                "totalEmployees": employees.count(),
                "activeEmployees": employees.filter(status=Employee.Status.ACTIVE).count(),
                "employeesOnLeave": employees.filter(status=Employee.Status.ON_LEAVE).count(),
                "newHires": employees.filter(hire_date__gte=start_date, hire_date__lte=today).count(),
            },
            "workforceTrend": _workforce_trend(request.organization.pk, today),
            "departmentDistribution": [
                {
                    "departmentId": str(row["department_id"]),
                    "name": row["department__name"],
                    "employeeCount": row["employee_count"],
                }
                for row in department_rows
            ],
            "recentHires": recent_hires,
        }
        return Response(data)
