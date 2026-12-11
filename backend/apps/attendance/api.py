from datetime import date, timedelta
from uuid import UUID

from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.utils import timezone
from rest_framework import filters, status
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import ModelViewSet, ReadOnlyModelViewSet

from apps.attendance.models import (
    AttendanceBreak,
    AttendanceCorrectionRequest,
    AttendancePolicy,
    AttendanceRecord,
    AttendanceRevision,
    EmployeeShiftAssignment,
    Holiday,
    Shift,
)
from apps.attendance.serializers import (
    AttendanceCorrectionCreateSerializer,
    AttendanceCorrectionReviewSerializer,
    AttendanceCorrectionRequestSerializer,
    AttendancePolicySerializer,
    AttendanceRecordSerializer,
    EmployeeShiftAssignmentSerializer,
    HolidaySerializer,
    ShiftSerializer,
)
from apps.attendance.services import (
    applicable_holiday,
    assert_employee_can_clock,
    derived_nonattendance_status,
    get_attendance_policy,
    get_or_create_attendance_policy,
    is_remote_employee,
    local_datetime,
    organization_today,
    recalculate_attendance,
    schedule_for_employee,
    shift_for_employee,
)
from apps.audit.services import record_audit_event
from apps.core.permissions import IsOrganizationMember, has_organization_permission
from apps.employees.models import Employee
from apps.organizations.models import OrganizationSettings


READ_ATTENDANCE_PERMISSIONS = (
    "attendance.read.all",
    "attendance.read.team",
    "attendance.read.self",
)


def has_permission(request, *codes):
    return any(has_organization_permission(request.membership, code) for code in codes)


def require_permission(request, *codes):
    if not has_permission(request, *codes):
        raise PermissionDenied("You do not have permission to access this attendance operation.")


def employee_scope(request):
    organization_employees = Employee.objects.filter(organization_id=request.organization.pk)
    if has_organization_permission(request.membership, "attendance.read.all"):
        return organization_employees
    queryset = organization_employees.none()
    employee_ids = Employee.objects.filter(
        organization_id=request.organization.pk,
        user_id=request.user.pk,
    ).values_list("pk", flat=True)
    if has_organization_permission(request.membership, "attendance.read.self"):
        queryset = queryset | organization_employees.filter(user_id=request.user.pk)
    if has_organization_permission(request.membership, "attendance.read.team"):
        queryset = queryset | organization_employees.filter(manager_id__in=employee_ids)
    return queryset.distinct()


def get_self_employee(request):
    employees = Employee.objects.filter(
        organization_id=request.organization.pk,
        user_id=request.user.pk,
    ).select_related("work_location_record")
    count = employees.count()
    if not count:
        raise NotFound("No employee profile is linked to this account.")
    if count > 1:
        raise ValidationError({"employee": "More than one employee profile is linked to this account."})
    return employees.get()


class AttendanceSetupPermission(BasePermission):
    message = "You do not have permission to manage attendance configuration."

    def has_permission(self, request, view):
        action_name = getattr(view, "action", "")
        if action_name in {"list", "retrieve"} and request.method in {"GET", "HEAD"}:
            return has_permission(request, "attendance.manage", "attendance.read.all")
        return has_organization_permission(request.membership, "attendance.manage")


class AttendanceReadPermission(BasePermission):
    message = "You do not have permission to view attendance records."

    def has_permission(self, request, view):
        return has_permission(request, *READ_ATTENDANCE_PERMISSIONS)


class AttendanceCorrectionsPermission(BasePermission):
    message = "You do not have permission to access attendance corrections."

    def has_permission(self, request, view):
        action_name = getattr(view, "action", "")
        if action_name in {"list", "retrieve"}:
            return has_permission(request, *READ_ATTENDANCE_PERMISSIONS)
        if action_name == "create":
            return has_organization_permission(request.membership, "attendance.correction.create")
        if action_name in {"approve", "reject"}:
            return has_organization_permission(request.membership, "attendance.correction.approve")
        return False


class AttendanceDashboardPermission(BasePermission):
    def has_permission(self, request, view):
        return has_permission(
            request,
            "attendance.read.all",
            "attendance.read.team",
        )


class AttendanceTodayPermission(BasePermission):
    def has_permission(self, request, view):
        return has_permission(
            request,
            "attendance.read.all",
            "attendance.read.self",
            "attendance.clock",
        )


class AttendancePagination(PageNumberPagination):
    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100


