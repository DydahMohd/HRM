from decimal import Decimal
from pathlib import PurePath
from uuid import uuid4

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

from apps.employees.storage import private_employee_storage
from apps.organizations.models import TenantBoundModel


MONEY_ZERO = Decimal("0")


class SalaryStructure(TenantBoundModel):
    name = models.CharField(max_length=120)
    code = models.SlugField(max_length=40)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization", "code"], name="unique_salary_structure_code"),
        ]
        ordering = ["name"]


class EmployeeSalary(TenantBoundModel):
    class Frequency(models.TextChoices):
        MONTHLY = "monthly", "Monthly"
        FORTNIGHTLY = "fortnightly", "Fortnightly"
        WEEKLY = "weekly", "Weekly"

    class PaymentMethod(models.TextChoices):
        BANK = "bank", "Bank transfer"
        CASH = "cash", "Cash"
        MOBILE_MONEY = "mobile_money", "Mobile money"

    employee = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, related_name="salary_records")
    structure = models.ForeignKey(SalaryStructure, on_delete=models.PROTECT, related_name="employee_salaries")
    basic_salary = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(MONEY_ZERO)])
    currency = models.CharField(max_length=3, default="TZS")
    frequency = models.CharField(max_length=16, choices=Frequency.choices, default=Frequency.MONTHLY)
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    bank_name = models.CharField(max_length=120, blank=True)
    account_holder = models.CharField(max_length=180, blank=True)
    bank_account = models.CharField(max_length=120, blank=True)
    payment_method = models.CharField(max_length=16, choices=PaymentMethod.choices, default=PaymentMethod.BANK)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-effective_from", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(effective_to__isnull=True) | models.Q(effective_to__gte=models.F("effective_from")), name="pay_salary_effective_range"),
        ]
        indexes = [
            models.Index(fields=["organization", "employee", "effective_from"], name="pay_salary_lookup_idx"),
        ]


class SalaryRevision(TenantBoundModel):
    salary = models.ForeignKey(EmployeeSalary, on_delete=models.PROTECT, related_name="revisions")
    employee = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, related_name="salary_revisions")
    previous_basic = models.DecimalField(max_digits=14, decimal_places=2)
    new_basic = models.DecimalField(max_digits=14, decimal_places=2)
    effective_date = models.DateField()
    reason = models.CharField(max_length=500)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="payroll_salary_revisions")


class AllowanceType(TenantBoundModel):
    class Calculation(models.TextChoices):
        FIXED = "fixed", "Fixed amount"
        PERCENTAGE = "percentage", "Percentage of basic salary"

    name = models.CharField(max_length=120)
    code = models.SlugField(max_length=40)
    calculation = models.CharField(max_length=16, choices=Calculation.choices, default=Calculation.FIXED)
    fixed_amount = models.DecimalField(max_digits=14, decimal_places=2, default=MONEY_ZERO)
    percentage = models.DecimalField(max_digits=7, decimal_places=4, default=MONEY_ZERO)
    taxable = models.BooleanField(default=True)
    pensionable = models.BooleanField(default=False)
    recurring = models.BooleanField(default=True)
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization", "code"], name="unique_allowance_type_code"),
        ]


class EmployeeAllowance(TenantBoundModel):
    employee = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, related_name="payroll_allowances")
    allowance_type = models.ForeignKey(AllowanceType, on_delete=models.PROTECT, related_name="employee_allowances")
    fixed_override = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    percentage_override = models.DecimalField(max_digits=7, decimal_places=4, null=True, blank=True)
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)


class DeductionType(TenantBoundModel):
    class Kind(models.TextChoices):
        PAYE = "paye", "PAYE"
        PENSION_EMPLOYEE = "pension_employee", "Employee pension"
        PENSION_EMPLOYER = "pension_employer", "Employer pension"
        LOAN = "loan", "Loan"
        ADVANCE = "advance", "Salary advance"
        INSURANCE = "insurance", "Insurance"
        OTHER = "other", "Other authorized deduction"
        SDL_EMPLOYER = "sdl_employer", "SDL employer contribution"
        WCF_EMPLOYER = "wcf_employer", "WCF employer contribution"

    name = models.CharField(max_length=120)
    code = models.SlugField(max_length=40)
    kind = models.CharField(max_length=24, choices=Kind.choices)
    recurring = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization", "code"], name="unique_deduction_type_code"),
        ]


