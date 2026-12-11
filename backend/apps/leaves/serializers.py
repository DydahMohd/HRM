from decimal import Decimal

from django.db.models import Q
from rest_framework import serializers

from apps.attendance.services import organization_today
from apps.employees.models import Employee
from apps.leaves.models import (
    LeaveApproval,
    LeaveApprovalDelegation,
    LeaveApprovalEvent,
    LeaveBalanceEntry,
    LeaveNotification,
    LeavePolicy,
    LeaveRequest,
    LeaveType,
    LeaveWorkflowStep,
)
from apps.permissions.models import Role


class LeaveTypeSerializer(serializers.ModelSerializer):
    eligible_employment_types = serializers.ListField(
        child=serializers.ChoiceField(choices=Employee.EmploymentType.choices),
        allow_empty=True,
        required=False,
    )

    class Meta:
        model = LeaveType
        fields = [
            "id", "name", "code", "description", "is_paid", "annual_entitlement",
            "max_consecutive_days", "requires_document", "allow_half_day",
            "accrual_method", "carry_forward_enabled", "carry_forward_limit",
            "eligibility_min_service_days", "eligible_employment_types", "status",
        ]
        read_only_fields = ["id"]

    def validate(self, attrs):
        carry_enabled = attrs.get("carry_forward_enabled", getattr(self.instance, "carry_forward_enabled", False))
        carry_limit = attrs.get("carry_forward_limit", getattr(self.instance, "carry_forward_limit", Decimal("0")))
        if not carry_enabled and carry_limit:
            raise serializers.ValidationError(
                {"carry_forward_limit": "Set a carry-forward limit only when carry-forward is enabled."}
            )
        return attrs


class LeavePolicySerializer(serializers.ModelSerializer):
    class Meta:
        model = LeavePolicy
        fields = [
            "id", "leave_year_start_month", "leave_year_start_day",
            "allow_self_approval", "upcoming_notice_days",
            "low_balance_threshold", "calendar_show_leave_type",
        ]
        read_only_fields = ["id"]


class LeaveWorkflowStepSerializer(serializers.ModelSerializer):
    leave_type_name = serializers.CharField(source="leave_type.name", read_only=True, allow_null=True)
    approver_employee_name = serializers.SerializerMethodField()

    class Meta:
        model = LeaveWorkflowStep
        fields = [
            "id", "leave_type", "leave_type_name", "sequence", "approver_type",
            "approver_role_code", "approver_employee", "approver_employee_name", "is_active",
        ]
        read_only_fields = ["id", "leave_type_name", "approver_employee_name"]

    def get_approver_employee_name(self, obj):
        if not obj.approver_employee_id:
            return None
        return " ".join(
            part for part in (obj.approver_employee.first_name, obj.approver_employee.last_name) if part
        )

    def validate(self, attrs):
        request = self.context["request"]
        leave_type = attrs.get("leave_type", getattr(self.instance, "leave_type", None))
        approver_type = attrs.get("approver_type", getattr(self.instance, "approver_type", None))
        role_code = attrs.get("approver_role_code", getattr(self.instance, "approver_role_code", ""))
        approver_employee = attrs.get("approver_employee", getattr(self.instance, "approver_employee", None))
        if leave_type and leave_type.organization_id != request.organization.pk:
            raise serializers.ValidationError({"leave_type": "The leave type belongs to another organization."})
        if approver_type == LeaveWorkflowStep.ApproverType.ROLE:
            if not role_code:
                raise serializers.ValidationError({"approver_role_code": "Choose a role for this step."})
            role_exists = Role.objects.filter(code=role_code).filter(
                Q(organization__isnull=True) | Q(organization_id=request.organization.pk)
            ).exists()
            if not role_exists:
                raise serializers.ValidationError({"approver_role_code": "Choose a valid role for this organization."})
        elif role_code:
            raise serializers.ValidationError({"approver_role_code": "Only role steps may specify a role code."})
        if approver_type == LeaveWorkflowStep.ApproverType.EMPLOYEE and approver_employee is None:
            raise serializers.ValidationError({"approver_employee": "Choose an employee for this step."})
        if approver_type != LeaveWorkflowStep.ApproverType.EMPLOYEE and approver_employee is not None:
            raise serializers.ValidationError({"approver_employee": "Only named-employee steps may select an employee."})
        if approver_employee and approver_employee.organization_id != request.organization.pk:
            raise serializers.ValidationError({"approver_employee": "The approver belongs to another organization."})
        return attrs