def parse_date_parameter(request, name):
    raw = request.query_params.get(name)
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise ValidationError({name: "Use a valid YYYY-MM-DD date."}) from exc


def validate_uuid_parameter(request, name):
    raw = request.query_params.get(name)
    if not raw:
        return None
    try:
        return UUID(raw)
    except ValueError as exc:
        raise ValidationError({name: "Provide a valid UUID."}) from exc


class AttendanceRecordViewSet(ReadOnlyModelViewSet):
    serializer_class = AttendanceRecordSerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember, AttendanceReadPermission]
    pagination_class = AttendancePagination
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = [
        "employee__employee_number",
        "employee__first_name",
        "employee__last_name",
        "employee__department__name",
        "employee__branch__name",
    ]
    ordering_fields = ["attendance_date", "clock_in_at", "clock_out_at", "status", "late_minutes"]
    ordering = ["-attendance_date", "-clock_in_at"]

    def get_queryset(self):
        queryset = AttendanceRecord.objects.filter(
            organization_id=self.request.organization.pk,
            employee__in=employee_scope(self.request),
        ).select_related(
            "employee",
            "employee__department",
            "employee__branch",
            "employee__work_location_record",
            "shift",
        ).prefetch_related("breaks")
        date_from = parse_date_parameter(self.request, "from")
        date_to = parse_date_parameter(self.request, "to")
        if date_from and date_to and date_from > date_to:
            raise ValidationError({"to": "The end date must be on or after the start date."})
        if date_from:
            queryset = queryset.filter(attendance_date__gte=date_from)
        if date_to:
            queryset = queryset.filter(attendance_date__lte=date_to)
        for parameter, field in (("employee", "employee_id"), ("department", "employee__department_id"), ("branch", "employee__branch_id")):
            identifier = validate_uuid_parameter(self.request, parameter)
            if identifier:
                queryset = queryset.filter(**{field: identifier})
        attendance_status = self.request.query_params.get("status")
        if attendance_status:
            valid_statuses = {value for value, _label in AttendanceRecord.Status.choices}
            if attendance_status not in valid_statuses:
                raise ValidationError({"status": "Choose a valid attendance status."})
            queryset = queryset.filter(status=attendance_status)
        return queryset.distinct()


class AttendanceShiftViewSet(ModelViewSet):
    queryset = Shift.objects.all()
    serializer_class = ShiftSerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember, AttendanceSetupPermission]
    pagination_class = AttendancePagination
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["name", "code"]
    ordering_fields = ["name", "code", "kind", "status"]
    http_method_names = ["get", "post", "put", "patch", "head", "options"]

    def get_queryset(self):
        queryset = Shift.objects.filter(organization_id=self.request.organization.pk)
        status_value = self.request.query_params.get("status")
        if status_value:
            queryset = queryset.filter(status=status_value)
        return queryset

    def perform_create(self, serializer):
        shift = serializer.save(organization=self.request.organization)
        record_audit_event(
            request=self.request,
            action="attendance.shift_created",
            entity_type="attendance_shift",
            object_id=shift.pk,
            metadata={"code": shift.code},
        )

    def perform_update(self, serializer):
        changed = sorted(serializer.validated_data.keys())
        shift = serializer.save()
        record_audit_event(
            request=self.request,
            action="attendance.shift_updated",
            entity_type="attendance_shift",
            object_id=shift.pk,
            metadata={"fields": changed},
        )


class EmployeeShiftAssignmentViewSet(ModelViewSet):
    serializer_class = EmployeeShiftAssignmentSerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember, AttendanceSetupPermission]
    pagination_class = AttendancePagination
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        queryset = EmployeeShiftAssignment.objects.filter(
            organization_id=self.request.organization.pk,
        ).select_related("employee", "shift", "assigned_by")
        employee_id = validate_uuid_parameter(self.request, "employee")
        if employee_id:
            queryset = queryset.filter(employee_id=employee_id)
        return queryset

    @transaction.atomic
    def perform_create(self, serializer):
        employee = serializer.validated_data["employee"]
        Employee.objects.select_for_update().get(
            pk=employee.pk,
            organization_id=self.request.organization.pk,
        )
        effective_from = serializer.validated_data["effective_from"]
        effective_to = serializer.validated_data.get("effective_to")
        overlap = EmployeeShiftAssignment.objects.filter(
            organization_id=self.request.organization.pk,
            employee=employee,
            effective_from__lte=effective_to or date.max,
        ).filter(Q(effective_to__isnull=True) | Q(effective_to__gte=effective_from))
        if overlap.exists():
            raise ValidationError({"effective_from": "This employee already has a shift assignment for that period."})
        assignment = serializer.save(organization=self.request.organization, assigned_by=self.request.user)
        record_audit_event(
            request=self.request,
            action="attendance.shift_assigned",
            entity_type="employee_shift_assignment",
            object_id=assignment.pk,
            metadata={
                "employee_id": str(assignment.employee_id),
                "shift_id": str(assignment.shift_id),
                "effective_from": assignment.effective_from.isoformat(),
            },
        )

    def perform_update(self, serializer):
        assignment = serializer.save()
        record_audit_event(
            request=self.request,
            action="attendance.shift_assignment_updated",
            entity_type="employee_shift_assignment",
            object_id=assignment.pk,
            metadata={"effective_to": assignment.effective_to.isoformat() if assignment.effective_to else None},
        )


