from calendar import monthrange
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from uuid import uuid4

from django.db import transaction
from django.db.models import Q, Sum
from rest_framework.exceptions import ValidationError

from apps.attendance.services import applicable_holiday, get_attendance_policy, schedule_for_employee
from apps.attendance.models import AttendanceRecord, EmployeeShiftAssignment, Holiday
from apps.accounts.models import Membership
from apps.audit.services import record_audit_event
from apps.employees.models import Employee
from apps.leaves.models import (
    LeaveBalanceEntry,
    LeaveApproval,
    LeaveApprovalDelegation,
    LeaveApprovalEvent,
    LeaveNotification,
    LeavePolicy,
    LeaveRequest,
    LeaveType,
    LeaveWorkflowStep,
)


ZERO = Decimal("0.0000")
FOUR_PLACES = Decimal("0.0001")
ACTIVE_REQUEST_STATUSES = [
    LeaveRequest.Status.PENDING,
    LeaveRequest.Status.CLARIFICATION,
    LeaveRequest.Status.APPROVED,
]


def round_days(value):
    return Decimal(value).quantize(FOUR_PLACES, rounding=ROUND_HALF_UP)


def get_leave_policy(organization, *, create=False):
    if create:
        policy, _created = LeavePolicy.objects.get_or_create(organization=organization)
        return policy
    return LeavePolicy.objects.filter(organization_id=organization.pk).first()


def leave_year_start(target_date, policy):
    month = policy.leave_year_start_month if policy else 1
    day = policy.leave_year_start_day if policy else 1
    candidate = date(target_date.year, month, day)
    if target_date < candidate:
        candidate = date(target_date.year - 1, month, day)
    return candidate


def leave_year_end(year_start, policy):
    month = policy.leave_year_start_month if policy else 1
    day = policy.leave_year_start_day if policy else 1
    return date(year_start.year + 1, month, day) - timedelta(days=1)


def year_start_for_year(year, policy):
    return date(
        year,
        policy.leave_year_start_month if policy else 1,
        policy.leave_year_start_day if policy else 1,
    )


def is_employee_eligible(employee, leave_type, target_date):
    if employee.status not in {Employee.Status.ACTIVE, Employee.Status.ON_LEAVE}:
        return False
    if leave_type.eligible_employment_types and employee.employment_type not in leave_type.eligible_employment_types:
        return False
    return (target_date - employee.hire_date).days >= leave_type.eligibility_min_service_days


def calculate_leave_days(employee, leave_type, start_date, end_date, *, half_day=False, policy=None):
    if end_date < start_date:
        raise ValidationError({"end_date": "Leave end date must be on or after the start date."})
    if half_day and (not leave_type.allow_half_day or start_date != end_date):
        raise ValidationError({"half_day": "This leave type allows half-day requests for a single date only."})
    if not is_employee_eligible(employee, leave_type, start_date):
        raise ValidationError({"leave_type": "The employee is not eligible for this leave type on the requested date."})

    policy = policy or get_leave_policy(employee.organization)
    start = leave_year_start(start_date, policy)
    end = leave_year_start(end_date, policy)
    if leave_year_end(start, policy) < end_date and end == start:
        raise ValidationError({"end_date": "The configured leave-year boundary is invalid for this date range."})

    attendance_policy = get_attendance_policy(employee.organization)
    assignments = list(
        EmployeeShiftAssignment.objects.filter(
            organization_id=employee.organization_id,
            employee_id=employee.pk,
            effective_from__lte=end_date,
        )
        .filter(models_q_effective_on_or_after(start_date))
        .select_related("shift")
        .order_by("-effective_from")
    )
    holidays = list(
        Holiday.objects.filter(organization_id=employee.organization_id).prefetch_related("branches")
    )
    days_by_year = {}
    leave_dates = []
    current = start_date
    while current <= end_date:
        if not is_employee_eligible(employee, leave_type, current):
            current += timedelta(days=1)
            continue
        assigned_shift = next(
            (
                item.shift
                for item in assignments
                if item.effective_from <= current and (item.effective_to is None or item.effective_to >= current)
            ),
            None,
        )
        schedule = schedule_for_employee(
            employee,
            current,
            policy=attendance_policy,
            shift=assigned_shift,
            resolve_assignment=False,
        )
        if current.weekday() in schedule["working_days"] and not applicable_holiday(employee, current, holidays):
            year = leave_year_start(current, policy)
            days_by_year.setdefault(year.isoformat(), ZERO)
            days_by_year[year.isoformat()] += Decimal("0.5") if half_day else Decimal("1")
            leave_dates.append(current.isoformat())
        current += timedelta(days=1)

    total_days = round_days(sum(days_by_year.values(), ZERO))
    if total_days <= ZERO:
        raise ValidationError({"start_date": "The requested period contains no eligible working days."})
    if leave_type.max_consecutive_days and total_days > Decimal(leave_type.max_consecutive_days):
        raise ValidationError({"end_date": "The request exceeds this leave type's configured consecutive-day limit."})
    return {
        "total_days": total_days,
        "leave_dates": leave_dates,
        "leave_year_days": {key: str(round_days(value)) for key, value in days_by_year.items()},
    }


