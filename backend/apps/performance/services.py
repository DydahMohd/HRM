import hashlib
import re
from datetime import date, timedelta
from pathlib import PurePath

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.module_loading import import_string
from rest_framework.exceptions import ValidationError

from apps.accounts.models import Membership
from apps.audit.models import AuditLog
from apps.core.uploads import validate_private_upload
from apps.employees.models import Employee
from apps.organizations.models import Organization
from apps.performance.models import (
    Assessment,
    DevelopmentRecommendation,
    PerformanceEvidence,
    PerformanceEvidencePolicy,
    PerformanceImprovementPlan,
    PerformanceNotification,
    PerformanceCycle,
    PerformanceReminderPolicy,
    PerformanceWorkflowStage,
)


def performance_evidence_policy(organization):
    policy, _created = PerformanceEvidencePolicy.objects.get_or_create(
        organization=organization,
    )
    return policy


def inspect_performance_upload(upload, policy):
    mime_type = validate_private_upload(upload)
    extension = PurePath(upload.name.replace("\\", "/")).suffix.lower()
    if extension not in policy.allowed_extensions:
        raise ValidationError({"file": "This file extension is disabled by the organization's evidence policy."})
    if upload.size > policy.max_file_size_bytes:
        raise ValidationError({"file": "File size exceeds the organization's evidence policy limit."})
    basename = PurePath(upload.name.replace("\\", "/")).name
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", basename)[:255].strip("._")
    if not safe_name:
        safe_name = f"evidence{extension}"
    digest = hashlib.sha256()
    for chunk in upload.chunks():
        digest.update(chunk)
    upload.seek(0)

    scanner_path = getattr(settings, "PERFORMANCE_MALWARE_SCANNER", "")
    if scanner_path:
        scanner = import_string(scanner_path)
        verdict = scanner(upload)
        upload.seek(0)
        if not isinstance(verdict, bool):
            raise RuntimeError("The configured performance malware scanner must return a boolean verdict.")
        scan_status = (
            PerformanceEvidence.ScanStatus.VERIFIED
            if verdict else PerformanceEvidence.ScanStatus.REJECTED
        )
    else:
        scan_status = (
            PerformanceEvidence.ScanStatus.PENDING
            if policy.require_scanning
            else PerformanceEvidence.ScanStatus.UNSCANNED
        )
    return {
        "mime_type": mime_type,
        "file_size": upload.size,
        "sha256": digest.hexdigest(),
        "original_filename": safe_name,
        "scan_status": scan_status,
    }


def audit_scheduled_evidence_change(evidence, action, *, actor=None):
    AuditLog.objects.create(
        organization=evidence.organization,
        actor=actor,
        action=action,
        entity_type="performance.PerformanceEvidence",
        object_id=evidence.pk,
        metadata={
            "scan_status": evidence.scan_status,
            "original_filename": evidence.original_filename,
            "file_size": evidence.file_size,
        },
    )


@transaction.atomic
def process_performance_evidence_retention(*, as_of=None, organization=None):
    as_of = as_of or timezone.localdate()
    policies = PerformanceEvidencePolicy.objects.filter(retention_days__isnull=False)
    if organization is not None:
        policies = policies.filter(organization=organization)
    processed = 0
    for policy in policies.select_related("organization").iterator():
        cutoff = as_of - timedelta(days=policy.retention_days)
        evidence_rows = PerformanceEvidence.objects.filter(
            organization=policy.organization,
            created_at__date__lte=cutoff,
        ).exclude(
            scan_status__in=[
                PerformanceEvidence.ScanStatus.ARCHIVED,
                PerformanceEvidence.ScanStatus.DELETED,
            ]
        )
        for evidence in evidence_rows.iterator():
            if policy.retention_action == PerformanceEvidencePolicy.RetentionAction.DELETE:
                if evidence.file:
                    evidence.file.delete(save=False)
                evidence.scan_status = PerformanceEvidence.ScanStatus.DELETED
                evidence.deleted_at = timezone.now()
                evidence.save(update_fields=["file", "scan_status", "deleted_at", "updated_at"])
                action = "retention_delete"
            else:
                evidence.scan_status = PerformanceEvidence.ScanStatus.ARCHIVED
                evidence.archived_at = timezone.now()
                evidence.save(update_fields=["scan_status", "archived_at", "updated_at"])
                action = "retention_archive"
            audit_scheduled_evidence_change(evidence, action)
            processed += 1
    return processed