class AttendanceHolidayViewSet(ModelViewSet):
    serializer_class = HolidaySerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember, AttendanceSetupPermission]
    pagination_class = AttendancePagination
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["name", "description"]
    ordering_fields = ["date", "name"]
    http_method_names = ["get", "post", "put", "patch", "head", "options"]

    def get_queryset(self):
        queryset = Holiday.objects.filter(organization_id=self.request.organization.pk).prefetch_related("branches")
        date_from = parse_date_parameter(self.request, "from")
        date_to = parse_date_parameter(self.request, "to")
        if date_from and date_to and date_from > date_to:
            raise ValidationError({"to": "The end date must be on or after the start date."})
        if date_from:
            queryset = queryset.filter(date__gte=date_from)
        if date_to:
            queryset = queryset.filter(date__lte=date_to)
        return queryset

    def perform_create(self, serializer):
        holiday = serializer.save(organization=self.request.organization)
        record_audit_event(
            request=self.request,
            action="attendance.holiday_created",
            entity_type="attendance_holiday",
            object_id=holiday.pk,
            metadata={"date": holiday.date.isoformat()},
        )

    def perform_update(self, serializer):
        changed = sorted(serializer.validated_data.keys())
        holiday = serializer.save()
        record_audit_event(
            request=self.request,
            action="attendance.holiday_updated",
            entity_type="attendance_holiday",
            object_id=holiday.pk,
            metadata={"fields": changed},
        )


class AttendancePolicyView(APIView):
    permission_classes = [IsAuthenticated, IsOrganizationMember]

    def get(self, request):
        require_permission(request, "attendance.read.all", "attendance.manage")
        policy = get_or_create_attendance_policy(request.organization)
        return Response(AttendancePolicySerializer(policy, context={"request": request}).data)

    def patch(self, request):
        require_permission(request, "attendance.manage")
        policy = get_or_create_attendance_policy(request.organization)
        serializer = AttendancePolicySerializer(
            policy,
            data=request.data,
            partial=True,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)
        updated = serializer.save()
        record_audit_event(
            request=request,
            action="attendance.policy_updated",
            entity_type="attendance_policy",
            object_id=updated.pk,
            metadata={"fields": sorted(serializer.validated_data.keys())},
        )
        return Response(AttendancePolicySerializer(updated, context={"request": request}).data)