def models_q_effective_on_or_after(start_date):
    return Q(effective_to__isnull=True) | Q(effective_to__gte=start_date)


def find_overlapping_request(employee, leave_dates, *, exclude=None):
    wanted_dates = set(leave_dates)
    candidates = LeaveRequest.objects.filter(
        organization_id=employee.organization_id,
        employee_id=employee.pk,
        status__in=ACTIVE_REQUEST_STATUSES,
        start_date__lte=max(date.fromisoformat(item) for item in wanted_dates),
        end_date__gte=min(date.fromisoformat(item) for item in wanted_dates),
    )
    if exclude:
        candidates = candidates.exclude(pk=exclude.pk)
    for candidate in candidates.only("leave_dates").iterator():
        if wanted_dates.intersection(candidate.leave_dates):
            return candidate
    return None


def balance_total(employee, leave_type, year_start):
    return LeaveBalanceEntry.objects.filter(
        organization_id=employee.organization_id,
        employee_id=employee.pk,
        leave_type_id=leave_type.pk,
        leave_year_start=year_start,
    ).aggregate(total=Sum("amount"))["total"] or ZERO


def pending_days(employee, leave_type, year_start, *, exclude=None):
    query = LeaveRequest.objects.filter(
        organization_id=employee.organization_id,
        employee_id=employee.pk,
        leave_type_id=leave_type.pk,
        status__in=[LeaveRequest.Status.PENDING, LeaveRequest.Status.CLARIFICATION],
    )
    if exclude:
        query = query.exclude(pk=exclude.pk)
    year_key = year_start.isoformat()
    total = ZERO
    for entry in query.only("leave_year_days").iterator():
        total += Decimal(entry.leave_year_days.get(year_key, "0"))
    return round_days(total)


def ensure_balance_available(employee, leave_type, year_days, *, exclude=None):
    for year_key, requested in year_days.items():
        year_start = date.fromisoformat(year_key)
        available = balance_total(employee, leave_type, year_start)
        reserved = pending_days(employee, leave_type, year_start, exclude=exclude)
        required = Decimal(requested)
        if available - reserved < required:
            raise ValidationError(
                {
                    "leave_type": (
                        f"Insufficient {leave_type.name} balance for leave year {year_start.year}. "
                        "Ask HR to review accruals or record an authorized adjustment."
                    )
                }
            )


def balance_summary(employee, leave_type, year_start):
    entries = LeaveBalanceEntry.objects.filter(
        organization_id=employee.organization_id,
        employee_id=employee.pk,
        leave_type_id=leave_type.pk,
        leave_year_start=year_start,
    )
    by_type = {
        item["entry_type"]: item["total"] or ZERO
        for item in entries.values("entry_type").annotate(total=Sum("amount"))
    }
    accrued = by_type.get(LeaveBalanceEntry.EntryType.ALLOCATION, ZERO) + by_type.get(
        LeaveBalanceEntry.EntryType.ACCRUAL, ZERO
    )
    carried = by_type.get(LeaveBalanceEntry.EntryType.CARRY_FORWARD, ZERO)
    adjustments = by_type.get(LeaveBalanceEntry.EntryType.ADJUSTMENT, ZERO) + by_type.get(
        LeaveBalanceEntry.EntryType.TERMINATION, ZERO
    )
    used = -by_type.get(LeaveBalanceEntry.EntryType.USAGE, ZERO)
    total = sum(by_type.values(), ZERO)
    pending = pending_days(employee, leave_type, year_start)
    return {
        "leave_year_start": year_start,
        "annual_entitlement": leave_type.annual_entitlement,
        "accrued": round_days(accrued),
        "used": round_days(used),
        "pending": pending,
        "carried_forward": round_days(carried),
        "adjustments": round_days(adjustments),
        "remaining": round_days(total - pending),
    }