def _create_notification(*, organization, user_id, category, object_id, message, target_url):
    if not user_id or not object_id:
        return False
    try:
        _notification, created = PerformanceNotification.objects.get_or_create(
            organization=organization,
            user_id=user_id,
            category=category[:40],
            object_id=object_id,
            defaults={
                "message": message[:240],
                "target_url": target_url[:240],
                "delivery_status": PerformanceNotification.DeliveryStatus.DELIVERED,
                "delivered_at": timezone.now(),
            },
        )
    except IntegrityError:
        return False
    return created


def _reviewer_user_ids(stage, employee):
    if stage.stage_type == "line_manager":
        return [employee.manager.user_id] if employee.manager_id and employee.manager.user_id else []
    if stage.stage_type == "department_head":
        head = employee.department.manager if employee.department_id else None
        return [head.user_id] if head and head.user_id else []
    if stage.reviewer_employee_id and stage.reviewer_employee.user_id:
        return [stage.reviewer_employee.user_id]
    if stage.reviewer_role_code:
        return list(
            Membership.objects.filter(
                organization_id=stage.organization_id,
                status=Membership.Status.ACTIVE,
                roles__code=stage.reviewer_role_code,
            ).values_list("user_id", flat=True).distinct()
        )
    return []


def notify_current_approval_stage(assessment):
    stage = assessment.current_stage
    if stage is None:
        return 0
    return _notify_ids(
        assessment.organization,
        _reviewer_user_ids(stage, assessment.employee),
        f"approval_stage_{stage.sequence}",
        assessment.pk,
        f"{stage.name} is ready for {assessment.employee}.",
        "/performance",
    )


def _notify_ids(organization, user_ids, category, object_id, message, target_url):
    return sum(
        _create_notification(
            organization=organization,
            user_id=user_id,
            category=category,
            object_id=object_id,
            message=message,
            target_url=target_url,
        )
        for user_id in set(user_ids)
    )


def _hr_user_ids(organization):
    return list(
        Membership.objects.filter(
            organization=organization,
            status=Membership.Status.ACTIVE,
            roles__code__in=["hr_administrator", "hr_officer"],
        ).values_list("user_id", flat=True).distinct()
    )


def _parse_review_date(item):
    value = item.get("date") if isinstance(item, dict) else item
    if not isinstance(value, str):
        raise ValueError("PIP review dates must be ISO dates or objects with a date field.")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("PIP review dates must use YYYY-MM-DD.") from exc