class ClockActionView(APIView):
    permission_classes = [IsAuthenticated, IsOrganizationMember]
    action_name = ""

    @transaction.atomic
    def post(self, request):
        require_permission(request, "attendance.clock")
        employee = get_self_employee(request)
        assert_employee_can_clock(employee)
        now = timezone.now()
        attendance_date = organization_today(request.organization, now)

        if self.action_name == "clock_in":
            from apps.leaves.services import has_full_day_approved_leave

            if has_full_day_approved_leave(employee, attendance_date):
                raise ValidationError(
                    {"attendance": "An approved full-day leave request prevents clocking in on this date."}
                )
            open_record = (
                AttendanceRecord.objects.select_for_update()
                .filter(
                    organization_id=request.organization.pk,
                    employee=employee,
                    clock_in_at__isnull=False,
                    clock_out_at__isnull=True,
                )
                .first()
            )
            if open_record:
                raise ValidationError(
                    {"attendance": "Complete or request a correction for the previous open attendance record first."}
                )
            policy = get_or_create_attendance_policy(request.organization)
            shift = shift_for_employee(employee, attendance_date, policy)
            try:
                with transaction.atomic():
                    record = AttendanceRecord.objects.create(
                        organization=request.organization,
                        employee=employee,
                        shift=shift,
                        attendance_date=attendance_date,
                        clock_in_at=now,
                        status=AttendanceRecord.Status.INCOMPLETE,
                    )
            except IntegrityError as exc:
                raise ValidationError({"attendance": "A clock-in has already been recorded for today."}) from exc
            recalculate_attendance(record, now=now, final=False)
            record.save(
                update_fields=[
                    "status", "late_minutes", "net_working_minutes", "updated_at",
                ]
            )
            audit_action = "attendance.clocked_in"
        else:
            record = (
                AttendanceRecord.objects.select_for_update()
                .filter(
                    organization_id=request.organization.pk,
                    employee=employee,
                    clock_in_at__isnull=False,
                    clock_out_at__isnull=True,
                )
                .order_by("-clock_in_at")
                .first()
            )
            if record is None or record.clock_in_at is None:
                raise ValidationError({"attendance": "Clock in before using this attendance action."})
            if record.clock_out_at:
                raise ValidationError({"attendance": "This attendance record is already clocked out."})
            if now <= record.clock_in_at:
                raise ValidationError({"attendance": "Attendance actions must occur after the recorded clock-in."})

            if self.action_name == "clock_out":
                if record.breaks.filter(ended_at__isnull=True).exists():
                    raise ValidationError({"break": "End the active break before clocking out."})
                record.clock_out_at = now
                recalculate_attendance(record, now=now, final=True)
                record.save(
                    update_fields=[
                        "clock_out_at",
                        "break_duration_minutes",
                        "net_working_minutes",
                        "late_minutes",
                        "early_departure_minutes",
                        "overtime_minutes",
                        "status",
                        "updated_at",
                    ]
                )
                audit_action = "attendance.clocked_out"
            elif self.action_name == "break_start":
                if record.breaks.filter(ended_at__isnull=True).exists():
                    raise ValidationError({"break": "A break is already active."})
                AttendanceBreak.objects.create(
                    organization=request.organization,
                    attendance=record,
                    started_at=now,
                )
                recalculate_attendance(record, now=now, final=False)
                record.save(
                    update_fields=["break_duration_minutes", "net_working_minutes", "updated_at"]
                )
                audit_action = "attendance.break_started"
            else:
                attendance_break = (
                    record.breaks.select_for_update()
                    .filter(ended_at__isnull=True)
                    .order_by("-started_at")
                    .first()
                )
                if attendance_break is None:
                    raise ValidationError({"break": "There is no active break to end."})
                if now <= attendance_break.started_at:
                    raise ValidationError({"break": "The break must end after it starts."})
                attendance_break.ended_at = now
                attendance_break.save(update_fields=["ended_at", "updated_at"])
                recalculate_attendance(record, now=now, final=False)
                record.save(
                    update_fields=["break_duration_minutes", "net_working_minutes", "updated_at"]
                )
                audit_action = "attendance.break_ended"

        record_audit_event(
            request=request,
            action=audit_action,
            entity_type="attendance_record",
            object_id=record.pk,
            metadata={"attendance_date": attendance_date.isoformat()},
        )
        record = AttendanceRecord.objects.select_related(
            "employee",
            "employee__department",
            "employee__branch",
            "employee__work_location_record",
            "shift",
        ).prefetch_related("breaks").get(pk=record.pk)
        return Response(
            AttendanceRecordSerializer(record, context={"request": request}).data,
            status=status.HTTP_201_CREATED if self.action_name == "clock_in" else status.HTTP_200_OK,
        )


class ClockInView(ClockActionView):
    action_name = "clock_in"


class ClockOutView(ClockActionView):
    action_name = "clock_out"


class BreakStartView(ClockActionView):
    action_name = "break_start"


class BreakEndView(ClockActionView):
    action_name = "break_end"


