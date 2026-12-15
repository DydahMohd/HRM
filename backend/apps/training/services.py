from datetime import date

from django.db import IntegrityError
from django.utils import timezone

from apps.accounts.models import Membership
from apps.training.models import (
    TrainingEnrollment, TrainingNotification, TrainingReminderPolicy,
)


def notify(organization, recipient_id, kind, message, dedupe_key, enrollment=None):
    if not recipient_id:
        return False
    try:
        _notice, created = TrainingNotification.objects.get_or_create(
            organization=organization,
            recipient_id=recipient_id,
            dedupe_key=dedupe_key,
            defaults={"kind": kind, "message": message[:300], "enrollment": enrollment},
        )
    except IntegrityError:
        return False
    return created


def run_training_notifications(*, as_of=None, organization=None):
    from apps.attendance.services import organization_today
    from apps.organizations.models import Organization

    organizations = Organization.objects.filter(status=Organization.Status.ACTIVE)
    if organization is not None:
        organizations = organizations.filter(pk=organization.pk)
    created = 0
    for org in organizations.iterator():
        today = as_of if isinstance(as_of, date) else organization_today(org)
        policy, _created = TrainingReminderPolicy.objects.get_or_create(organization=org)
        if not policy.enabled:
            continue
        enrollments = TrainingEnrollment.objects.filter(
            organization=org,
            status__in=[TrainingEnrollment.Status.APPROVED, TrainingEnrollment.Status.IN_PROGRESS],
        ).select_related("employee", "employee__manager", "course")
        for enrollment in enrollments.iterator(chunk_size=200):
            if not enrollment.due_date:
                continue
            days_until = (enrollment.due_date - today).days
            employee_user = enrollment.employee.user_id
            if days_until in policy.reminder_days and employee_user:
                created += notify(
                    org, employee_user, "due_soon",
                    f"{enrollment.course.title} is due in {days_until} day(s).",
                    f"enrollment:{enrollment.pk}:due:{enrollment.due_date}:{days_until}", enrollment,
                )
            if days_until < 0 and -days_until >= policy.escalation_after_days:
                recipients = {employee_user} if employee_user else set()
                if enrollment.employee.manager_id and enrollment.employee.manager.user_id:
                    recipients.add(enrollment.employee.manager.user_id)
                for recipient_id in recipients:
                    created += notify(
                        org, recipient_id, "overdue", f"{enrollment.course.title} is overdue.",
                        f"enrollment:{enrollment.pk}:overdue:{enrollment.due_date}:{recipient_id}", enrollment,
                    )

        admin_ids = Membership.objects.filter(
            organization=org,
            status=Membership.Status.ACTIVE,
            roles__permissions__code="training.manage",
        ).values_list("user_id", flat=True).distinct()
        for enrollment in TrainingEnrollment.objects.filter(
            organization=org, status=TrainingEnrollment.Status.REQUESTED,
        ).select_related("course", "employee"):
            for recipient_id in admin_ids:
                created += notify(
                    org, recipient_id, "request_received",
                    f"Training request for {enrollment.employee} needs review.",
                    f"enrollment:{enrollment.pk}:admin-request:{recipient_id}", enrollment,
                )
    return created