class EmployeeDeduction(TenantBoundModel):
    employee = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, related_name="payroll_deductions")
    deduction_type = models.ForeignKey(DeductionType, on_delete=models.PROTECT, related_name="employee_deductions")
    amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(MONEY_ZERO)])
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    reason = models.CharField(max_length=500, blank=True)
    is_active = models.BooleanField(default=True)


class StatutoryRule(TenantBoundModel):
    class Jurisdiction(models.TextChoices):
        TANZANIA_MAINLAND = "tz_mainland", "Tanzania Mainland"
        ZANZIBAR = "zanzibar", "Zanzibar"

    class RuleType(models.TextChoices):
        PAYE = "paye", "PAYE"
        NSSF = "nssf", "NSSF"
        PSSSF = "psssf", "PSSSF"
        SDL = "sdl", "SDL"
        WCF = "wcf", "WCF"

    class Status(models.TextChoices):
        UNVERIFIED = "unverified", "Unverified"
        VERIFIED = "verified", "Verified"
        INACTIVE = "inactive", "Inactive"

    jurisdiction = models.CharField(max_length=24, choices=Jurisdiction.choices, default=Jurisdiction.TANZANIA_MAINLAND)
    rule_type = models.CharField(max_length=16, choices=RuleType.choices)
    name = models.CharField(max_length=160)
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    configuration = models.JSONField(default=dict)
    legal_source = models.CharField(max_length=500, blank=True)
    verification_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.UNVERIFIED)

    class Meta:
        ordering = ["jurisdiction", "rule_type", "-effective_from"]
        indexes = [
            models.Index(fields=["organization", "jurisdiction", "rule_type", "effective_from"], name="pay_statutory_lookup_idx"),
        ]


class PayrollPeriod(TenantBoundModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PROCESSING = "processing", "Processing"
        AWAITING_APPROVAL = "awaiting_approval", "Awaiting approval"
        APPROVED = "approved", "Approved"
        LOCKED = "locked", "Locked"
        REJECTED = "rejected", "Rejected"

    year = models.PositiveSmallIntegerField()
    month = models.PositiveSmallIntegerField()
    start_date = models.DateField()
    end_date = models.DateField()
    payment_date = models.DateField()
    jurisdiction = models.CharField(max_length=24, choices=StatutoryRule.Jurisdiction.choices, default=StatutoryRule.Jurisdiction.TANZANIA_MAINLAND)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.DRAFT)
    allow_self_approval = models.BooleanField(default=False)
    processed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="processed_payroll_periods")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization", "year", "month", "jurisdiction"], name="unique_payroll_period"),
            models.CheckConstraint(condition=models.Q(end_date__gte=models.F("start_date")), name="pay_period_range"),
        ]


class PayrollRun(TenantBoundModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        CALCULATED = "calculated", "Calculated"
        APPROVED = "approved", "Approved"
        LOCKED = "locked", "Locked"
        REJECTED = "rejected", "Rejected"

    period = models.ForeignKey(PayrollPeriod, on_delete=models.PROTECT, related_name="runs")
    employee = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, related_name="payroll_runs")
    salary = models.ForeignKey(EmployeeSalary, on_delete=models.PROTECT, related_name="payroll_runs")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DRAFT)
    basic_salary = models.DecimalField(max_digits=14, decimal_places=2, default=MONEY_ZERO)
    gross_salary = models.DecimalField(max_digits=14, decimal_places=2, default=MONEY_ZERO)
    taxable_income = models.DecimalField(max_digits=14, decimal_places=2, default=MONEY_ZERO)
    paye = models.DecimalField(max_digits=14, decimal_places=2, default=MONEY_ZERO)
    employee_pension = models.DecimalField(max_digits=14, decimal_places=2, default=MONEY_ZERO)
    employee_deductions = models.DecimalField(max_digits=14, decimal_places=2, default=MONEY_ZERO)
    employer_pension = models.DecimalField(max_digits=14, decimal_places=2, default=MONEY_ZERO)
    sdl = models.DecimalField(max_digits=14, decimal_places=2, default=MONEY_ZERO)
    wcf = models.DecimalField(max_digits=14, decimal_places=2, default=MONEY_ZERO)
    net_salary = models.DecimalField(max_digits=14, decimal_places=2, default=MONEY_ZERO)
    calculation_breakdown = models.JSONField(default=dict)
    calculated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization", "period", "employee"], name="unique_payroll_employee_period"),
        ]