class AttendanceTodayView(APIView):
    permission_classes = [IsAuthenticated, IsOrganizationMember, AttendanceTodayPermission]

    def get(self, request):
        employee = get_self_employee(request)
        today = organization_today(request.organization)
        record = (
            AttendanceRecord.objects.filter(
                organization_id=request.organization.pk,
                employee=employee,
                clock_in_at__isnull=False,
                clock_out_at__isnull=True,
            )
            .select_related("employee", "employee__department", "employee__branch", "employee__work_location_record", "shift")
            .prefetch_related("breaks")
            .order_by("-clock_in_at")
            .first()
        )
        if record is None:
            record = (
                AttendanceRecord.objects.filter(
                    organization_id=request.organization.pk,
                    employee=employee,
                    attendance_date=today,
                )
                .select_related(
                    "employee",
                    "employee__department",
                    "employee__branch",
                    "employee__work_location_record",
                    "shift",
                )
                .prefetch_related("breaks")
                .first()
            )
        if record:
            return Response(AttendanceRecordSerializer(record, context={"request": request}).data)
        derived_status = derived_nonattendance_status(employee, today)
        return Response(
            {
                "id": None,
                "employee": str(employee.pk),
                "employee_name": f"{employee.first_name} {employee.last_name}".strip(),
                "attendance_date": today.isoformat(),
                "clock_in_at": None,
                "clock_out_at": None,
                "break_duration_minutes": 0,
                "net_working_minutes": 0,
                "late_minutes": 0,
                "early_departure_minutes": 0,
                "overtime_minutes": 0,
                "status": derived_status or "not_started",
                "is_derived": True,
            }
        )


class AttendanceDashboardView(APIView):
    permission_classes = [IsAuthenticated, IsOrganizationMember, AttendanceDashboardPermission]

    def get(self, request):
        period = request.query_params.get("period", "week")
        period_days = {"week": 7, "month": 30, "quarter": 90}
        if period not in period_days:
            raise ValidationError({"period": "Choose week, month, or quarter."})
        now = timezone.now()
        local_now = local_datetime(request.organization, now)
        today = local_now.date()
        days = period_days[period]
        start_date = today - timedelta(days=days - 1)
        employees = employee_scope(request).filter(
            status__in=[Employee.Status.ACTIVE, Employee.Status.ON_LEAVE]
        ).select_related("department", "branch", "work_location_record")
        employee_list = list(employees)
        employee_ids = [employee.pk for employee in employee_list]
        policy = get_attendance_policy(request.organization)
        assignments = (
            EmployeeShiftAssignment.objects.filter(
                organization_id=request.organization.pk,
                employee_id__in=employee_ids,
                effective_from__lte=today,
            )
            .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=today))
            .select_related("shift")
            .order_by("employee_id", "-effective_from")
        )
        assigned_shifts = {}
        for assignment in assignments:
            assigned_shifts.setdefault(assignment.employee_id, assignment.shift)

        today_records = list(
            AttendanceRecord.objects.filter(
                organization_id=request.organization.pk,
                employee_id__in=employee_ids,
                attendance_date=today,
            )
            .select_related("employee", "employee__department", "employee__branch", "employee__work_location_record")
            .order_by("clock_in_at")
        )
        from apps.leaves.services import approved_leave_for_day

        today_by_employee = {record.employee_id: record for record in today_records}
        active_employees = [item for item in employee_list if item.status == Employee.Status.ACTIVE]
        on_leave_employee_ids = {
            item.pk for item in employee_list
            if item.status == Employee.Status.ON_LEAVE or approved_leave_for_day(item, today)
        }
        on_leave = len(on_leave_employee_ids)
        holidays = list(
            Holiday.objects.filter(organization_id=request.organization.pk)
            .filter(
                Q(date=today)
                | Q(recurs_annually=True, date__month=today.month, date__day=today.day)
            )
            .prefetch_related("branches")
        )

        expected = 0
        absent = 0
        present_expected = 0
        for employee in active_employees:
            if employee.pk in on_leave_employee_ids:
                continue
            shift = assigned_shifts.get(employee.pk) or (policy.default_shift if policy else None)
            schedule = schedule_for_employee(
                employee,
                today,
                policy=policy,
                shift=shift,
                resolve_assignment=False,
            )
            if today.weekday() not in schedule["working_days"] or applicable_holiday(employee, today, holidays):
                continue
            expected += 1
            record = today_by_employee.get(employee.pk)
            if record and record.clock_in_at:
                present_expected += 1
                continue
            if local_now >= schedule["start"] + timedelta(minutes=schedule["grace_minutes"]):
                absent += 1

        present_records = [item for item in today_records if item.clock_in_at is not None]
        late_count = sum(item.late_minutes > 0 for item in present_records)
        completed = [item for item in present_records if item.clock_out_at is not None]
        average_minutes = (
            round(sum(item.net_working_minutes for item in completed) / len(completed))
            if completed
            else 0
        )
        overtime_minutes = sum(item.overtime_minutes for item in present_records)
        remote_count = sum(
            item.status == AttendanceRecord.Status.REMOTE_WORK or is_remote_employee(item.employee)
            for item in present_records
        )

        daily = {
            item["attendance_date"].isoformat(): item["clocked_in"]
            for item in AttendanceRecord.objects.filter(
                organization_id=request.organization.pk,
                employee_id__in=employee_ids,
                attendance_date__gte=start_date,
                attendance_date__lte=today,
            )
            .values("attendance_date")
            .annotate(clocked_in=Count("pk", filter=Q(clock_in_at__isnull=False)))
        }
        trend = [
            {
                "date": (start_date + timedelta(days=index)).isoformat(),
                "clocked_in": daily.get((start_date + timedelta(days=index)).isoformat(), 0),
            }
            for index in range(days)
        ]

        department_counts = {}
        branch_counts = {}
        for employee in active_employees:
            department_key = str(employee.department_id) if employee.department_id else None
            department_label = employee.department.name if employee.department_id else "Unassigned"
            department_row = department_counts.setdefault(
                department_key,
                {"department_id": department_key, "name": department_label, "employees": 0, "present": 0},
            )
            department_row["employees"] += 1
            branch_key = str(employee.branch_id) if employee.branch_id else None
            branch_label = employee.branch.name if employee.branch_id else "Unassigned"
            branch_row = branch_counts.setdefault(
                branch_key,
                {"branch_id": branch_key, "name": branch_label, "employees": 0, "present": 0},
            )
            branch_row["employees"] += 1
            record = today_by_employee.get(employee.pk)
            if record and record.clock_in_at:
                department_row["present"] += 1
                branch_row["present"] += 1

        recent = sorted(
            present_records,
            key=lambda item: item.clock_in_at,
            reverse=True,
        )[:10]
        attendance_percent = round(present_expected * 100 / expected, 1) if expected else 0
        timezone_name = (
            OrganizationSettings.objects.filter(organization_id=request.organization.pk)
            .values_list("timezone", flat=True)
            .first()
            or "UTC"
        )
        return Response(
            {
                "as_of": now,
                "timezone": timezone_name,
                "metrics": {
                    "total_employees": len(active_employees),
                    "present_today": len(present_records),
                    "absent_today": absent,
                    "late_arrivals": late_count,
                    "employees_on_leave": on_leave,
                    "working_remotely": remote_count,
                    "average_working_minutes": average_minutes,
                    "overtime_minutes": overtime_minutes,
                    "attendance_percentage": attendance_percent,
                    "expected_today": expected,
                },
                "trend": trend,
                "department_breakdown": list(department_counts.values()),
                "branch_breakdown": list(branch_counts.values()),
                "recent_clock_ins": [
                    {
                        "id": str(item.pk),
                        "employee_id": str(item.employee_id),
                        "employee_name": f"{item.employee.first_name} {item.employee.last_name}".strip(),
                        "employee_number": item.employee.employee_number,
                        "department": item.employee.department.name if item.employee.department_id else None,
                        "branch": item.employee.branch.name if item.employee.branch_id else None,
                        "clock_in_at": item.clock_in_at,
                        "late_minutes": item.late_minutes,
                        "status": item.status,
                    }
                    for item in recent
                ],
            }
        )