class LeaveRequestCreateSerializer(serializers.Serializer):
    leave_type = serializers.PrimaryKeyRelatedField(queryset=LeaveType.objects.all())
    start_date = serializers.DateField()
    end_date = serializers.DateField()
    reason = serializers.CharField(max_length=2000, allow_blank=False)
    half_day = serializers.BooleanField(required=False, default=False)
    half_day_period = serializers.ChoiceField(
        choices=LeaveRequest.HalfDayPeriod.choices,
        required=False,
        allow_blank=True,
    )
    supporting_document = serializers.FileField(required=False, allow_empty_file=False)

    def validate(self, attrs):
        request = self.context["request"]
        leave_type = attrs["leave_type"]
        if leave_type.organization_id != request.organization.pk:
            raise serializers.ValidationError({"leave_type": "The selected leave type belongs to another organization."})
        if attrs["end_date"] < attrs["start_date"]:
            raise serializers.ValidationError({"end_date": "Leave end date must be on or after the start date."})
        if attrs["half_day"] and not attrs["half_day_period"]:
            raise serializers.ValidationError({"half_day_period": "Choose morning or afternoon for a half-day request."})
        if not attrs["half_day"] and attrs.get("half_day_period"):
            raise serializers.ValidationError({"half_day_period": "A half-day period is only used for half-day requests."})
        if attrs["start_date"] < organization_today(request.organization):
            raise serializers.ValidationError({"start_date": "Leave requests cannot start in the past."})
        if leave_type.requires_document and not attrs.get("supporting_document"):
            raise serializers.ValidationError({"supporting_document": "A supporting document is required for this leave type."})
        return attrs


class LeaveApprovalEventSerializer(serializers.ModelSerializer):
    actor_name = serializers.SerializerMethodField()

    class Meta:
        model = LeaveApprovalEvent
        fields = ["id", "action", "actor_name", "comments", "created_at"]
        read_only_fields = fields

    def get_actor_name(self, obj):
        return f"{obj.actor.first_name} {obj.actor.last_name}".strip() or obj.actor.email


class LeaveApprovalDelegationSerializer(serializers.ModelSerializer):
    delegated_by_name = serializers.SerializerMethodField()
    previous_assignee_name = serializers.SerializerMethodField()
    delegate_to_name = serializers.SerializerMethodField()

    class Meta:
        model = LeaveApprovalDelegation
        fields = [
            "id", "delegated_by_name", "previous_assignee_name",
            "delegate_to_name", "reason", "created_at",
        ]
        read_only_fields = fields

    @staticmethod
    def _user_name(user):
        if not user:
            return None
        return f"{user.first_name} {user.last_name}".strip() or user.email

    def get_delegated_by_name(self, obj):
        return self._user_name(obj.delegated_by)

    def get_previous_assignee_name(self, obj):
        return self._user_name(obj.previous_assignee)

    def get_delegate_to_name(self, obj):
        return self._user_name(obj.delegate_to)


class LeaveApprovalSerializer(serializers.ModelSerializer):
    events = LeaveApprovalEventSerializer(many=True, read_only=True)
    delegations = LeaveApprovalDelegationSerializer(many=True, read_only=True)

    class Meta:
        model = LeaveApproval
        fields = [
            "id", "sequence", "approver_type", "approver_role_code",
            "assigned_to", "status", "events", "delegations",
        ]
        read_only_fields = fields


