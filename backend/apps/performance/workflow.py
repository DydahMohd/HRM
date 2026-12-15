from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.models import Membership
from apps.performance.models import (
    Assessment,
    AssessmentRevision,
    PerformanceApprovalEvent,
    PerformanceWorkflowStage,
)


def enabled_stages(cycle):
    return list(
        PerformanceWorkflowStage.objects.filter(
            organization_id=cycle.organization_id,
            cycle_id=cycle.pk,
            enabled=True,
        ).order_by("sequence", "pk")
    )


def next_stage(cycle, current_stage):
    if current_stage is None:
        return None
    return (
        PerformanceWorkflowStage.objects.filter(
            organization_id=cycle.organization_id,
            cycle_id=cycle.pk,
            enabled=True,
            sequence__gt=current_stage.sequence,
        )
        .order_by("sequence", "pk")
        .first()
    )


def stage_authorizes(stage, assessment, request):
    if stage.stage_type == PerformanceWorkflowStage.Type.SELF_ASSESSMENT:
        return assessment.employee.user_id == request.user.pk
    if stage.stage_type == PerformanceWorkflowStage.Type.LINE_MANAGER:
        return bool(
            assessment.employee.manager_id
            and assessment.employee.manager.user_id == request.user.pk
        )
    if stage.stage_type == PerformanceWorkflowStage.Type.DEPARTMENT_HEAD:
        department = assessment.employee.department
        return bool(department and department.manager_id and department.manager.user_id == request.user.pk)
    if stage.reviewer_employee_id and stage.reviewer_employee.user_id == request.user.pk:
        return True
    membership = getattr(request, "membership", None)
    return bool(
        stage.reviewer_role_code
        and membership
        and membership.status == Membership.Status.ACTIVE
        and membership.roles.filter(
            code=stage.reviewer_role_code,
        ).filter(
            models_role_organization_filter(membership.organization_id)
        ).exists()
    )


def models_role_organization_filter(organization_id):
    from django.db.models import Q

    return Q(organization__isnull=True) | Q(organization_id=organization_id)


def act_on_stage(*, assessment, stage, request, decision, comment, rating=None):
    if assessment.approval_status != Assessment.ApprovalStatus.IN_PROGRESS:
        raise ValidationError({"approval_status": "This assessment is not awaiting a workflow decision."})
    if assessment.current_stage_id != stage.pk:
        raise ValidationError({"stage": "Approval stages must be completed in configured order."})
    if stage.stage_type == PerformanceWorkflowStage.Type.SELF_ASSESSMENT:
        raise ValidationError({"stage": "Submit the employee self-assessment through its dedicated action."})
    if not stage_authorizes(stage, assessment, request):
        raise PermissionDenied("You are not an authorized reviewer for the current approval stage.")
    if decision not in {
        PerformanceApprovalEvent.Decision.APPROVED,
        PerformanceApprovalEvent.Decision.REJECTED,
        PerformanceApprovalEvent.Decision.RETURNED,
    }:
        raise ValidationError({"decision": "Choose approve, reject, or return."})
    if not isinstance(comment, str) or not comment.strip():
        raise ValidationError({"comment": "A decision comment is required."})
    if stage.stage_type == PerformanceWorkflowStage.Type.LINE_MANAGER and decision == PerformanceApprovalEvent.Decision.APPROVED and rating is None:
        raise ValidationError({"rating": "The line-manager stage requires a rating."})

    event = PerformanceApprovalEvent.objects.create(
        organization=assessment.organization,
        assessment=assessment,
        stage=stage,
        stage_name=stage.name,
        actor=request.user,
        decision=decision,
        comment=comment.strip(),
        rating=rating,
    )
    now = timezone.now()
    if decision == PerformanceApprovalEvent.Decision.REJECTED:
        assessment.status = Assessment.Status.REJECTED
        assessment.approval_status = Assessment.ApprovalStatus.REJECTED
        assessment.reviewed_at = now
    elif decision == PerformanceApprovalEvent.Decision.RETURNED:
        AssessmentRevision.objects.create(
            organization=assessment.organization,
            assessment=assessment,
            author=request.user,
            reason=comment.strip(),
            prior_self_assessment=assessment.self_assessment,
            prior_manager_review=assessment.manager_review,
            prior_self_rating=assessment.self_rating,
            prior_manager_rating=assessment.manager_rating,
        )
        self_stage = next(
            (item for item in enabled_stages(assessment.cycle)
             if item.stage_type == PerformanceWorkflowStage.Type.SELF_ASSESSMENT),
            None,
        )
        assessment.resume_stage = stage
        assessment.current_stage = self_stage
        assessment.status = Assessment.Status.REVISION_REQUESTED
        assessment.approval_status = Assessment.ApprovalStatus.NEEDS_REVISION
    else:
        following = next_stage(assessment.cycle, stage)
        if following is None:
            assessment.current_stage = None
            assessment.approval_status = Assessment.ApprovalStatus.APPROVED
            assessment.status = Assessment.Status.COMPLETED
            assessment.reviewed_at = now
        else:
            assessment.current_stage = following
            assessment.status = (
                Assessment.Status.MANAGER_REVIEW
                if following.stage_type == PerformanceWorkflowStage.Type.LINE_MANAGER
                else Assessment.Status.SELF_SUBMITTED
            )
    if stage.stage_type == PerformanceWorkflowStage.Type.LINE_MANAGER and decision == PerformanceApprovalEvent.Decision.APPROVED:
        assessment.manager_rating = rating
        assessment.manager_review = comment.strip()
    assessment.reviewer = getattr(request, "employee", None)
    if assessment.reviewer is None:
        from apps.employees.models import Employee

        assessment.reviewer = Employee.objects.filter(
            organization_id=assessment.organization_id,
            user_id=request.user.pk,
        ).first()
    assessment.save()
    return event
