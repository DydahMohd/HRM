from datetime import date, time

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.organizations.models import TenantBoundModel


def default_work_days():
    return [0, 1, 2, 3, 4]


class Shift(TenantBoundModel):
    class Kind(models.TextChoices):
        DAY = "day", "Day"
        NIGHT = "night", "Night"
        ROTATING = "rotating", "Rotating"
        FLEXIBLE = "flexible", "Flexible"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"

    name = models.CharField(max_length=120)
    code = models.SlugField(max_length=40)
    kind = models.CharField(max_length=16, choices=Kind.choices, default=Kind.DAY)
    start_time = models.TimeField()
    end_time = models.TimeField()
    break_duration_minutes = models.PositiveSmallIntegerField(default=60)
    grace_period_minutes = models.PositiveSmallIntegerField(default=5)
    working_days = models.JSONField(default=default_work_days)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "code"], name="unique_shift_code_per_org"),
        ]
        indexes = [
            models.Index(fields=["organization", "status"], name="shift_org_status_idx"),
        ]

    def clean(self):
        super().clean()
        if self.start_time == self.end_time:
            raise ValidationError({"end_time": "Shift start and end times must be different."})
        if not isinstance(self.working_days, list) or any(
            not isinstance(day, int) or day < 0 or day > 6 for day in self.working_days
        ):
            raise ValidationError({"working_days": "Working days must contain weekday numbers from 0 to 6."})
        if len(set(self.working_days)) != len(self.working_days):
            raise ValidationError({"working_days": "Working days cannot contain duplicates."})

    def __str__(self):
        return f"{self.name} ({self.code})"


class AttendancePolicy(TenantBoundModel):
    official_start_time = models.TimeField(default=time(9, 0))
    official_end_time = models.TimeField(default=time(17, 0))
    working_days = models.JSONField(default=default_work_days)
    grace_period_minutes = models.PositiveSmallIntegerField(default=5)
    minimum_working_minutes = models.PositiveSmallIntegerField(default=240)
    overtime_threshold_minutes = models.PositiveSmallIntegerField(default=480)
    default_shift = models.ForeignKey(
        Shift,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="default_for_policies",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization"], name="one_attendance_policy_per_org"),
        ]

    def clean(self):
        super().clean()
        if self.official_start_time == self.official_end_time:
            raise ValidationError({"official_end_time": "Official start and end times must be different."})
        if not isinstance(self.working_days, list) or any(
            not isinstance(day, int) or day < 0 or day > 6 for day in self.working_days
        ):
            raise ValidationError({"working_days": "Working days must contain weekday numbers from 0 to 6."})


class EmployeeShiftAssignment(TenantBoundModel):
    employee = models.ForeignKey(
        "employees.Employee",
        on_delete=models.CASCADE,
        related_name="shift_assignments",
    )
    shift = models.ForeignKey(Shift, on_delete=models.PROTECT, related_name="employee_assignments")
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="attendance_shift_assignments",
    )

    class Meta:
        ordering = ["-effective_from", "-created_at"]
        indexes = [
            models.Index(fields=["organization", "employee", "effective_from"], name="shift_assign_org_emp_date_idx"),
        ]

    def clean(self):
        super().clean()
        if self.effective_to and self.effective_to < self.effective_from:
            raise ValidationError({"effective_to": "The end date must be on or after the start date."})
        overlaps = EmployeeShiftAssignment.objects.filter(
            organization_id=self.organization_id,
            employee_id=self.employee_id,
            effective_from__lte=self.effective_to or date.max,
        ).filter(Q(effective_to__isnull=True) | Q(effective_to__gte=self.effective_from))
        if self.pk:
            overlaps = overlaps.exclude(pk=self.pk)
        if overlaps.exists():
            raise ValidationError({"effective_from": "This employee already has a shift assignment for that period."})

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class Holiday(TenantBoundModel):
    name = models.CharField(max_length=160)
    date = models.DateField()
    description = models.TextField(blank=True)
    recurs_annually = models.BooleanField(default=False)
    branches = models.ManyToManyField(
        "departments.Branch",
        related_name="attendance_holidays",
        blank=True,
    )

    class Meta:
        ordering = ["date", "name"]
        indexes = [
            models.Index(fields=["organization", "date"], name="holiday_org_date_idx"),
        ]

    def __str__(self):
        return f"{self.name} ({self.date})"