class PayrollComponent(TenantBoundModel):
    class Category(models.TextChoices):
        EARNING = "earning", "Earning"
        EMPLOYEE_DEDUCTION = "employee_deduction", "Employee deduction"
        EMPLOYER_CONTRIBUTION = "employer_contribution", "Employer contribution"

    run = models.ForeignKey(PayrollRun, on_delete=models.CASCADE, related_name="components")
    code = models.CharField(max_length=80)
    name = models.CharField(max_length=160)
    category = models.CharField(max_length=24, choices=Category.choices)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    taxable = models.BooleanField(default=False)
    pensionable = models.BooleanField(default=False)
    source_type = models.CharField(max_length=80, blank=True)
    source_id = models.UUIDField(null=True, blank=True)
    metadata = models.JSONField(default=dict)


def payslip_path(instance, filename):
    suffix = PurePath(filename.replace("\\", "/")).suffix.lower() or ".pdf"
    return f"organizations/{instance.organization_id}/payroll/payslips/{instance.employee_id}/{uuid4().hex}{suffix}"


class Payslip(TenantBoundModel):
    run = models.OneToOneField(PayrollRun, on_delete=models.PROTECT, related_name="payslip")
    employee = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, related_name="payslips")
    pdf = models.FileField(storage=private_employee_storage, upload_to=payslip_path, blank=True, max_length=512)
    generated_at = models.DateTimeField(null=True, blank=True)


class EmployeeLoan(TenantBoundModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        ACTIVE = "active", "Active"
        COMPLETED = "completed", "Completed"
        REJECTED = "rejected", "Rejected"

    employee = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, related_name="payroll_loans")
    principal = models.DecimalField(max_digits=14, decimal_places=2)
    approved_amount = models.DecimalField(max_digits=14, decimal_places=2, default=MONEY_ZERO)
    monthly_repayment = models.DecimalField(max_digits=14, decimal_places=2)
    outstanding = models.DecimalField(max_digits=14, decimal_places=2)
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    reason = models.CharField(max_length=500)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="approved_payroll_loans")


class LoanRepayment(TenantBoundModel):
    loan = models.ForeignKey(EmployeeLoan, on_delete=models.PROTECT, related_name="repayments")
    payroll_run = models.ForeignKey(PayrollRun, on_delete=models.PROTECT, null=True, blank=True, related_name="loan_repayments")
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    effective_date = models.DateField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="payroll_loan_repayments")


class PayrollApproval(TenantBoundModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        CORRECTION = "correction", "Correction requested"

    period = models.ForeignKey(PayrollPeriod, on_delete=models.CASCADE, related_name="approvals")
    sequence = models.PositiveSmallIntegerField()
    role_code = models.SlugField(max_length=80)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="payroll_approval_actions")
    comments = models.TextField(max_length=2000, blank=True)
    acted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["period", "sequence"], name="unique_payroll_approval_sequence"),
        ]


class PayrollPayment(TenantBoundModel):
    class Status(models.TextChoices):
        PREPARED = "prepared", "Prepared"
        SUBMITTED = "submitted", "Submitted"
        PAID = "paid", "Paid"
        FAILED = "failed", "Failed"
        RECONCILED = "reconciled", "Reconciled"

    run = models.OneToOneField(PayrollRun, on_delete=models.PROTECT, related_name="payment")
    payment_reference = models.CharField(max_length=120, blank=True)
    bank_name = models.CharField(max_length=120, blank=True)
    bank_account = models.CharField(max_length=120, blank=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PREPARED)
    reconciled_at = models.DateTimeField(null=True, blank=True)
    reconciliation_reference = models.CharField(max_length=120, blank=True)


class PayrollAuditLog(TenantBoundModel):
    period = models.ForeignKey(PayrollPeriod, on_delete=models.PROTECT, related_name="payroll_audit_logs")
    run = models.ForeignKey(PayrollRun, on_delete=models.PROTECT, null=True, blank=True, related_name="payroll_audit_logs")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True)
    action = models.CharField(max_length=80)
    details = models.JSONField(default=dict)
