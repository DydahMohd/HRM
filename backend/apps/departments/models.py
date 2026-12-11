from django.db import models

from apps.organizations.models import TenantBoundModel


class Department(TenantBoundModel):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"

    name = models.CharField(max_length=120)
    code = models.SlugField(max_length=40)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    parent = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="children",
    )
    manager = models.ForeignKey(
        "employees.Employee",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="managed_departments",
    )

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "name"], name="unique_department_name_per_org"),
            models.UniqueConstraint(fields=["organization", "code"], name="unique_department_code_per_org"),
        ]
        indexes = [
            models.Index(fields=["organization", "status"], name="department_org_status_idx"),
        ]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        parent = self.parent
        while parent is not None:
            if parent.pk == self.pk:
                from django.core.exceptions import ValidationError

                raise ValidationError({"parent": "A department cannot report to itself or its descendants."})
            parent = parent.parent
        return super().save(*args, **kwargs)


class Position(TenantBoundModel):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"

    title = models.CharField(max_length=120)
    code = models.SlugField(max_length=40)
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        related_name="positions",
        null=True,
        blank=True,
    )
    description = models.TextField(blank=True)
    required_qualifications = models.TextField(blank=True)
    responsibilities = models.TextField(blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    grade = models.ForeignKey(
        "departments.JobGrade",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="positions",
    )
    reporting_position = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="direct_reports",
    )

    class Meta:
        ordering = ["title"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "code"], name="unique_position_code_per_org"),
        ]
        indexes = [
            models.Index(fields=["organization", "department", "status"], name="position_org_dept_status_idx"),
        ]

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        reporting_position = self.reporting_position
        while reporting_position is not None:
            if reporting_position.pk == self.pk:
                from django.core.exceptions import ValidationError

                raise ValidationError(
                    {"reporting_position": "A position cannot report to itself or its descendants."}
                )
            reporting_position = reporting_position.reporting_position
        return super().save(*args, **kwargs)


class JobGrade(TenantBoundModel):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"

    code = models.SlugField(max_length=40)
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    minimum_salary = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    maximum_salary = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "code"], name="unique_grade_code_per_org"),
        ]

    def __str__(self):
        return f"{self.code} - {self.name}"


class Branch(TenantBoundModel):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"

    name = models.CharField(max_length=120)
    code = models.SlugField(max_length=40)
    address = models.CharField(max_length=350, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=40, blank=True)
    manager = models.ForeignKey(
        "employees.Employee",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="managed_branches",
    )
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "code"], name="unique_branch_code_per_org"),
        ]

    def __str__(self):
        return self.name


class WorkLocation(TenantBoundModel):
    class Kind(models.TextChoices):
        OFFICE = "office", "Office"
        BRANCH = "branch", "Branch"
        REMOTE = "remote", "Remote"
        HYBRID = "hybrid", "Hybrid"

    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=16, choices=Kind.choices)
    address = models.CharField(max_length=350, blank=True)
    branch = models.ForeignKey(
        Branch,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="work_locations",
    )
    status = models.CharField(max_length=16, choices=Branch.Status.choices, default=Branch.Status.ACTIVE)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name
