from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from apps.employees.models import Employee
from apps.organizations.models import TenantBoundModel


def default_training_reminder_days():
    return [7, 3, 1]


class TrainingCourse(TenantBoundModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"
        ARCHIVED = "archived", "Archived"

    class Delivery(models.TextChoices):
        ONLINE = "online", "Online"
        CLASSROOM = "classroom", "Classroom"
        BLENDED = "blended", "Blended"

    title = models.CharField(max_length=180)
    code = models.SlugField(max_length=60)
    description = models.TextField(blank=True)
    category = models.CharField(max_length=80, blank=True)
    delivery_method = models.CharField(max_length=16, choices=Delivery.choices, default=Delivery.ONLINE)
    provider = models.CharField(max_length=160, blank=True)
    duration_hours = models.DecimalField(max_digits=7, decimal_places=2, default=0)
    capacity = models.PositiveIntegerField(null=True, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization", "code"], name="training_course_org_code_unique"),
            models.CheckConstraint(condition=models.Q(duration_hours__gte=0), name="training_course_duration_nonnegative"),
        ]
        indexes = [models.Index(fields=["organization", "status", "category"], name="training_course_scope_idx")]

    def clean(self):
        if self.end_date and self.start_date and self.end_date < self.start_date:
            raise ValidationError({"end_date": "End date must be on or after the start date."})
        if self.duration_hours < 0:
            raise ValidationError({"duration_hours": "Duration cannot be negative."})


class TrainingEnrollment(TenantBoundModel):
    class Status(models.TextChoices):
        REQUESTED = "requested", "Requested"
        REJECTED = "rejected", "Rejected"
        APPROVED = "approved", "Approved"
        IN_PROGRESS = "in_progress", "In progress"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"
        FAILED = "failed", "Failed"

    course = models.ForeignKey(TrainingCourse, on_delete=models.PROTECT, related_name="enrollments")
    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name="training_enrollments")
    recommended_source = models.ForeignKey(
        "performance.DevelopmentRecommendation", on_delete=models.SET_NULL,
        null=True, blank=True, related_name="training_enrollments",
    )
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="training_requests")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="training_approvals")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.REQUESTED)
    progress = models.PositiveSmallIntegerField(default=0)
    requested_at = models.DateTimeField(auto_now_add=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    due_date = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization", "course", "employee"], name="training_enrollment_unique"),
            models.CheckConstraint(condition=models.Q(progress__lte=100), name="training_enrollment_progress_max"),
            models.CheckConstraint(condition=~models.Q(progress=100) | models.Q(status="completed"), name="training_full_progress_completed"),
            models.CheckConstraint(condition=~models.Q(status="completed") | models.Q(progress=100), name="training_completed_full_progress"),
        ]
        indexes = [models.Index(fields=["organization", "employee", "status"], name="training_enroll_scope_idx")]

    def clean(self):
        if not 0 <= self.progress <= 100:
            raise ValidationError({"progress": "Progress must be between 0 and 100."})
        if self.status == self.Status.COMPLETED and self.progress != 100:
            raise ValidationError({"progress": "Completed enrollments must have 100% progress."})
        if self.progress == 100 and self.status != self.Status.COMPLETED:
            raise ValidationError({"status": "100% progress must complete the enrollment."})


class TrainingCertificate(TenantBoundModel):
    enrollment = models.OneToOneField(TrainingEnrollment, on_delete=models.CASCADE, related_name="certificate")
    certificate_number = models.CharField(max_length=80)
    issued_on = models.DateField()
    expires_on = models.DateField(null=True, blank=True)
    issuer = models.CharField(max_length=160, blank=True)
    verification_url = models.URLField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["organization", "certificate_number"], name="training_certificate_number_unique")]

    def clean(self):
        if self.expires_on and self.expires_on < self.issued_on:
            raise ValidationError({"expires_on": "Expiry date cannot precede the issue date."})
        if self.enrollment_id and (
            self.enrollment.organization_id != self.organization_id
            or self.enrollment.status != TrainingEnrollment.Status.COMPLETED
            or self.enrollment.progress != 100
        ):
            raise ValidationError({"enrollment": "Certificates require a completed enrollment in this organization."})


class TrainingApprovalEvent(TenantBoundModel):
    class Decision(models.TextChoices):
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    enrollment = models.ForeignKey(TrainingEnrollment, on_delete=models.CASCADE, related_name="approval_events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    decision = models.CharField(max_length=12, choices=Decision.choices)
    comment = models.TextField()
    acted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["acted_at", "pk"]
        indexes = [models.Index(fields=["organization", "enrollment", "acted_at"], name="training_approval_event_idx")]


class TrainingNotification(TenantBoundModel):
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="training_notifications")
    enrollment = models.ForeignKey(TrainingEnrollment, on_delete=models.CASCADE, null=True, blank=True, related_name="notifications")
    kind = models.CharField(max_length=40)
    message = models.CharField(max_length=300)
    dedupe_key = models.CharField(max_length=180)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["organization", "recipient", "dedupe_key"], name="training_notification_unique_key")]
        indexes = [models.Index(fields=["organization", "recipient", "read_at"], name="training_notif_inbox_idx")]


class TrainingReminderPolicy(TenantBoundModel):
    reminder_days = models.JSONField(default=default_training_reminder_days)
    escalation_after_days = models.PositiveSmallIntegerField(default=1)
    enabled = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["organization"], name="training_reminder_policy_org_unique")]
