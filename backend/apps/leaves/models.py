from datetime import date
from decimal import Decimal
from pathlib import PurePath
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.employees.storage import private_employee_storage
from apps.organizations.models import TenantBoundModel


def leave_document_path(instance, filename):
    suffix = PurePath(filename.replace("\\", "/")).suffix.lower()
    return (
        f"organizations/{instance.organization_id}/leave/{instance.employee_id}/"
        f"{uuid4().hex}{suffix}"
    )


class LeaveType(TenantBoundModel):
    class AccrualMethod(models.TextChoices):
        ANNUAL = "annual_allocation", "Annual allocation"
        MONTHLY = "monthly", "Monthly accrual"
        PRO_RATA = "pro_rata", "Pro-rata accrual"
        CUSTOM = "custom", "Custom (manual ledger)"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"

    name = models.CharField(max_length=120)
    code = models.SlugField(max_length=40)
    description = models.TextField(blank=True)
    is_paid = models.BooleanField(default=True)
    annual_entitlement = models.DecimalField(
        max_digits=7,
        decimal_places=3,
        default=Decimal("0"),
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("366"))],
    )
    max_consecutive_days = models.PositiveSmallIntegerField(null=True, blank=True)
    requires_document = models.BooleanField(default=False)
    allow_half_day = models.BooleanField(default=False)
    accrual_method = models.CharField(
        max_length=24,
        choices=AccrualMethod.choices,
        default=AccrualMethod.ANNUAL,
    )
    carry_forward_enabled = models.BooleanField(default=False)
    carry_forward_limit = models.DecimalField(
        max_digits=7,
        decimal_places=3,
        default=Decimal("0"),
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("366"))],
    )
    eligibility_min_service_days = models.PositiveSmallIntegerField(default=0)
    eligible_employment_types = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "code"], name="unique_leave_type_code_per_org"),
        ]
        indexes = [models.Index(fields=["organization", "status"], name="leave_type_org_status_idx")]

    def clean(self):
        super().clean()
        if not self.carry_forward_enabled and self.carry_forward_limit:
            raise ValidationError({"carry_forward_limit": "Set a carry-forward limit only when carry-forward is enabled."})
        if not isinstance(self.eligible_employment_types, list) or any(
            item not in {"full_time", "part_time", "fixed_term", "temporary", "contractor", "intern"}
            for item in self.eligible_employment_types
        ):
            raise ValidationError({"eligible_employment_types": "Choose valid employee employment types."})


class LeavePolicy(TenantBoundModel):
    leave_year_start_month = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(1), MaxValueValidator(12)],
    )
    leave_year_start_day = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(1), MaxValueValidator(28)],
    )
    allow_self_approval = models.BooleanField(default=False)
    upcoming_notice_days = models.PositiveSmallIntegerField(default=7)
    low_balance_threshold = models.DecimalField(
        max_digits=7,
        decimal_places=3,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("366"))],
    )
    calendar_show_leave_type = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization"], name="one_leave_policy_per_org"),
        ]


class LeaveWorkflowStep(TenantBoundModel):
    class ApproverType(models.TextChoices):
        MANAGER = "manager", "Employee's manager"
        ROLE = "role", "Organization role"
        EMPLOYEE = "employee", "Named employee"

    leave_type = models.ForeignKey(
        LeaveType,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="workflow_steps",
    )
    sequence = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])
    approver_type = models.CharField(max_length=16, choices=ApproverType.choices)
    approver_role_code = models.SlugField(max_length=80, blank=True)
    approver_employee = models.ForeignKey(
        "employees.Employee",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="leave_workflow_steps",
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["sequence"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "leave_type", "sequence"],
                condition=models.Q(leave_type__isnull=False),
                name="unique_leave_type_workflow_sequence",
            ),
            models.UniqueConstraint(
                fields=["organization", "sequence"],
                condition=models.Q(leave_type__isnull=True),
                name="unique_default_leave_workflow_sequence",
            ),
        ]

    def clean(self):
        super().clean()
        if self.approver_type == self.ApproverType.ROLE and not self.approver_role_code:
            raise ValidationError({"approver_role_code": "Select an organization role for this approval step."})
        if self.approver_type != self.ApproverType.ROLE and self.approver_role_code:
            raise ValidationError({"approver_role_code": "Only role approval steps may specify a role."})
        if self.approver_type == self.ApproverType.EMPLOYEE and not self.approver_employee_id:
            raise ValidationError({"approver_employee": "Select the employee who approves this step."})
        if self.approver_type != self.ApproverType.EMPLOYEE and self.approver_employee_id:
            raise ValidationError({"approver_employee": "Only named-employee steps may select an employee."})


