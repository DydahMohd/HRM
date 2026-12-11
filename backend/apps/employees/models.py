from pathlib import PurePath
from uuid import uuid4

from django.conf import settings
from django.db import models

from apps.core.fields import EncryptedCharField
from apps.organizations.models import TenantBoundModel
from apps.employees.storage import private_employee_storage


def employee_photo_path(instance, filename):
    suffix = PurePath(filename).suffix.lower()
    return f"organizations/{instance.organization_id}/employees/{instance.pk}/photo/{uuid4().hex}{suffix}"


def employee_document_path(instance, filename):
    suffix = PurePath(filename).suffix.lower()
    return (
        f"organizations/{instance.organization_id}/employees/{instance.employee_id}/"
        f"documents/{uuid4().hex}{suffix}"
    )


class Employee(TenantBoundModel):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        ON_LEAVE = "on_leave", "On leave"
        INACTIVE = "inactive", "Inactive"
        SUSPENDED = "suspended", "Suspended"
        TERMINATED = "terminated", "Terminated"
        RESIGNED = "resigned", "Resigned"
        RETIRED = "retired", "Retired"

    class EmploymentType(models.TextChoices):
        FULL_TIME = "full_time", "Full time"
        PART_TIME = "part_time", "Part time"
        FIXED_TERM = "fixed_term", "Fixed term"
        TEMPORARY = "temporary", "Temporary"
        CONTRACTOR = "contractor", "Contractor"
        INTERN = "intern", "Intern"

    class Gender(models.TextChoices):
        FEMALE = "female", "Female"
        MALE = "male", "Male"
        NON_BINARY = "non_binary", "Non-binary"
        SELF_DESCRIBED = "self_described", "Self-described"
        PREFER_NOT_TO_SAY = "prefer_not_to_say", "Prefer not to say"

    class MaritalStatus(models.TextChoices):
        SINGLE = "single", "Single"
        MARRIED = "married", "Married"
        DIVORCED = "divorced", "Divorced"
        WIDOWED = "widowed", "Widowed"
        OTHER = "other", "Other"

    employee_number = models.CharField(max_length=40)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="employee_profiles",
        null=True,
        blank=True,
    )
    first_name = models.CharField(max_length=100)
    middle_name = models.CharField(max_length=100, blank=True)
    last_name = models.CharField(max_length=100)
    preferred_name = models.CharField(max_length=100, blank=True)
    date_of_birth = models.DateField(null=True, blank=True)
    gender = models.CharField(max_length=24, choices=Gender.choices, blank=True)
    nationality = models.CharField(max_length=80, blank=True)
    marital_status = models.CharField(max_length=16, choices=MaritalStatus.choices, blank=True)
    national_identification_number = EncryptedCharField(blank=True, default="")
    hire_date = models.DateField()
    employment_type = models.CharField(
        max_length=16,
        choices=EmploymentType.choices,
        default=EmploymentType.FULL_TIME,
    )
    work_location = models.CharField(max_length=180, blank=True)
    salary = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    salary_currency = models.CharField(max_length=3, blank=True)
    profile_photo = models.FileField(
        storage=private_employee_storage,
        upload_to=employee_photo_path,
        blank=True,
        max_length=512,
    )
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    department = models.ForeignKey(
        "departments.Department",
        on_delete=models.PROTECT,
        related_name="employees",
        null=True,
        blank=True,
    )
    position = models.ForeignKey(
        "departments.Position",
        on_delete=models.PROTECT,
        related_name="employees",
        null=True,
        blank=True,
    )
    manager = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        related_name="direct_reports",
        null=True,
        blank=True,
    )
    branch = models.ForeignKey(
        "departments.Branch",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="employees",
    )
    work_location_record = models.ForeignKey(
        "departments.WorkLocation",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="employees",
    )
    terminated_at = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["last_name", "first_name"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "employee_number"],
                name="unique_employee_number_per_org",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "status"], name="employee_org_status_idx"),
            models.Index(fields=["organization", "department"], name="employee_org_department_idx"),
            models.Index(fields=["organization", "hire_date"], name="employee_org_hire_date_idx"),
        ]

    def __str__(self):
        return f"{self.first_name} {self.last_name}"

    def save(self, *args, **kwargs):
        manager = self.manager
        while manager is not None:
            if manager.pk == self.pk:
                from django.core.exceptions import ValidationError

                raise ValidationError({"manager": "An employee cannot report to themselves or their descendants."})
            manager = manager.manager
        return super().save(*args, **kwargs)


class EmployeeContact(TenantBoundModel):
    class Kind(models.TextChoices):
        PERSONAL_EMAIL = "personal_email", "Personal email"
        WORK_EMAIL = "work_email", "Work email"
        PHONE = "phone", "Phone"
        MOBILE = "mobile", "Mobile"

    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name="contacts")
    kind = models.CharField(max_length=24, choices=Kind.choices)
    value = models.CharField(max_length=254)
    is_primary = models.BooleanField(default=False)

    class Meta:
        ordering = ["-is_primary", "kind"]
        indexes = [
            models.Index(fields=["organization", "employee"], name="contact_org_employee_idx"),
        ]


