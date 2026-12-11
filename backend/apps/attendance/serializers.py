from datetime import date

from django.db.models import Q
from django.utils.dateparse import parse_datetime
from rest_framework import serializers

from apps.attendance.models import (
    AttendanceCorrectionRequest,
    AttendancePolicy,
    AttendanceRecord,
    EmployeeShiftAssignment,
    Holiday,
    Shift,
)
from apps.departments.models import Branch
from apps.employees.models import Employee
from apps.organizations.models import OrganizationSettings


class StrictAwareDateTimeField(serializers.DateTimeField):
    def to_internal_value(self, value):
        if value is None and self.allow_null:
            return None
        parsed_input = parse_datetime(value) if isinstance(value, str) else value
        if parsed_input is not None and parsed_input.utcoffset() is None:
            raise serializers.ValidationError("Include a timezone offset in the datetime.")
        parsed = super().to_internal_value(value)
        if parsed.utcoffset() is None:
            raise serializers.ValidationError("Include a timezone offset in the datetime.")
        return parsed


class ShiftSerializer(serializers.ModelSerializer):
    working_days = serializers.ListField(
        child=serializers.IntegerField(min_value=0, max_value=6),
        allow_empty=False,
    )

    class Meta:
        model = Shift
        fields = [
            "id", "name", "code", "kind", "start_time", "end_time",
            "break_duration_minutes", "grace_period_minutes", "working_days", "status",
        ]
        read_only_fields = ["id"]

    def validate_working_days(self, value):
        if len(set(value)) != len(value):
            raise serializers.ValidationError("Working days cannot contain duplicates.")
        return value

    def validate(self, attrs):
        start = attrs.get("start_time", getattr(self.instance, "start_time", None))
        end = attrs.get("end_time", getattr(self.instance, "end_time", None))
        if start is not None and end is not None and start == end:
            raise serializers.ValidationError({"end_time": "Shift start and end times must be different."})
        return attrs


class AttendancePolicySerializer(serializers.ModelSerializer):
    default_shift = serializers.PrimaryKeyRelatedField(
        queryset=Shift.objects.all(),
        required=False,
        allow_null=True,
    )
    working_days = serializers.ListField(
        child=serializers.IntegerField(min_value=0, max_value=6),
        allow_empty=False,
    )
    timezone = serializers.SerializerMethodField()

    class Meta:
        model = AttendancePolicy
        fields = [
            "id", "official_start_time", "official_end_time", "working_days",
            "grace_period_minutes", "minimum_working_minutes",
            "overtime_threshold_minutes", "default_shift", "timezone",
        ]
        read_only_fields = ["id", "timezone"]

    def validate_working_days(self, value):
        if len(set(value)) != len(value):
            raise serializers.ValidationError("Working days cannot contain duplicates.")
        return value

    def get_timezone(self, obj):
        return (
            OrganizationSettings.objects.filter(organization_id=obj.organization_id)
            .values_list("timezone", flat=True)
            .first()
            or "UTC"
        )

    def validate(self, attrs):
        shift = attrs.get("default_shift")
        request = self.context.get("request")
        if shift and request and shift.organization_id != request.organization.pk:
            raise serializers.ValidationError({"default_shift": "The selected shift belongs to another organization."})
        start = attrs.get("official_start_time", getattr(self.instance, "official_start_time", None))
        end = attrs.get("official_end_time", getattr(self.instance, "official_end_time", None))
        if start is not None and end is not None and start == end:
            raise serializers.ValidationError({"official_end_time": "Official start and end times must be different."})
        return attrs


