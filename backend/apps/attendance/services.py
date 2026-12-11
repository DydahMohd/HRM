import math
from datetime import datetime, time, timedelta, timezone as datetime_timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.attendance.models import (
    AttendancePolicy,
    AttendanceRecord,
    EmployeeShiftAssignment,
    Holiday,
)
from apps.employees.models import Employee
from apps.organizations.models import OrganizationSettings


def organization_timezone(organization):
    settings = OrganizationSettings.objects.filter(organization_id=organization.pk).first()
    zone_name = settings.timezone if settings else "UTC"
    try:
        return ZoneInfo(zone_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValidationError(
            {"timezone": "The organization time zone is invalid. Update organization settings before using attendance."}
        ) from exc


def local_datetime(organization, instant=None):
    instant = instant or timezone.now()
    if timezone.is_naive(instant):
        instant = timezone.make_aware(instant, datetime_timezone.utc)
    return instant.astimezone(organization_timezone(organization))


def organization_today(organization, instant=None):
    return local_datetime(organization, instant).date()


def get_attendance_policy(organization):
    return AttendancePolicy.objects.filter(organization_id=organization.pk).select_related("default_shift").first()


def get_or_create_attendance_policy(organization):
    policy, _created = AttendancePolicy.objects.get_or_create(organization=organization)
    return policy


def shift_for_employee(employee, attendance_date, policy=None):
    assignment = (
        EmployeeShiftAssignment.objects.filter(
            organization_id=employee.organization_id,
            employee_id=employee.pk,
            effective_from__lte=attendance_date,
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=attendance_date))
        .select_related("shift")
        .order_by("-effective_from")
        .first()
    )
    if assignment:
        return assignment.shift
    policy = policy or get_attendance_policy(employee.organization)
    return policy.default_shift if policy else None


def schedule_for_employee(employee, attendance_date, policy=None, shift=None, *, resolve_assignment=True):
    policy = policy or get_attendance_policy(employee.organization)
    if shift is None:
        shift = (
            shift_for_employee(employee, attendance_date, policy)
            if resolve_assignment
            else (policy.default_shift if policy else None)
        )
    if shift:
        start_time = shift.start_time
        end_time = shift.end_time
        grace = shift.grace_period_minutes
        break_minutes = shift.break_duration_minutes
        work_days = shift.working_days
    else:
        start_time = policy.official_start_time if policy else time(9, 0)
        end_time = policy.official_end_time if policy else time(17, 0)
        grace = policy.grace_period_minutes if policy else 5
        break_minutes = 0
        work_days = policy.working_days if policy else [0, 1, 2, 3, 4]
    zone = organization_timezone(employee.organization)
    start = datetime.combine(attendance_date, start_time, tzinfo=zone)
    end_date = attendance_date + timedelta(days=1) if end_time <= start_time else attendance_date
    end = datetime.combine(end_date, end_time, tzinfo=zone)
    return {
        "shift": shift,
        "start": start,
        "end": end,
        "grace_minutes": grace,
        "break_minutes": break_minutes,
        "working_days": work_days,
        "policy": policy,
    }


def applicable_holiday(employee, target_date, holidays=None):
    if holidays is None:
        holidays = Holiday.objects.filter(organization_id=employee.organization_id).prefetch_related("branches")
    for holiday in holidays:
        matches_date = holiday.date == target_date or (
            holiday.recurs_annually
            and holiday.date.month == target_date.month
            and holiday.date.day == target_date.day
        )
        if not matches_date:
            continue
        branch_ids = {branch.pk for branch in holiday.branches.all()}
        if not branch_ids or employee.branch_id in branch_ids:
            return holiday
    return None


def derived_nonattendance_status(employee, target_date, now=None):
    from apps.leaves.services import approved_leave_for_day

    if employee.status == Employee.Status.ON_LEAVE:
        return AttendanceRecord.Status.ON_LEAVE
    if approved_leave_for_day(employee, target_date):
        return AttendanceRecord.Status.ON_LEAVE
    if applicable_holiday(employee, target_date):
        return AttendanceRecord.Status.HOLIDAY
    schedule = schedule_for_employee(employee, target_date)
    if target_date.weekday() not in schedule["working_days"]:
        return AttendanceRecord.Status.WEEKEND
    current = local_datetime(employee.organization, now)
    if current >= schedule["start"] + timedelta(minutes=schedule["grace_minutes"]):
        return AttendanceRecord.Status.ABSENT
    return None


def is_remote_employee(employee):
    return bool(
        employee.work_location_record_id
        and employee.work_location_record.kind
        in {"remote", "hybrid"}
    )


def recalculate_attendance(record, *, now=None, final=False):
    if not record.clock_in_at:
        raise ValidationError({"clock_in_at": "A clock-in timestamp is required to calculate attendance."})
    policy = get_attendance_policy(record.organization)
    schedule = schedule_for_employee(
        record.employee,
        record.attendance_date,
        policy=policy,
        shift=record.shift,
    )
    end_at = record.clock_out_at or now or timezone.now()
    elapsed = max(
        0,
        int(
            (
                end_at.astimezone(datetime_timezone.utc)
                - record.clock_in_at.astimezone(datetime_timezone.utc)
            ).total_seconds()
            // 60
        ),
    )
    break_minutes = 0
    for attendance_break in record.breaks.all():
        break_end = attendance_break.ended_at or (end_at if not final else None)
        if break_end:
            break_minutes += max(
                0,
                int(
                    (
                        break_end.astimezone(datetime_timezone.utc)
                        - attendance_break.started_at.astimezone(datetime_timezone.utc)
                    ).total_seconds()
                    // 60
                ),
            )
    net_minutes = max(0, elapsed - break_minutes)
    late_delta = (record.clock_in_at - (schedule["start"] + timedelta(minutes=schedule["grace_minutes"]))).total_seconds()
    late_minutes = math.ceil(late_delta / 60) if late_delta > 0 else 0
    early_delta = (
        (schedule["end"] - record.clock_out_at).total_seconds()
        if record.clock_out_at
        else 0
    )
    early_minutes = math.ceil(early_delta / 60) if early_delta > 0 else 0
    overtime_threshold = policy.overtime_threshold_minutes if policy else 480
    overtime_minutes = max(0, net_minutes - overtime_threshold) if final else 0
    minimum_minutes = policy.minimum_working_minutes if policy else 240

    record.break_duration_minutes = break_minutes
    record.net_working_minutes = net_minutes
    record.late_minutes = late_minutes
    record.early_departure_minutes = early_minutes
    record.overtime_minutes = overtime_minutes
    if not final or not record.clock_out_at:
        record.status = AttendanceRecord.Status.INCOMPLETE
    elif net_minutes < minimum_minutes:
        record.status = AttendanceRecord.Status.HALF_DAY
    elif is_remote_employee(record.employee):
        record.status = AttendanceRecord.Status.REMOTE_WORK
    elif late_minutes:
        record.status = AttendanceRecord.Status.LATE
    else:
        record.status = AttendanceRecord.Status.PRESENT
    return record


def assert_employee_can_clock(employee):
    if employee.status != Employee.Status.ACTIVE:
        raise ValidationError({"employee": "Only active employees may clock in or out."})


