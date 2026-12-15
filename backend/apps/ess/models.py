from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from apps.organizations.models import TenantBoundModel


class ESSRequestBase(TenantBoundModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SUBMITTED = "submitted", "Submitted"
        UNDER_REVIEW = "under_review", "Under review"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        ISSUED = "issued", "Issued"
        CLOSED = "closed", "Closed"

    employee = models.ForeignKey("employees.Employee", on_delete=models.PROTECT)
    request_number = models.CharField(max_length=40)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.SUBMITTED)
    submitted_at = models.DateTimeField(auto_now_add=True)
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True)
    reviewer_comment = models.TextField(blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        abstract = True
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["organization", "request_number"], name="%(app_label)s_%(class)s_number_uniq")]

    def clean(self):
        super().clean()
        if self.employee_id and self.employee.organization_id != self.organization_id:
            raise ValidationError({"employee": "Employee must belong to this organization."})


class ProfileChangeRequest(ESSRequestBase):
    proposed_changes = models.JSONField(default=dict)
    previous_values = models.JSONField(default=dict)

    class Meta(ESSRequestBase.Meta):
        indexes = [models.Index(fields=["organization", "employee", "status"], name="ess_profile_req_idx")]


class HRDocumentRequest(ESSRequestBase):
    class DocumentType(models.TextChoices):
        EMPLOYMENT_CONFIRMATION = "employment_confirmation", "Employment confirmation"
        SALARY_CONFIRMATION = "salary_confirmation", "Salary confirmation"
        INTRODUCTION = "introduction", "Introduction letter"
        OTHER = "other", "Other HR letter"

    document_type = models.CharField(max_length=32, choices=DocumentType.choices)
    details = models.TextField(max_length=2000, blank=True)
    issued_document = models.ForeignKey("employees.EmployeeDocument", on_delete=models.SET_NULL, null=True, blank=True)

    class Meta(ESSRequestBase.Meta):
        indexes = [models.Index(fields=["organization", "employee", "status"], name="ess_document_req_idx")]


class GeneralHRRequest(ESSRequestBase):
    subject = models.CharField(max_length=180)
    description = models.TextField(max_length=4000)
    category = models.CharField(max_length=80, default="general")

    class Meta(ESSRequestBase.Meta):
        indexes = [models.Index(fields=["organization", "employee", "status"], name="ess_general_req_idx")]


class ESSRequestEvent(TenantBoundModel):
    request_type = models.CharField(max_length=24)
    request_id = models.UUIDField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=24)
    comment = models.TextField(blank=True)

    class Meta:
        ordering = ["created_at", "pk"]
        indexes = [models.Index(fields=["organization", "request_type", "request_id"], name="ess_request_event_idx")]


class HRAnnouncement(TenantBoundModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"
        ARCHIVED = "archived", "Archived"

    title = models.CharField(max_length=180)
    body = models.TextField(max_length=10000)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    publish_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    requires_acknowledgement = models.BooleanField(default=False)
    departments = models.ManyToManyField("departments.Department", blank=True, related_name="ess_announcements")
    branches = models.ManyToManyField("departments.Branch", blank=True, related_name="ess_announcements")
    target_employee_statuses = models.JSONField(default=list, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)

    class Meta:
        ordering = ["-publish_at", "-created_at"]
        indexes = [models.Index(fields=["organization", "status", "publish_at"], name="ess_announce_scope_idx")]

    def clean(self):
        super().clean()
        if self.publish_at and self.expires_at and self.expires_at <= self.publish_at:
            raise ValidationError({"expires_at": "Expiry must follow publication."})


class AnnouncementAcknowledgement(TenantBoundModel):
    announcement = models.ForeignKey(HRAnnouncement, on_delete=models.CASCADE, related_name="acknowledgements")
    employee = models.ForeignKey("employees.Employee", on_delete=models.CASCADE, related_name="ess_announcement_acks")
    acknowledged_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["organization", "announcement", "employee"], name="ess_announcement_employee_ack_uniq")]