class AttendanceDailyStatusView(APIView):
    permission_classes = [IsAuthenticated, IsOrganizationMember, AttendanceReadPermission]

    def get(self, request):
        target_date = parse_date_parameter(request, "date") or organization_today(request.organization)
        employees = employee_scope(request).filter(
            status__in=[Employee.Status.ACTIVE, Employee.Status.ON_LEAVE]
        ).select_related("department", "branch", "work_location_record")
        employee_id = validate_uuid_parameter(request, "employee")
        department_id = validate_uuid_parameter(request, "department")
        branch_id = validate_uuid_parameter(request, "branch")
        if employee_id:
            employees = employees.filter(pk=employee_id)
        if department_id:
            employees = employees.filter(department_id=department_id)
        if branch_id:
            employees = employees.filter(branch_id=branch_id)
        paginator = AttendancePagination()
        page = paginator.paginate_queryset(employees.order_by("last_name", "first_name"), request, view=self)
        page_ids = [employee.pk for employee in page]
        records = {
            item.employee_id: item
            for item in AttendanceRecord.objects.filter(
                organization_id=request.organization.pk,
                attendance_date=target_date,
                employee_id__in=page_ids,
            ).select_related("shift").prefetch_related("breaks")
        }
        rows = []
        for employee in page:
            record = records.get(employee.pk)
            if record:
                row = AttendanceRecordSerializer(record, context={"request": request}).data
                row["is_derived"] = False
                rows.append(row)
                continue
            derived_status = derived_nonattendance_status(employee, target_date)
            rows.append(
                {
                    "id": None,
                    "employee": str(employee.pk),
                    "employee_name": f"{employee.first_name} {employee.last_name}".strip(),
                    "employee_number": employee.employee_number,
                    "department": employee.department.name if employee.department_id else None,
                    "branch": employee.branch.name if employee.branch_id else None,
                    "attendance_date": target_date.isoformat(),
                    "clock_in_at": None,
                    "clock_out_at": None,
                    "break_duration_minutes": 0,
                    "net_working_minutes": 0,
                    "late_minutes": 0,
                    "early_departure_minutes": 0,
                    "overtime_minutes": 0,
                    "status": derived_status or "not_started",
                    "is_derived": True,
                }
            )
        return paginator.get_paginated_response(rows)