def balance_rows(employee, target_date):
    policy = get_leave_policy(employee.organization)
    current_year = leave_year_start(target_date, policy)
    return [
        {
            "employee": employee,
            "leave_type": leave_type,
            **balance_summary(employee, leave_type, current_year),
        }
        for leave_type in LeaveType.objects.filter(
            organization_id=employee.organization_id,
            status=LeaveType.Status.ACTIVE,
        )
    ]


def workflow_steps_for(organization, leave_type):
    specific = list(
        LeaveWorkflowStep.objects.filter(
            organization_id=organization.pk,
            leave_type=leave_type,
            is_active=True,
        ).order_by("sequence")
    )
    if specific:
        return specific
    return list(
        LeaveWorkflowStep.objects.filter(
            organization_id=organization.pk,
            leave_type__isnull=True,
            is_active=True,
        ).order_by("sequence")
    )


def workflow_recipients(organization, employee, approver_type, role_code="", approver_employee=None):
    if approver_type == LeaveWorkflowStep.ApproverType.MANAGER:
        if not employee.manager_id or not employee.manager.user_id:
            return []
        user_ids = [employee.manager.user_id]
    elif approver_type == LeaveWorkflowStep.ApproverType.EMPLOYEE:
        if not approver_employee or not approver_employee.user_id:
            return []
        user_ids = [approver_employee.user_id]
    else:
        memberships = Membership.objects.filter(
            organization_id=organization.pk,
            status=Membership.Status.ACTIVE,
            roles__code=role_code,
        )
        user_ids = list(memberships.values_list("user_id", flat=True).distinct())
    recipients = list(
        Membership.objects.filter(
            organization_id=organization.pk,
            status=Membership.Status.ACTIVE,
            user_id__in=user_ids,
        ).values_list("user_id", flat=True).distinct()
    )
    policy = get_leave_policy(organization)
    if employee.user_id and not (policy and policy.allow_self_approval):
        recipients = [recipient_id for recipient_id in recipients if recipient_id != employee.user_id]
    return recipients


def create_leave_notification(organization, recipient_id, kind, message, dedupe_key, leave_request=None):
    notification, _created = LeaveNotification.objects.get_or_create(
        organization=organization,
        recipient_id=recipient_id,
        dedupe_key=dedupe_key,
        defaults={
            "kind": kind,
            "message": message,
            "leave_request": leave_request,
        },
    )
    return notification


def create_approval_tasks(leave_request, request=None):
    steps = workflow_steps_for(leave_request.organization, leave_request.leave_type)
    if not steps:
        raise ValidationError(
            {"workflow": "Configure at least one active approval workflow step before employees submit leave."}
        )
    for index, step in enumerate(steps):
        approver_employee = step.approver_employee
        recipients = workflow_recipients(
            leave_request.organization,
            leave_request.employee,
            step.approver_type,
            step.approver_role_code,
            approver_employee,
        )
        if not recipients:
            raise ValidationError(
                {"workflow": f"No active approver is configured for workflow step {step.sequence}."}
            )
        assigned_to_id = recipients[0] if step.approver_type != LeaveWorkflowStep.ApproverType.ROLE else None
        approval = LeaveApproval.objects.create(
            organization=leave_request.organization,
            leave_request=leave_request,
            sequence=step.sequence,
            approver_type=step.approver_type,
            approver_role_code=step.approver_role_code,
            assigned_to_id=assigned_to_id,
            status=LeaveApproval.Status.PENDING if index == 0 else LeaveApproval.Status.WAITING,
        )
        if index == 0:
            for recipient_id in recipients:
                create_leave_notification(
                    leave_request.organization,
                    recipient_id,
                    LeaveNotification.Kind.APPROVAL_REQUESTED,
                    f"Leave approval requested for {leave_request.employee.first_name} {leave_request.employee.last_name}.",
                    f"request:{leave_request.pk}:approval:{step.sequence}:user:{recipient_id}",
                    leave_request,
                )
    if request:
        record_audit_event(
            request=request,
            action="leave.request_submitted",
            entity_type="leave_request",
            object_id=leave_request.pk,
            metadata={
                "leave_type": leave_request.leave_type.code,
                "total_days": str(leave_request.total_days),
            },
        )