class LeaveRequestSerializer(serializers.ModelSerializer):
    employee_name = serializers.SerializerMethodField()
    employee_is_self = serializers.SerializerMethodField()
    employee_number = serializers.CharField(source="employee.employee_number", read_only=True)
    leave_type_name = serializers.CharField(source="leave_type.name", read_only=True)
    has_document = serializers.SerializerMethodField()
    approvals = LeaveApprovalSerializer(many=True, read_only=True)

    class Meta:
        model = LeaveRequest
        fields = [
            "id", "employee", "employee_name", "employee_is_self", "employee_number", "leave_type",
            "leave_type_name", "start_date", "end_date", "total_days", "half_day",
            "half_day_period", "reason", "has_document", "status", "submitted_at",
            "approvals",
        ]
        read_only_fields = fields

    def get_employee_name(self, obj):
        return " ".join(part for part in (obj.employee.first_name, obj.employee.last_name) if part)

    def get_employee_is_self(self, obj):
        request = self.context.get("request")
        return bool(request and obj.employee.user_id == request.user.pk)

    def get_has_document(self, obj):
        return bool(obj.supporting_document)


class LeaveBalanceEntrySerializer(serializers.ModelSerializer):
    employee_name = serializers.SerializerMethodField()
    actor_name = serializers.SerializerMethodField()
    leave_type_name = serializers.CharField(source="leave_type.name", read_only=True)

    class Meta:
        model = LeaveBalanceEntry
        fields = [
            "id", "employee", "employee_name", "leave_type", "leave_type_name",
            "leave_year_start", "effective_date", "entry_type", "amount", "source_key",
            "reason", "actor", "actor_name", "created_at",
        ]
        read_only_fields = fields

    def get_employee_name(self, obj):
        return " ".join(part for part in (obj.employee.first_name, obj.employee.last_name) if part)

    def get_actor_name(self, obj):
        if not obj.actor_id:
            return None
        return f"{obj.actor.first_name} {obj.actor.last_name}".strip() or obj.actor.email


class LeaveNotificationSerializer(serializers.ModelSerializer):
    leave_request_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = LeaveNotification
        fields = ["id", "leave_request_id", "kind", "message", "read_at", "created_at"]
        read_only_fields = fields


class LeaveAdjustmentSerializer(serializers.Serializer):
    employee = serializers.PrimaryKeyRelatedField(queryset=Employee.objects.all())
    leave_type = serializers.PrimaryKeyRelatedField(queryset=LeaveType.objects.all())
    effective_date = serializers.DateField()
    amount = serializers.DecimalField(max_digits=9, decimal_places=4)
    reason = serializers.CharField(max_length=500, allow_blank=False)

    def validate(self, attrs):
        request = self.context["request"]
        if attrs["employee"].organization_id != request.organization.pk:
            raise serializers.ValidationError({"employee": "The employee belongs to another organization."})
        if attrs["leave_type"].organization_id != request.organization.pk:
            raise serializers.ValidationError({"leave_type": "The leave type belongs to another organization."})
        if attrs["amount"] == Decimal("0"):
            raise serializers.ValidationError({"amount": "Adjustment amount must not be zero."})
        return attrs


class LeaveActionSerializer(serializers.Serializer):
    comments = serializers.CharField(max_length=2000, allow_blank=False)


class LeaveDelegationSerializer(serializers.Serializer):
    delegate_to = serializers.UUIDField()
    reason = serializers.CharField(max_length=500, allow_blank=False)

    def validate_delegate_to(self, value):
        request = self.context["request"]
        if value == request.user.pk:
            raise serializers.ValidationError("Choose another authorized approver.")
        from apps.accounts.models import Membership

        authorized = Membership.objects.filter(
            organization_id=request.organization.pk,
            status=Membership.Status.ACTIVE,
            user_id=value,
            roles__permissions__code__in=["leave.approve.team", "leave.approve.all"],
        ).exists()
        if not authorized:
            raise serializers.ValidationError("Choose an active approver in this organization.")
        return value


class LeaveCalendarQuerySerializer(serializers.Serializer):
    start = serializers.DateField()
    end = serializers.DateField()

    def validate(self, attrs):
        if attrs["end"] < attrs["start"]:
            raise serializers.ValidationError({"end": "Calendar end must be on or after its start."})
        if (attrs["end"] - attrs["start"]).days > 93:
            raise serializers.ValidationError({"end": "Calendar ranges are limited to 94 days."})
        return attrs