class EmployeeAddress(TenantBoundModel):
    class Kind(models.TextChoices):
        HOME = "home", "Home"
        MAILING = "mailing", "Mailing"

    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name="addresses")
    kind = models.CharField(max_length=16, choices=Kind.choices, default=Kind.HOME)
    line_1 = models.CharField(max_length=180)
    line_2 = models.CharField(max_length=180, blank=True)
    city = models.CharField(max_length=100)
    region = models.CharField(max_length=100, blank=True)
    postal_code = models.CharField(max_length=24, blank=True)
    country_code = models.CharField(max_length=2)
    is_primary = models.BooleanField(default=False)

    class Meta:
        ordering = ["-is_primary", "kind"]
        indexes = [
            models.Index(fields=["organization", "employee"], name="address_org_employee_idx"),
        ]


class EmployeeEmergencyContact(TenantBoundModel):
    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name="emergency_contacts")
    name = models.CharField(max_length=180)
    relationship = models.CharField(max_length=60)
    phone = models.CharField(max_length=40)
    email = models.EmailField(blank=True)
    address = models.CharField(max_length=350, blank=True)
    priority = models.PositiveSmallIntegerField(default=1)

    class Meta:
        ordering = ["priority", "name"]
        indexes = [
            models.Index(fields=["organization", "employee"], name="emergency_org_employee_idx"),
        ]


class EmployeeDocument(TenantBoundModel):
    class DocumentType(models.TextChoices):
        CONTRACT = "contract", "Contract"
        IDENTIFICATION = "identification", "Identification"
        ACADEMIC_CERTIFICATE = "academic_certificate", "Academic certificate"
        PROFESSIONAL_CERTIFICATE = "professional_certificate", "Professional certificate"
        APPOINTMENT_LETTER = "appointment_letter", "Appointment letter"
        OTHER = "other", "Other"

    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name="documents")
    document_type = models.CharField(max_length=24, choices=DocumentType.choices)
    name = models.CharField(max_length=180)
    file = models.FileField(
        storage=private_employee_storage,
        upload_to=employee_document_path,
        blank=True,
        null=True,
        max_length=512,
    )
    mime_type = models.CharField(max_length=120)
    contract = models.ForeignKey(
        "employees.EmploymentContract",
        on_delete=models.SET_NULL,
        related_name="documents",
        null=True,
        blank=True,
    )
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="uploaded_employee_documents",
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["organization", "employee"], name="document_org_employee_idx"),
        ]


class EmploymentContract(TenantBoundModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        ACTIVE = "active", "Active"
        COMPLETED = "completed", "Completed"
        TERMINATED = "terminated", "Terminated"

    class ContractType(models.TextChoices):
        PERMANENT = "permanent", "Permanent"
        FIXED_TERM = "fixed_term", "Fixed term"
        TEMPORARY = "temporary", "Temporary"
        CONTRACTOR = "contractor", "Contractor"
        INTERNSHIP = "internship", "Internship"

    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="employment_contracts")
    contract_type = models.CharField(max_length=20, choices=ContractType.choices)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DRAFT)
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    renewed_from = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        related_name="renewals",
        null=True,
        blank=True,
    )

    class Meta:
        ordering = ["-start_date"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(end_date__isnull=True) | models.Q(end_date__gte=models.F("start_date")),
                name="contract_end_after_start",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "employee", "start_date"], name="contract_org_employee_date_idx"),
        ]

    def __str__(self):
        return f"{self.employee} - {self.get_contract_type_display()}"


class EmployeeHistory(TenantBoundModel):
    class EventType(models.TextChoices):
        STATUS_CHANGE = "status_change", "Employment status change"
        DEPARTMENT_CHANGE = "department_change", "Department transfer"
        POSITION_CHANGE = "position_change", "Position change"
        COMPENSATION_CHANGE = "compensation_change", "Compensation change"
        CONTRACT_RENEWAL = "contract_renewal", "Contract renewal"
        EMPLOYMENT_CHANGE = "employment_change", "Employment details change"

    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name="history")
    event_type = models.CharField(max_length=32, choices=EventType.choices)
    effective_date = models.DateField()
    reason = models.CharField(max_length=500, blank=True)
    changes = models.JSONField(default=dict, blank=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="employee_history_events",
    )

    class Meta:
        ordering = ["-effective_date", "-created_at"]
        indexes = [
            models.Index(fields=["organization", "employee", "-effective_date"], name="employee_history_idx"),
        ]


class ContractExpiryNotification(TenantBoundModel):
    contract = models.ForeignKey(
        EmploymentContract,
        on_delete=models.CASCADE,
        related_name="expiry_notifications",
    )
    days_before = models.PositiveSmallIntegerField()
    expected_end_date = models.DateField()
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["contract", "days_before"],
                name="unique_contract_expiry_notification",
            ),
        ]

    @property
    def employee(self):
        return self.contract.employee