def actor_can_approve(user, membership, leave_request, approval):
    policy = get_leave_policy(leave_request.organization)
    if leave_request.employee.user_id == user.pk and not (policy and policy.allow_self_approval):
        return False
    if membership.roles.filter(
        permissions__code="leave.approve.all",
    ).filter(
        models_q_role_org(membership.organization_id)
    ).exists():
        return True
    if approval.assigned_to_id:
        return approval.assigned_to_id == user.pk
    if approval.approver_type == LeaveWorkflowStep.ApproverType.MANAGER:
        return leave_request.employee.manager_id and leave_request.employee.manager.user_id == user.pk
    if approval.approver_type == LeaveWorkflowStep.ApproverType.EMPLOYEE:
        return approval.assigned_to_id == user.pk
    return membership.roles.filter(
        code=approval.approver_role_code,
    ).filter(models_q_role_org(membership.organization_id)).exists()


def models_q_role_org(organization_id):
    from django.db.models import Q

    return Q(organization__isnull=True) | Q(organization_id=organization_id)


def record_leave_approval_event(approval, actor, action, comments):
    return LeaveApprovalEvent.objects.create(
        organization=approval.organization,
        approval=approval,
        actor=actor,
        action=action,
        comments=comments,
    )


@transaction.atomic
def delegate_leave_approval(request, leave_request, delegate_to_id, reason):
    locked = (
        LeaveRequest.objects.select_for_update()
        .select_related("employee__manager", "employee__user")
        .get(pk=leave_request.pk, organization_id=request.organization.pk)
    )
    approval = locked.approvals.select_for_update().filter(status=LeaveApproval.Status.PENDING).first()
    if approval is None or locked.status != LeaveRequest.Status.PENDING:
        raise ValidationError({"status": "This request is not awaiting an approval decision."})
    if not actor_can_approve(request.user, request.membership, locked, approval):
        from rest_framework.exceptions import PermissionDenied

        raise PermissionDenied("You are not an approver for this workflow step.")
    policy = get_leave_policy(locked.organization)
    if locked.employee.user_id == delegate_to_id and not (policy and policy.allow_self_approval):
        raise ValidationError({"delegate_to": "The employee cannot approve their own request."})
    if approval.assigned_to_id == delegate_to_id:
        raise ValidationError({"delegate_to": "This approval is already assigned to that user."})

    delegation = LeaveApprovalDelegation.objects.create(
        organization=locked.organization,
        approval=approval,
        delegated_by=request.user,
        previous_assignee=approval.assigned_to,
        delegate_to_id=delegate_to_id,
        reason=reason,
    )
    approval.assigned_to_id = delegate_to_id
    approval.save(update_fields=["assigned_to", "updated_at"])
    record_leave_approval_event(
        approval,
        request.user,
        LeaveApprovalEvent.Action.DELEGATED,
        reason,
    )
    create_leave_notification(
        locked.organization,
        delegate_to_id,
        LeaveNotification.Kind.APPROVAL_REQUESTED,
        f"A leave approval was delegated to you for {locked.employee.first_name} {locked.employee.last_name}.",
        f"request:{locked.pk}:delegated:{delegation.pk}",
        locked,
    )
    record_audit_event(
        request=request,
        action="leave.approval_delegated",
        entity_type="leave_approval",
        object_id=approval.pk,
        metadata={
            "delegate_to": str(delegate_to_id),
            "previous_assignee": str(delegation.previous_assignee_id) if delegation.previous_assignee_id else None,
        },
    )
    return locked