class AttendanceCorrectionViewSet(ModelViewSet):
    serializer_class = AttendanceCorrectionRequestSerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember, AttendanceCorrectionsPermission]
    pagination_class = AttendancePagination
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        return AttendanceCorrectionRequest.objects.filter(
            organization_id=self.request.organization.pk,
            employee__in=employee_scope(self.request),
        ).select_related("employee", "attendance", "reviewed_by")

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        employee = get_self_employee(request)
        now = timezone.now()
        input_serializer = AttendanceCorrectionCreateSerializer(
            data=request.data,
            context={"request": request, "now": now},
        )
        input_serializer.is_valid(raise_exception=True)
        values = input_serializer.validated_data
        attendance_date = values["attendance_date"]
        record = AttendanceRecord.objects.filter(
            organization_id=request.organization.pk,
            employee=employee,
            attendance_date=attendance_date,
        ).first()
        requested_in = values.get("requested_clock_in_at")
        requested_out = values.get("requested_clock_out_at")
        current_in = record.clock_in_at if record else None
        current_out = record.clock_out_at if record else None
        candidate_in = requested_in if "requested_clock_in_at" in values else current_in
        candidate_out = requested_out if "requested_clock_out_at" in values else current_out
        if candidate_in is None:
            raise ValidationError({"requested_clock_in_at": "A clock-in time is required for a new attendance record."})
        if candidate_out and candidate_out <= candidate_in:
            raise ValidationError({"requested_clock_out_at": "Clock-out must occur after clock-in."})
        if local_datetime(request.organization, candidate_in).date() != attendance_date:
            raise ValidationError({"requested_clock_in_at": "Clock-in must fall on the requested attendance date in the organization time zone."})
        if candidate_out and local_datetime(request.organization, candidate_out).date() not in {
            attendance_date,
            attendance_date + timedelta(days=1),
        }:
            raise ValidationError({"requested_clock_out_at": "Clock-out must be on the attendance date or the following day."})
        try:
            with transaction.atomic():
                correction = AttendanceCorrectionRequest.objects.create(
                    organization=request.organization,
                    employee=employee,
                    attendance=record,
                    attendance_date=attendance_date,
                    requested_clock_in_at=requested_in,
                    requested_clock_out_at=requested_out,
                    reason=values["reason"],
                )
        except IntegrityError as exc:
            raise ValidationError({"attendance_date": "A pending correction already exists for this attendance date."}) from exc
        record_audit_event(
            request=request,
            action="attendance.correction_submitted",
            entity_type="attendance_correction",
            object_id=correction.pk,
            metadata={"attendance_date": attendance_date.isoformat()},
        )
        return Response(
            AttendanceCorrectionRequestSerializer(correction, context=self.get_serializer_context()).data,
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def approve(self, request, pk=None):
        require_permission(request, "attendance.correction.approve")
        correction = self.get_object_for_review(pk)
        if correction.status != AttendanceCorrectionRequest.Status.PENDING:
            raise ValidationError({"status": "Only pending correction requests can be reviewed."})
        review_reason = self._review_reason(request)
        now = timezone.now()
        record = (
            AttendanceRecord.objects.select_for_update()
            .filter(
                organization_id=request.organization.pk,
                employee=correction.employee,
                attendance_date=correction.attendance_date,
            )
            .first()
        )
        existing_in = record.clock_in_at if record else None
        existing_out = record.clock_out_at if record else None
        new_in = correction.requested_clock_in_at or existing_in
        new_out = correction.requested_clock_out_at or existing_out
        if new_in is None:
            raise ValidationError({"requested_clock_in_at": "An approved record must include a clock-in time."})
        if new_in > now or (new_out and new_out > now):
            raise ValidationError("Attendance corrections cannot use future timestamps.")
        if new_out and new_out <= new_in:
            raise ValidationError({"requested_clock_out_at": "Clock-out must occur after clock-in."})
        if record and record.breaks.filter(ended_at__isnull=True).exists():
            raise ValidationError({"attendance": "End the active break before applying an attendance correction."})
        if record is None:
            policy = get_or_create_attendance_policy(request.organization)
            shift = shift_for_employee(correction.employee, correction.attendance_date, policy)
            record = AttendanceRecord.objects.create(
                organization=request.organization,
                employee=correction.employee,
                shift=shift,
                attendance_date=correction.attendance_date,
                status=AttendanceRecord.Status.INCOMPLETE,
            )
        previous_in = record.clock_in_at
        previous_out = record.clock_out_at
        previous_status = record.status
        record.clock_in_at = new_in
        record.clock_out_at = new_out
        recalculate_attendance(record, now=now, final=bool(new_out))
        record.save()
        correction.attendance = record
        correction.status = AttendanceCorrectionRequest.Status.APPROVED
        correction.reviewed_by = request.user
        correction.review_reason = review_reason
        correction.reviewed_at = now
        correction.save(
            update_fields=[
                "attendance", "status", "reviewed_by", "review_reason", "reviewed_at", "updated_at",
            ]
        )
        AttendanceRevision.objects.create(
            organization=request.organization,
            attendance=record,
            correction_request=correction,
            previous_clock_in_at=previous_in,
            previous_clock_out_at=previous_out,
            previous_status=previous_status,
            new_clock_in_at=record.clock_in_at,
            new_clock_out_at=record.clock_out_at,
            new_status=record.status,
            actor=request.user,
            reason=review_reason,
        )
        record_audit_event(
            request=request,
            action="attendance.correction_approved",
            entity_type="attendance_correction",
            object_id=correction.pk,
            metadata={"attendance_id": str(record.pk), "attendance_date": correction.attendance_date.isoformat()},
        )
        return Response(AttendanceCorrectionRequestSerializer(correction).data)

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def reject(self, request, pk=None):
        require_permission(request, "attendance.correction.approve")
        correction = self.get_object_for_review(pk)
        if correction.status != AttendanceCorrectionRequest.Status.PENDING:
            raise ValidationError({"status": "Only pending correction requests can be reviewed."})
        review_reason = self._review_reason(request)
        correction.status = AttendanceCorrectionRequest.Status.REJECTED
        correction.reviewed_by = request.user
        correction.review_reason = review_reason
        correction.reviewed_at = timezone.now()
        correction.save(update_fields=["status", "reviewed_by", "review_reason", "reviewed_at", "updated_at"])
        record_audit_event(
            request=request,
            action="attendance.correction_rejected",
            entity_type="attendance_correction",
            object_id=correction.pk,
            metadata={"attendance_date": correction.attendance_date.isoformat()},
        )
        return Response(AttendanceCorrectionRequestSerializer(correction).data)

    def get_object_for_review(self, pk):
        correction = self.get_queryset().filter(pk=pk).first()
        if correction is None:
            raise NotFound("Attendance correction request was not found.")
        return correction

    @staticmethod
    def _review_reason(request):
        serializer = AttendanceCorrectionReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return serializer.validated_data["review_reason"]


class AttendanceRevisionViewSet(ReadOnlyModelViewSet):
    permission_classes = [IsAuthenticated, IsOrganizationMember, AttendanceReadPermission]
    pagination_class = AttendancePagination

    def get_queryset(self):
        return AttendanceRevision.objects.filter(
            organization_id=self.request.organization.pk,
            attendance__employee__in=employee_scope(self.request),
        ).select_related("attendance", "correction_request", "actor")

    def list(self, request, *args, **kwargs):
        page = self.paginate_queryset(self.get_queryset())
        rows = [
            {
                "id": str(item.pk),
                "attendance_id": str(item.attendance_id),
                "employee_id": str(item.attendance.employee_id),
                "correction_request_id": str(item.correction_request_id),
                "previous_clock_in_at": item.previous_clock_in_at,
                "previous_clock_out_at": item.previous_clock_out_at,
                "previous_status": item.previous_status,
                "new_clock_in_at": item.new_clock_in_at,
                "new_clock_out_at": item.new_clock_out_at,
                "new_status": item.new_status,
                "actor": item.actor.get_full_name() or item.actor.email,
                "reason": item.reason,
                "created_at": item.created_at,
            }
            for item in page
        ]
        return self.get_paginated_response(rows)