class EmployeeShiftAssignmentSerializer(serializers.ModelSerializer):
    employee_name = serializers.SerializerMethodField()
    shift_name = serializers.CharField(source="shift.name", read_only=True)
    employee = serializers.PrimaryKeyRelatedField(queryset=Employee.objects.all())
    shift = serializers.PrimaryKeyRelatedField(queryset=Shift.objects.all())
    assigned_by = serializers.UUIDField(read_only=True)

    class Meta:
        model = EmployeeShiftAssignment
        fields = [
            "id", "employee", "employee_name", "shift", "shift_name",
            "effective_from", "effective_to", "assigned_by", "created_at",
        ]
        read_only_fields = ["id", "employee_name", "shift_name", "assigned_by", "created_at"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance is not None:
            for field_name in ("employee", "shift", "effective_from"):
                self.fields[field_name].read_only = True

    def get_employee_name(self, obj):
        return " ".join(part for part in (obj.employee.first_name, obj.employee.last_name) if part)

    def validate(self, attrs):
        request = self.context["request"]
        employee = attrs.get("employee", getattr(self.instance, "employee", None))
        shift = attrs.get("shift", getattr(self.instance, "shift", None))
        effective_from = attrs.get("effective_from", getattr(self.instance, "effective_from", None))
        effective_to = attrs.get("effective_to", getattr(self.instance, "effective_to", None))
        if employee and employee.organization_id != request.organization.pk:
            raise serializers.ValidationError({"employee": "The employee belongs to another organization."})
        if shift and shift.organization_id != request.organization.pk:
            raise serializers.ValidationError({"shift": "The shift belongs to another organization."})
        if effective_from and effective_to and effective_to < effective_from:
            raise serializers.ValidationError({"effective_to": "The end date must be on or after the start date."})
        if employee and effective_from:
            overlap = EmployeeShiftAssignment.objects.filter(
                organization_id=request.organization.pk,
                employee=employee,
                effective_from__lte=effective_to or date.max,
            ).filter(Q(effective_to__isnull=True) | Q(effective_to__gte=effective_from))
            if self.instance:
                overlap = overlap.exclude(pk=self.instance.pk)
            if overlap.exists():
                raise serializers.ValidationError(
                    {"effective_from": "This employee already has a shift assignment for that period."}
                )
        return attrs


class HolidaySerializer(serializers.ModelSerializer):
    branches = serializers.PrimaryKeyRelatedField(
        queryset=Branch.objects.all(),
        many=True,
        required=False,
    )
    branch_names = serializers.SerializerMethodField()

    class Meta:
        model = Holiday
        fields = ["id", "name", "date", "description", "recurs_annually", "branches", "branch_names"]
        read_only_fields = ["id", "branch_names"]

    def get_branch_names(self, obj):
        return list(obj.branches.order_by("name").values_list("name", flat=True))

    def validate_branches(self, branches):
        organization_id = self.context["request"].organization.pk
        if any(branch.organization_id != organization_id for branch in branches):
            raise serializers.ValidationError("Every applicable branch must belong to this organization.")
        return branches


class AttendanceRecordSerializer(serializers.ModelSerializer):
    employee_name = serializers.SerializerMethodField()
    employee_number = serializers.CharField(source="employee.employee_number", read_only=True)
    department = serializers.CharField(source="employee.department.name", read_only=True, allow_null=True)
    branch = serializers.CharField(source="employee.branch.name", read_only=True, allow_null=True)
    shift_name = serializers.CharField(source="shift.name", read_only=True, allow_null=True)
    breaks = serializers.SerializerMethodField()

    class Meta:
        model = AttendanceRecord
        fields = [
            "id", "employee", "employee_name", "employee_number", "department", "branch",
            "shift", "shift_name", "attendance_date", "clock_in_at", "clock_out_at",
            "break_duration_minutes", "net_working_minutes", "late_minutes",
            "early_departure_minutes", "overtime_minutes", "status", "breaks",
        ]
        read_only_fields = fields

    def get_employee_name(self, obj):
        return " ".join(part for part in (obj.employee.first_name, obj.employee.last_name) if part)

    def get_breaks(self, obj):
        return [
            {
                "started_at": item.started_at,
                "ended_at": item.ended_at,
                "duration_minutes": (
                    max(0, int((item.ended_at - item.started_at).total_seconds() // 60))
                    if item.ended_at
                    else None
                ),
            }
            for item in obj.breaks.all()
        ]


class AttendanceCorrectionCreateSerializer(serializers.Serializer):
    attendance_date = serializers.DateField()
    requested_clock_in_at = StrictAwareDateTimeField(required=False)
    requested_clock_out_at = StrictAwareDateTimeField(required=False)
    reason = serializers.CharField(max_length=500, allow_blank=False)

    def validate(self, attrs):
        clock_in = attrs.get("requested_clock_in_at")
        clock_out = attrs.get("requested_clock_out_at")
        if clock_in is None and clock_out is None:
            raise serializers.ValidationError("Provide at least one corrected clock-in or clock-out timestamp.")
        if clock_in and clock_out and clock_out <= clock_in:
            raise serializers.ValidationError({"requested_clock_out_at": "Clock-out must occur after clock-in."})
        if (clock_in and clock_in > self.context["now"]) or (clock_out and clock_out > self.context["now"]):
            raise serializers.ValidationError("Correction timestamps cannot be in the future.")
        return attrs


class AttendanceCorrectionReviewSerializer(serializers.Serializer):
    review_reason = serializers.CharField(max_length=500, allow_blank=False)


class AttendanceCorrectionRequestSerializer(serializers.ModelSerializer):
    employee_name = serializers.SerializerMethodField()
    employee_number = serializers.CharField(source="employee.employee_number", read_only=True)

    class Meta:
        model = AttendanceCorrectionRequest
        fields = [
            "id", "employee", "employee_name", "employee_number", "attendance",
            "attendance_date", "requested_clock_in_at", "requested_clock_out_at",
            "reason", "status", "reviewed_by", "review_reason", "reviewed_at", "created_at",
        ]
        read_only_fields = fields

    def get_employee_name(self, obj):
        return " ".join(part for part in (obj.employee.first_name, obj.employee.last_name) if part)