@transaction.atomic
def review_leave_request(request, leave_request, action, comments):
    locked = (
        LeaveRequest.objects.select_for_update()
        .select_related("employee__manager", "employee__user", "leave_type")
        .get(pk=leave_request.pk, organization_id=request.organization.pk)
    )
    employee = Employee.objects.select_for_update().get(pk=locked.employee_id)
    approval = locked.approvals.select_for_update().filter(status=LeaveApproval.Status.PENDING).first()
    if approval is None or locked.status != LeaveRequest.Status.PENDING:
        raise ValidationError({"status": "This request is not awaiting an approval decision."})
    if not actor_can_approve(request.user, request.membership, locked, approval):
        from rest_framework.exceptions import PermissionDenied

        raise PermissionDenied("You are not an approver for this workflow step.")

    if action == LeaveApprovalEvent.Action.CLARIFICATION:
        record_leave_approval_event(approval, request.user, action, comments)
        locked.status = LeaveRequest.Status.CLARIFICATION
        locked.save(update_fields=["status", "updated_at"])
        if employee.user_id:
            create_leave_notification(
                locked.organization,
                employee.user_id,
                LeaveNotification.Kind.CLARIFICATION,
                "An approver requested clarification on your leave application.",
                f"request:{locked.pk}:clarification:{uuid4()}",
                locked,
            )
        audit_action = "leave.clarification_requested"
    elif action == LeaveApprovalEvent.Action.REJECTED:
        record_leave_approval_event(approval, request.user, action, comments)
        approval.status = LeaveApproval.Status.REJECTED
        approval.save(update_fields=["status", "updated_at"])
        locked.approvals.filter(status=LeaveApproval.Status.WAITING).update(
            status=LeaveApproval.Status.CANCELLED
        )
        locked.status = LeaveRequest.Status.REJECTED
        locked.save(update_fields=["status", "updated_at"])
        if employee.user_id:
            create_leave_notification(
                locked.organization,
                employee.user_id,
                LeaveNotification.Kind.REJECTED,
                "Your leave application was rejected.",
                f"request:{locked.pk}:rejected",
                locked,
            )
        audit_action = "leave.request_rejected"
    elif action == LeaveApprovalEvent.Action.APPROVED:
        if locked.leave_type.is_paid:
            ensure_balance_available(
                employee,
                locked.leave_type,
                locked.leave_year_days,
                exclude=locked,
            )
        record_leave_approval_event(approval, request.user, action, comments)
        approval.status = LeaveApproval.Status.APPROVED
        approval.save(update_fields=["status", "updated_at"])
        next_approval = locked.approvals.filter(status=LeaveApproval.Status.WAITING).order_by("sequence").first()
        if next_approval:
            next_approval.status = LeaveApproval.Status.PENDING
            next_approval.save(update_fields=["status", "updated_at"])
            for recipient_id in approval_recipients(locked.organization, employee, next_approval):
                create_leave_notification(
                    locked.organization,
                    recipient_id,
                    LeaveNotification.Kind.APPROVAL_REQUESTED,
                    f"Leave approval requested for {employee.first_name} {employee.last_name}.",
                    f"request:{locked.pk}:approval:{next_approval.sequence}:user:{recipient_id}",
                    locked,
                )
            audit_action = "leave.approval_step_approved"
        else:
            if not locked.half_day:
                leave_dates = [date.fromisoformat(item) for item in locked.leave_dates]
                conflict = AttendanceRecord.objects.filter(
                    organization_id=locked.organization_id,
                    employee_id=locked.employee_id,
                    attendance_date__in=leave_dates,
                    clock_in_at__isnull=False,
                ).exists()
                if conflict:
                    raise ValidationError(
                        {"attendance": "The approved leave dates conflict with recorded attendance."}
                    )
            locked.status = LeaveRequest.Status.APPROVED
            locked.save(update_fields=["status", "updated_at"])
            if locked.leave_type.is_paid:
                record_leave_usage(locked, request.user)
            if employee.user_id:
                create_leave_notification(
                    locked.organization,
                    employee.user_id,
                    LeaveNotification.Kind.APPROVED,
                    "Your leave application was approved.",
                    f"request:{locked.pk}:approved",
                    locked,
                )
            audit_action = "leave.request_approved"
    else:
        raise ValidationError({"action": "Choose a valid leave approval action."})

    record_audit_event(
        request=request,
        action=audit_action,
        entity_type="leave_request",
        object_id=locked.pk,
        metadata={"approval_id": str(approval.pk), "comments_recorded": bool(comments)},
    )
    return locked