class LeaveRequest(TenantBoundModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        CLARIFICATION = "clarification", "Clarification requested"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Cancelled"

    class HalfDayPeriod(models.TextChoices):
        MORNING = "morning", "Morning"
        AFTERNOON = "afternoon", "Afternoon"

    employee = models.ForeignKey(
        "employees.Employee",
        on_delete=models.PROTECT,
        related_name="leave_requests",
    )
    leave_type = models.ForeignKey(LeaveType, on_delete=models.PROTECT, related_name="requests")
    start_date = models.DateField()
    end_date = models.DateField()
    total_days = models.DecimalField(max_digits=7, decimal_places=3, default=Decimal("0"))
    leave_dates = models.JSONField(default=list)
    leave_year_days = models.JSONField(default=dict)
    half_day = models.BooleanField(default=False)
    half_day_period = models.CharField(
        max_length=12,
        choices=HalfDayPeriod.choices,
        blank=True,
    )
    reason = models.TextField(max_length=2000)
    supporting_document = models.FileField(
        storage=private_employee_storage,
        upload_to=leave_document_path,
        blank=True,
        max_length=512,
    )
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    submitted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-submitted_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(end_date__gte=models.F("start_date")), name="leave_request_end_after_start"),
            models.CheckConstraint(condition=models.Q(total_days__gte=0), name="leave_request_nonnegative_days"),
        ]
        indexes = [
            models.Index(fields=["organization", "employee", "status"], name="leave_req_org_emp_status_idx"),
            models.Index(fields=["organization", "start_date", "end_date"], name="leave_req_org_dates_idx"),
        ]


class LeaveApproval(TenantBoundModel):
    class Status(models.TextChoices):
        WAITING = "waiting", "Waiting"
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Cancelled"

    leave_request = models.ForeignKey(LeaveRequest, on_delete=models.CASCADE, related_name="approvals")
    sequence = models.PositiveSmallIntegerField()
    approver_type = models.CharField(max_length=16, choices=LeaveWorkflowStep.ApproverType.choices)
    approver_role_code = models.SlugField(max_length=80, blank=True)
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="leave_approvals_assigned",
    )
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.WAITING)

    class Meta:
        ordering = ["sequence"]
        constraints = [
            models.UniqueConstraint(fields=["leave_request", "sequence"], name="unique_leave_approval_sequence"),
        ]


class LeaveApprovalEvent(TenantBoundModel):
    class Action(models.TextChoices):
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        CLARIFICATION = "clarification", "Clarification requested"
        EMPLOYEE_RESPONSE = "employee_response", "Employee response"
        DELEGATED = "delegated", "Approval delegated"

    approval = models.ForeignKey(LeaveApproval, on_delete=models.CASCADE, related_name="events")
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="leave_approval_events",
    )
    action = models.CharField(max_length=24, choices=Action.choices)
    comments = models.TextField(max_length=2000, blank=True)

    class Meta:
        ordering = ["created_at"]
        indexes = [models.Index(fields=["organization", "approval", "created_at"], name="leave_event_org_appr_idx")]


class LeaveApprovalDelegation(TenantBoundModel):
    approval = models.ForeignKey(
        LeaveApproval,
        on_delete=models.CASCADE,
        related_name="delegations",
    )
    delegated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="leave_approval_delegations_made",
    )
    previous_assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="leave_approval_delegations_received_from",
    )
    delegate_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="leave_approval_delegations_received",
    )
    reason = models.CharField(max_length=500)

    class Meta:
        ordering = ["created_at"]
        indexes = [models.Index(fields=["organization", "approval", "created_at"], name="leave_delegation_appr_idx")]


class LeaveBalanceEntry(TenantBoundModel):
    class EntryType(models.TextChoices):
        ALLOCATION = "allocation", "Annual allocation"
        ACCRUAL = "accrual", "Accrual"
        CARRY_FORWARD = "carry_forward", "Carry forward"
        USAGE = "usage", "Approved leave usage"
        ADJUSTMENT = "adjustment", "Manual adjustment"
        TERMINATION = "termination", "Termination adjustment"

    employee = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, related_name="leave_balance_entries")
    leave_type = models.ForeignKey(LeaveType, on_delete=models.PROTECT, related_name="balance_entries")
    leave_year_start = models.DateField()
    effective_date = models.DateField()
    entry_type = models.CharField(max_length=20, choices=EntryType.choices)
    amount = models.DecimalField(max_digits=9, decimal_places=4)
    source_key = models.CharField(max_length=180)
    reason = models.CharField(max_length=500, blank=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="leave_balance_entries",
    )

    class Meta:
        ordering = ["effective_date", "created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "employee", "leave_type", "source_key"],
                name="unique_leave_balance_source",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "employee", "leave_type", "leave_year_start"], name="leave_balance_lookup_idx"),
        ]


class LeaveNotification(TenantBoundModel):
    class Kind(models.TextChoices):
        APPLICATION_SUBMITTED = "application_submitted", "Application submitted"
        APPROVAL_REQUESTED = "approval_requested", "Approval requested"
        APPROVED = "approved", "Leave approved"
        REJECTED = "rejected", "Leave rejected"
        CLARIFICATION = "clarification", "Clarification requested"
        UPCOMING = "upcoming", "Upcoming leave"
        LOW_BALANCE = "low_balance", "Low leave balance"

    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="leave_notifications")
    leave_request = models.ForeignKey(
        LeaveRequest,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="notifications",
    )
    kind = models.CharField(max_length=24, choices=Kind.choices)
    message = models.CharField(max_length=500)
    dedupe_key = models.CharField(max_length=200)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "recipient", "dedupe_key"],
                name="unique_leave_notification_recipient_key",
            ),
        ]
        indexes = [models.Index(fields=["organization", "recipient", "read_at"], name="leave_notif_inbox_idx")]