def run_performance_notifications(*, as_of=None, organization=None):
    as_of = as_of or timezone.localdate()
    organizations = Organization.objects.filter(status=Organization.Status.ACTIVE)
    if organization is not None:
        organizations = organizations.filter(pk=organization.pk)
    created = 0
    for org in organizations.iterator():
        policy, _created = PerformanceReminderPolicy.objects.get_or_create(organization=org)
        if not policy.enabled:
            continue
        cycles = PerformanceCycle.objects.filter(
            organization=org,
            status=PerformanceCycle.Status.ACTIVE,
        ).prefetch_related("assessments__employee__manager", "assessments__employee__department__manager")
        for cycle in cycles.iterator(chunk_size=200):
            assessments = cycle.assessments.select_related(
                "employee", "employee__manager", "employee__department__manager", "current_stage"
            ).exclude(status__in=[Assessment.Status.COMPLETED, Assessment.Status.REJECTED])
            for assessment in assessments.iterator():
                employee = assessment.employee
                deadline = cycle.review_deadline
                if deadline is None:
                    continue
                days_until = (deadline - as_of).days
                days_overdue = (as_of - deadline).days
                if assessment.status in {Assessment.Status.DRAFT, Assessment.Status.REVISION_REQUESTED}:
                    if days_until in policy.self_reminder_days and employee.user_id:
                        created += _create_notification(
                            organization=org,
                            user_id=employee.user_id,
                            category=f"self_due_{days_until}d",
                            object_id=assessment.pk,
                            message=f"Your self-assessment for {cycle.name} is due in {days_until} day(s).",
                            target_url="/performance",
                        )
                stage = assessment.current_stage
                if assessment.status in {Assessment.Status.SELF_SUBMITTED, Assessment.Status.MANAGER_REVIEW} and stage:
                    if stage.stage_type in {"hr_review", "final_approval"}:
                        offsets = policy.hr_reminder_days
                        category_prefix = "hr_approval"
                    else:
                        offsets = policy.manager_reminder_days
                        category_prefix = "manager_review"
                    if days_until in offsets:
                        created += _notify_ids(
                            org,
                            _reviewer_user_ids(stage, employee),
                            f"{category_prefix}_{days_until}d",
                            assessment.pk,
                            f"{stage.name} for {employee} is due in {days_until} day(s).",
                            "/performance",
                        )
                if days_overdue >= policy.escalation_after_days:
                    escalation_users = []
                    if employee.manager_id and employee.manager.user_id:
                        escalation_users.append(employee.manager.user_id)
                    if policy.notify_hr_on_escalation:
                        escalation_users.extend(_hr_user_ids(org))
                    created += _notify_ids(
                        org,
                        escalation_users,
                        "assessment_escalation",
                        assessment.pk,
                        f"Performance assessment for {employee} is overdue.",
                        "/performance",
                    )

            if cycle.review_deadline and cycle.review_deadline < as_of:
                incomplete = cycle.assessments.exclude(
                    status__in=[Assessment.Status.COMPLETED, Assessment.Status.REJECTED]
                ).exists()
                if incomplete:
                    created += _notify_ids(
                        org,
                        _hr_user_ids(org),
                        "cycle_incomplete",
                        cycle.pk,
                        f"Performance cycle {cycle.name} has incomplete assessments.",
                        "/performance",
                    )

        pips = PerformanceImprovementPlan.objects.filter(
            organization=org,
            status__in=[
                PerformanceImprovementPlan.Status.ACTIVE,
                PerformanceImprovementPlan.Status.UNDER_REVIEW,
                PerformanceImprovementPlan.Status.EXTENDED,
            ],
        ).select_related("employee", "employee__manager")
        for plan in pips.iterator():
            for review_date in plan.review_dates:
                due = _parse_review_date(review_date)
                days_until = (due - as_of).days
                if days_until in policy.pip_review_reminder_days:
                    recipients = [plan.employee.user_id]
                    if plan.employee.manager_id:
                        recipients.append(plan.employee.manager.user_id)
                    created += _notify_ids(
                        org,
                        recipients,
                        f"pip_review_{due.isoformat()}_{days_until}d",
                        plan.pk,
                        f"A PIP review for {plan.employee} is due in {days_until} day(s).",
                        "/performance",
                    )
                if due < as_of and (as_of - due).days >= policy.escalation_after_days:
                    recipients = [plan.employee.user_id, plan.employee.manager.user_id if plan.employee.manager_id else None]
                    if policy.notify_hr_on_escalation:
                        recipients.extend(_hr_user_ids(org))
                    created += _notify_ids(
                        org,
                        recipients,
                        f"pip_overdue_{due.isoformat()}",
                        plan.pk,
                        f"A PIP review for {plan.employee} is overdue.",
                        "/performance",
                    )
    return created


def training_recommendation_payloads(*, organization, employee_id=None, employee_ids=None):
    recommendations = DevelopmentRecommendation.objects.filter(
        organization=organization,
        status=DevelopmentRecommendation.Status.APPROVED,
    ).select_related("employee", "cycle").prefetch_related("competency_gaps")
    if employee_id is not None:
        recommendations = recommendations.filter(employee_id=employee_id)
    if employee_ids is not None:
        recommendations = recommendations.filter(employee_id__in=employee_ids)
    return [
        {
            "recommendation_id": str(item.pk),
            "employee_id": str(item.employee_id),
            "employee_number": item.employee.employee_number,
            "category": item.category,
            "required_skills": item.required_skills,
            "competency_gaps": [
                {"id": str(competency.pk), "name": competency.name}
                for competency in item.competency_gaps.all()
            ],
            "recommended_subjects": item.recommended_subjects,
            "priority": item.priority,
            "suggested_completion_date": (
                item.suggested_completion_date.isoformat()
                if item.suggested_completion_date else None
            ),
            "status": item.status,
            "enrollment_created": False,
        }
        for item in recommendations
    ]