@transaction.atomic
def respond_to_clarification(request, leave_request, comments):
    locked = (
        LeaveRequest.objects.select_for_update()
        .filter(
            pk=leave_request.pk,
            organization_id=request.organization.pk,
            employee__user_id=request.user.pk,
            status=LeaveRequest.Status.CLARIFICATION,
        )
        .first()
    )
    if locked is None:
        raise ValidationError({"status": "This request is not awaiting clarification from you."})
    approval = locked.approvals.filter(status=LeaveApproval.Status.PENDING).first()
    if approval is None:
        raise ValidationError({"workflow": "The approval step for this request is unavailable."})
    record_leave_approval_event(approval, request.user, LeaveApprovalEvent.Action.EMPLOYEE_RESPONSE, comments)
    locked.status = LeaveRequest.Status.PENDING
    locked.save(update_fields=["status", "updated_at"])
    for recipient_id in approval_recipients(locked.organization, locked.employee, approval):
        create_leave_notification(
            locked.organization,
            recipient_id,
            LeaveNotification.Kind.APPROVAL_REQUESTED,
            "The employee responded to a leave clarification request.",
            f"request:{locked.pk}:clarification-response:{approval.pk}",
            locked,
        )
    record_audit_event(
        request=request,
        action="leave.clarification_responded",
        entity_type="leave_request",
        object_id=locked.pk,
        metadata={"approval_id": str(approval.pk)},
    )
    return locked


def record_leave_usage(leave_request, actor):
    policy = get_leave_policy(leave_request.organization)
    for year_key, amount in leave_request.leave_year_days.items():
        year_start = date.fromisoformat(year_key)
        usage_date = min(
            date.fromisoformat(day)
            for day in leave_request.leave_dates
            if leave_year_start(date.fromisoformat(day), policy) == year_start
        )
        LeaveBalanceEntry.objects.create(
            organization=leave_request.organization,
            employee=leave_request.employee,
            leave_type=leave_request.leave_type,
            leave_year_start=year_start,
            effective_date=usage_date,
            entry_type=LeaveBalanceEntry.EntryType.USAGE,
            amount=-Decimal(amount),
            source_key=f"usage:{leave_request.pk}:{year_key}",
            reason=f"Approved leave request {leave_request.pk}",
            actor=actor,
        )


def run_leave_notifications(as_of=None, organization=None):
    from apps.organizations.models import Organization

    from apps.attendance.services import organization_today

    count = 0
    organizations = (
        Organization.objects.filter(pk=organization.pk)
        if organization
        else Organization.objects.filter(status="active")
    )
    for organization in organizations.iterator():
        today = (
            as_of
            if isinstance(as_of, date) and not isinstance(as_of, datetime)
            else organization_today(organization, as_of)
        )
        policy = get_leave_policy(organization)
        notice_days = policy.upcoming_notice_days if policy else 7
        upcoming = LeaveRequest.objects.filter(
            organization_id=organization.pk,
            status=LeaveRequest.Status.APPROVED,
            start_date__gte=today,
            start_date__lte=today + timedelta(days=notice_days),
        ).select_related("employee__user")
        for leave_request in upcoming.iterator():
            if leave_request.employee.user_id:
                notification, created = LeaveNotification.objects.get_or_create(
                    organization=organization,
                    recipient_id=leave_request.employee.user_id,
                    dedupe_key=f"upcoming:{leave_request.pk}",
                    defaults={
                        "leave_request": leave_request,
                        "kind": LeaveNotification.Kind.UPCOMING,
                        "message": f"Your approved leave starts on {leave_request.start_date.isoformat()}.",
                    },
                )
                count += int(created)
        if policy and policy.low_balance_threshold is not None:
            year_start = leave_year_start(today, policy)
            employees = Employee.objects.filter(
                organization_id=organization.pk,
                status__in=[Employee.Status.ACTIVE, Employee.Status.ON_LEAVE],
            ).exclude(user_id=None)
            leave_types = LeaveType.objects.filter(
                organization_id=organization.pk,
                status=LeaveType.Status.ACTIVE,
                is_paid=True,
            )
            for employee in employees.iterator():
                for leave_type in leave_types.iterator():
                    summary = balance_summary(employee, leave_type, year_start)
                    if summary["remaining"] >= policy.low_balance_threshold:
                        continue
                    notification, created = LeaveNotification.objects.get_or_create(
                        organization=organization,
                        recipient_id=employee.user_id,
                        dedupe_key=f"low-balance:{leave_type.pk}:{year_start.isoformat()}",
                        defaults={
                            "kind": LeaveNotification.Kind.LOW_BALANCE,
                            "message": f"Your {leave_type.name} balance is below the configured threshold.",
                        },
                    )
                    count += int(created)
    return count