class AttendanceRecord(TenantBoundModel):
    class Status(models.TextChoices):
        PRESENT = "present", "Present"
        ABSENT = "absent", "Absent"
        LATE = "late", "Late"
        HALF_DAY = "half_day", "Half day"
        ON_LEAVE = "on_leave", "On leave"
        HOLIDAY = "holiday", "Holiday"
        WEEKEND = "weekend", "Weekend"
        REMOTE_WORK = "remote_work", "Remote work"
        INCOMPLETE = "incomplete", "Incomplete attendance"

    employee = models.ForeignKey(
        "employees.Employee",
        on_delete=models.PROTECT,
        related_name="attendance_records",
    )
    shift = models.ForeignKey(
        Shift,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="attendance_records",
    )
    attendance_date = models.DateField()
    clock_in_at = models.DateTimeField(null=True, blank=True)
    clock_out_at = models.DateTimeField(null=True, blank=True)
    break_duration_minutes = models.PositiveIntegerField(default=0)
    net_working_minutes = models.PositiveIntegerField(default=0)
    late_minutes = models.PositiveIntegerField(default=0)
    early_departure_minutes = models.PositiveIntegerField(default=0)
    overtime_minutes = models.PositiveIntegerField(default=0)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.INCOMPLETE,
    )

    class Meta:
        ordering = ["-attendance_date", "-clock_in_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "employee", "attendance_date"],
                name="unique_employee_attendance_date",
            ),
            models.CheckConstraint(
                condition=Q(clock_out_at__isnull=True)
                | Q(clock_in_at__isnull=True)
                | Q(clock_out_at__gte=models.F("clock_in_at")),
                name="attendance_clock_out_after_in",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "attendance_date", "status"], name="attendance_org_date_status_idx"),
            models.Index(fields=["organization", "employee", "attendance_date"], name="attendance_org_emp_date_idx"),
        ]

    def __str__(self):
        return f"{self.employee} · {self.attendance_date}"


class AttendanceBreak(TenantBoundModel):
    attendance = models.ForeignKey(
        AttendanceRecord,
        on_delete=models.CASCADE,
        related_name="breaks",
    )
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["started_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(ended_at__isnull=True) | Q(ended_at__gte=models.F("started_at")),
                name="attendance_break_end_after_start",
            ),
        ]


class AttendanceCorrectionRequest(TenantBoundModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    employee = models.ForeignKey(
        "employees.Employee",
        on_delete=models.PROTECT,
        related_name="attendance_correction_requests",
    )
    attendance = models.ForeignKey(
        AttendanceRecord,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="correction_requests",
    )
    attendance_date = models.DateField()
    requested_clock_in_at = models.DateTimeField(null=True, blank=True)
    requested_clock_out_at = models.DateTimeField(null=True, blank=True)
    reason = models.CharField(max_length=500)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reviewed_attendance_corrections",
    )
    review_reason = models.CharField(max_length=500, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "employee", "attendance_date"],
                condition=Q(status="pending"),
                name="one_pending_attendance_correction",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "status", "created_at"], name="correction_org_status_date_idx"),
        ]


class AttendanceRevision(TenantBoundModel):
    attendance = models.ForeignKey(
        AttendanceRecord,
        on_delete=models.PROTECT,
        related_name="revisions",
    )
    correction_request = models.ForeignKey(
        AttendanceCorrectionRequest,
        on_delete=models.PROTECT,
        related_name="revisions",
    )
    previous_clock_in_at = models.DateTimeField(null=True, blank=True)
    previous_clock_out_at = models.DateTimeField(null=True, blank=True)
    previous_status = models.CharField(max_length=20, choices=AttendanceRecord.Status.choices, blank=True)
    new_clock_in_at = models.DateTimeField(null=True, blank=True)
    new_clock_out_at = models.DateTimeField(null=True, blank=True)
    new_status = models.CharField(max_length=20, choices=AttendanceRecord.Status.choices)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="attendance_revisions",
    )
    reason = models.CharField(max_length=500)

    class Meta:
        ordering = ["-created_at"]