def _employment_days(employee, leave_type, period_start, period_end):
    eligible_start = max(
        period_start,
        employee.hire_date + timedelta(days=leave_type.eligibility_min_service_days),
    )
    eligible_end = period_end
    if employee.terminated_at:
        eligible_end = min(eligible_end, employee.terminated_at)
    if eligible_end < eligible_start:
        return 0
    return (eligible_end - eligible_start).days + 1


def _credit_entry(
    *,
    organization,
    employee,
    leave_type,
    year_start,
    effective_date,
    entry_type,
    amount,
    source_key,
    reason="",
):
    if amount == ZERO:
        return False
    _entry, created = LeaveBalanceEntry.objects.get_or_create(
        organization=organization,
        employee=employee,
        leave_type=leave_type,
        source_key=source_key,
        defaults={
            "leave_year_start": year_start,
            "effective_date": effective_date,
            "entry_type": entry_type,
            "amount": round_days(amount),
            "reason": reason,
        },
    )
    return created


def accrue_employee_leave(organization, employee, leave_type, as_of):
    eligible_from = employee.hire_date + timedelta(days=leave_type.eligibility_min_service_days)
    if as_of < eligible_from:
        return 0
    if employee.status not in {Employee.Status.ACTIVE, Employee.Status.ON_LEAVE} and not employee.terminated_at:
        return 0
    if employee.terminated_at and employee.terminated_at < employee.hire_date:
        return 0
    policy = get_leave_policy(organization)
    year_start = leave_year_start(as_of, policy)
    year_end = leave_year_end(year_start, policy)
    if employee.terminated_at and employee.terminated_at < year_start:
        return 0
    year_days = Decimal((year_end - year_start).days + 1)
    created_count = 0

    previous_start = year_start_for_year(year_start.year - 1, policy)
    previous_balance = balance_total(employee, leave_type, previous_start)
    if leave_type.carry_forward_enabled and previous_balance > ZERO:
        carried = min(previous_balance, leave_type.carry_forward_limit)
        created_count += _credit_entry(
            organization=organization,
            employee=employee,
            leave_type=leave_type,
            year_start=year_start,
            effective_date=year_start,
            entry_type=LeaveBalanceEntry.EntryType.CARRY_FORWARD,
            amount=carried,
            source_key=f"carry:{year_start.isoformat()}",
        )

    if leave_type.accrual_method == LeaveType.AccrualMethod.ANNUAL:
        eligible_days = _employment_days(employee, leave_type, year_start, year_end)
        allocation = round_days(leave_type.annual_entitlement * Decimal(eligible_days) / year_days)
        allocation_key = f"allocation:{year_start.isoformat()}"
        created_allocation = _credit_entry(
            organization=organization,
            employee=employee,
            leave_type=leave_type,
            year_start=year_start,
            effective_date=year_start,
            entry_type=LeaveBalanceEntry.EntryType.ALLOCATION,
            amount=allocation,
            source_key=allocation_key,
        )
        created_count += created_allocation
        if employee.terminated_at:
            credited = LeaveBalanceEntry.objects.filter(
                organization_id=organization.pk,
                employee=employee,
                leave_type=leave_type,
                source_key=allocation_key,
            ).values_list("amount", flat=True).first() or ZERO
            created_count += _credit_entry(
                organization=organization,
                employee=employee,
                leave_type=leave_type,
                year_start=year_start,
                effective_date=employee.terminated_at,
                entry_type=LeaveBalanceEntry.EntryType.TERMINATION,
                amount=allocation - credited,
                source_key=f"termination:{year_start.isoformat()}",
                reason="Prorated annual entitlement through employment end date.",
            )
    elif leave_type.accrual_method == LeaveType.AccrualMethod.MONTHLY:
        cursor = year_start
        while cursor <= as_of:
            days_in_month = monthrange(cursor.year, cursor.month)[1]
            month_end = date(cursor.year, cursor.month, days_in_month)
            is_termination_month = bool(employee.terminated_at and employee.terminated_at <= as_of)
            if month_end > as_of and not is_termination_month:
                break
            period_end = min(month_end, as_of, employee.terminated_at or as_of)
            employed_days = _employment_days(employee, leave_type, cursor, period_end)
            amount = leave_type.annual_entitlement / Decimal(12) * Decimal(employed_days) / Decimal(days_in_month)
            created_count += _credit_entry(
                organization=organization,
                employee=employee,
                leave_type=leave_type,
                year_start=year_start,
                effective_date=period_end,
                entry_type=LeaveBalanceEntry.EntryType.ACCRUAL,
                amount=amount,
                source_key=f"monthly:{cursor.year:04d}-{cursor.month:02d}",
            )
            cursor = month_end + timedelta(days=1)
    elif leave_type.accrual_method == LeaveType.AccrualMethod.PRO_RATA:
        cursor = year_start
        accrual_end = min(as_of, employee.terminated_at or as_of)
        while cursor <= accrual_end:
            month_end = date(cursor.year, cursor.month, monthrange(cursor.year, cursor.month)[1])
            is_termination_month = bool(employee.terminated_at and employee.terminated_at <= as_of)
            if month_end > accrual_end and not is_termination_month:
                break
            period_end = min(month_end, accrual_end)
            employed_days = _employment_days(employee, leave_type, cursor, period_end)
            amount = leave_type.annual_entitlement * Decimal(employed_days) / year_days
            created_count += _credit_entry(
                organization=organization,
                employee=employee,
                leave_type=leave_type,
                year_start=year_start,
                effective_date=period_end,
                entry_type=LeaveBalanceEntry.EntryType.ACCRUAL,
                amount=amount,
                source_key=f"pro-rata:{cursor.year:04d}-{cursor.month:02d}",
            )
            cursor = month_end + timedelta(days=1)

    return created_count


def run_leave_accruals(organization=None, as_of=None):
    from apps.organizations.models import Organization
    from apps.attendance.services import organization_today

    organizations = Organization.objects.filter(pk=organization.pk) if organization else Organization.objects.filter(status="active")
    created = 0
    for org in organizations.iterator():
        target_date = as_of or organization_today(org)
        employees = Employee.objects.filter(
            organization_id=org.pk,
        ).filter(
            Q(status__in=[Employee.Status.ACTIVE, Employee.Status.ON_LEAVE])
            | Q(terminated_at__isnull=False)
        )
        leave_types = LeaveType.objects.filter(organization_id=org.pk, status=LeaveType.Status.ACTIVE)
        for employee in employees.iterator():
            for leave_type in leave_types.iterator():
                created += accrue_employee_leave(org, employee, leave_type, target_date)
    return created


def approved_leave_for_day(employee, target_date):
    for leave_request in LeaveRequest.objects.filter(
        organization_id=employee.organization_id,
        employee_id=employee.pk,
        status=LeaveRequest.Status.APPROVED,
        start_date__lte=target_date,
        end_date__gte=target_date,
    ).only("id", "leave_dates", "half_day", "leave_type_id"):
        if target_date.isoformat() in leave_request.leave_dates:
            return leave_request
    return None


def has_full_day_approved_leave(employee, target_date):
    request = approved_leave_for_day(employee, target_date)
    return bool(request and not request.half_day)


def approval_recipients(organization, employee, approval):
    if approval.assigned_to_id:
        return [approval.assigned_to_id]
    if approval.approver_type == LeaveWorkflowStep.ApproverType.EMPLOYEE:
        return [approval.assigned_to_id] if approval.assigned_to_id else []
    return workflow_recipients(
        organization,
        employee,
        approval.approver_type,
        approval.approver_role_code,
    )
