from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.attendance.models import AttendanceRecord
from apps.employees.models import Employee
from apps.leaves.models import LeaveRequest
from apps.payroll.models import (
    AllowanceType,
    DeductionType,
    EmployeeAllowance,
    EmployeeDeduction,
    EmployeeLoan,
    EmployeeSalary,
    LoanRepayment,
    PayrollApproval,
    PayrollAuditLog,
    PayrollComponent,
    PayrollPeriod,
    PayrollRun,
    PayrollPayment,
    Payslip,
    StatutoryRule,
)


TWOPLACES = Decimal("0.01")
ZERO = Decimal("0.00")


def money(value):
    return Decimal(value).quantize(TWOPLACES, rounding=ROUND_HALF_UP)


def effective_rule(organization, rule_type, jurisdiction, target_date):
    return (
        StatutoryRule.objects.filter(
            organization_id=organization.pk,
            rule_type=rule_type,
            jurisdiction=jurisdiction,
            status=StatutoryRule.Status.VERIFIED,
            effective_from__lte=target_date,
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=target_date))
        .order_by("-effective_from")
        .first()
    )


def require_verified_rule(organization, rule_type, jurisdiction, target_date):
    rule = effective_rule(organization, rule_type, jurisdiction, target_date)
    if rule is None:
        raise ValidationError(
            {
                "statutory_rules":
                f"No verified effective {rule_type.upper()} rule exists for {jurisdiction} on {target_date.isoformat()}."
            }
        )
    if not rule.legal_source or not rule.verification_date:
        raise ValidationError({"statutory_rules": f"{rule_type.upper()} rule is missing legal source or verification date."})
    return rule


def current_salary(employee, target_date):
    return (
        EmployeeSalary.objects.filter(
            organization_id=employee.organization_id,
            employee_id=employee.pk,
            effective_from__lte=target_date,
            is_active=True,
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=target_date))
        .order_by("-effective_from", "-created_at")
        .first()
    )


def calculate_paye(taxable_income, rule):
    if taxable_income < ZERO:
        taxable_income = ZERO
    brackets = rule.configuration.get("brackets")
    if not isinstance(brackets, list) or not brackets:
        raise ValidationError({"statutory_rules": "The verified PAYE rule has no tax brackets."})
    tax = ZERO
    remaining = money(taxable_income)
    previous_limit = ZERO
    for bracket in brackets:
        minimum = money(bracket.get("minimum", previous_limit))
        maximum_value = bracket.get("maximum")
        maximum = None if maximum_value in (None, "") else money(maximum_value)
        rate = Decimal(str(bracket.get("rate", "0")))
        lower = max(minimum, previous_limit)
        if remaining <= lower:
            break
        upper = remaining if maximum is None else min(remaining, maximum)
        if upper > lower:
            tax += (upper - lower) * rate
        previous_limit = maximum if maximum is not None else remaining
        if maximum is not None and remaining <= maximum:
            break
    return money(tax)


def pension_contributions(pensionable_basis, employee_rule, employer_rule):
    contributions = {"employee": ZERO, "employer": ZERO}
    for rule, key in ((employee_rule, "employee"), (employer_rule, "employer")):
        if rule is None:
            continue
        configuration = rule.configuration
        rate = Decimal(str(configuration.get("employee_rate" if key == "employee" else "employer_rate", "0")))
        limit = configuration.get("monthly_limit")
        basis = pensionable_basis
        if limit not in (None, ""):
            basis = min(basis, money(limit))
        contributions[key] = money(basis * rate)
    return contributions


def statutory_employer_contributions(gross_wage, employee_count, rule, rule_type):
    if rule is None:
        return ZERO
    configuration = rule.configuration
    threshold = configuration.get("minimum_employee_count")
    if threshold is not None and employee_count < int(threshold):
        return ZERO
    basis_name = configuration.get("basis", "gross_salary")
    basis = gross_wage
    if basis_name == "basic_salary":
        raise ValidationError({"statutory_rules": f"{rule_type.upper()} basis basic_salary is not passed to this helper."})
    rate = Decimal(str(configuration.get("rate", "0")))
    return money(basis * rate)


def approved_overtime(run):
    records = AttendanceRecord.objects.filter(
        organization_id=run.organization_id,
        employee_id=run.employee_id,
        attendance_date__gte=run.period.start_date,
        attendance_date__lte=run.period.end_date,
        overtime_minutes__gt=0,
        status__in=[AttendanceRecord.Status.PRESENT, AttendanceRecord.Status.LATE, AttendanceRecord.Status.REMOTE_WORK],
    )
    minutes = sum(records.values_list("overtime_minutes", flat=True))
    if minutes <= 0:
        return ZERO
    salary = run.basic_salary
    hourly = money(salary / Decimal("173"))
    return money(hourly * Decimal(minutes) / Decimal("60"))


def unpaid_leave_deduction(run):
    approved = LeaveRequest.objects.filter(
        organization_id=run.organization_id,
        employee_id=run.employee_id,
        status=LeaveRequest.Status.APPROVED,
        start_date__lte=run.period.end_date,
        end_date__gte=run.period.start_date,
        leave_type__is_paid=False,
    )
    overlapping_days = set()
    for leave in approved:
        for raw_day in leave.leave_dates:
            day = date.fromisoformat(raw_day)
            if run.period.start_date <= day <= run.period.end_date:
                overlapping_days.add((day, leave.half_day))
    if not overlapping_days:
        return ZERO
    full_days = sum(1 for _day, half_day in overlapping_days if not half_day)
    half_days = sum(1 for _day, half_day in overlapping_days if half_day)
    daily = money(run.basic_salary / Decimal("26"))
    return money(daily * (Decimal(full_days) + Decimal(half_days) * Decimal("0.5")))


def absence_deduction(run):
    absent_days = AttendanceRecord.objects.filter(
        organization_id=run.organization_id,
        employee_id=run.employee_id,
        attendance_date__gte=run.period.start_date,
        attendance_date__lte=run.period.end_date,
        status=AttendanceRecord.Status.ABSENT,
        clock_in_at__isnull=True,
    ).count()
    if not absent_days:
        return ZERO
    return money(run.basic_salary / Decimal("26") * Decimal(absent_days))


@transaction.atomic
def process_payroll_period(period, actor):
    if period.status in {PayrollPeriod.Status.LOCKED, PayrollPeriod.Status.APPROVED}:
        raise ValidationError({"status": "An approved or locked payroll period cannot be recalculated."})
    period.status = PayrollPeriod.Status.PROCESSING
    period.processed_by = actor
    period.save(update_fields=["status", "processed_by", "updated_at"])
    organization = period.organization
    employees = (
        Employee.objects.filter(
            organization_id=organization.pk,
            status__in=[Employee.Status.ACTIVE, Employee.Status.ON_LEAVE],
        )
        .select_related("department", "position")
        .order_by("last_name", "first_name")
    )
    employee_count = employees.count()
    processed = 0
    for employee in employees:
        salary = current_salary(employee, period.start_date)
        if salary is None:
            continue
        run, _created = PayrollRun.objects.select_for_update().get_or_create(
            organization=organization,
            period=period,
            employee=employee,
            defaults={
                "salary": salary,
                "basic_salary": salary.basic_salary,
            },
        )
        if run.status in {PayrollRun.Status.APPROVED, PayrollRun.Status.LOCKED}:
            continue
        run.components.all().delete()
        run.salary = salary
        run.basic_salary = money(salary.basic_salary)
        gross = run.basic_salary
        taxable_income = run.basic_salary
        pensionable_basis = run.basic_salary

        PayrollComponent.objects.create(
            organization=organization,
            run=run,
            code="basic_salary",
            name="Basic salary",
            category=PayrollComponent.Category.EARNING,
            amount=run.basic_salary,
            taxable=True,
            pensionable=True,
        )

        for employee_allowance in (
            EmployeeAllowance.objects.filter(
                organization_id=organization.pk,
                employee_id=employee.pk,
                effective_from__lte=period.end_date,
                is_active=True,
            )
            .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=period.start_date))
            .select_related("allowance_type")
            .order_by("allowance_type__name")
        ):
            allowance = employee_allowance.allowance_type
            if allowance.calculation == AllowanceType.Calculation.FIXED:
                amount = employee_allowance.fixed_override if employee_allowance.fixed_override is not None else allowance.fixed_amount
            else:
                percentage = (
                    employee_allowance.percentage_override
                    if employee_allowance.percentage_override is not None
                    else allowance.percentage
                )
                amount = money(run.basic_salary * percentage / Decimal("100"))
            amount = money(amount)
            gross += amount
            if allowance.taxable:
                taxable_income += amount
            if allowance.pensionable:
                pensionable_basis += amount
            PayrollComponent.objects.create(
                organization=organization,
                run=run,
                code=allowance.code,
                name=allowance.name,
                category=PayrollComponent.Category.EARNING,
                amount=amount,
                taxable=allowance.taxable,
                pensionable=allowance.pensionable,
                source_type="AllowanceType",
                source_id=allowance.pk,
            )

        overtime = approved_overtime(run)
        if overtime:
            gross += overtime
            taxable_income += overtime
            PayrollComponent.objects.create(
                organization=organization,
                run=run,
                code="overtime",
                name="Approved overtime",
                category=PayrollComponent.Category.EARNING,
                amount=overtime,
                taxable=True,
                pensionable=False,
            )

        unpaid_leave = unpaid_leave_deduction(run)
        absence = absence_deduction(run)
        nonapproved_leave = unpaid_leave + absence
        if unpaid_leave:
            PayrollComponent.objects.create(
                organization=organization,
                run=run,
                code="unpaid_leave",
                name="Unpaid leave",
                category=PayrollComponent.Category.EMPLOYEE_DEDUCTION,
                amount=unpaid_leave,
            )
        if absence:
            PayrollComponent.objects.create(
                organization=organization,
                run=run,
                code="absence",
                name="Absence adjustment",
                category=PayrollComponent.Category.EMPLOYEE_DEDUCTION,
                amount=absence,
            )

        nssf = effective_rule(
            organization,
            StatutoryRule.RuleType.NSSF,
            period.jurisdiction,
            period.start_date,
        )
        psssf = effective_rule(
            organization,
            StatutoryRule.RuleType.PSSSF,
            period.jurisdiction,
            period.start_date,
        )
        pension_scheme = nssf if nssf else psssf
        pension = pension_contributions(pensionable_basis, pension_scheme, pension_scheme)
        employee_pension = pension["employee"]
        employer_pension = pension["employer"]

        paye_rule = require_verified_rule(
            organization,
            StatutoryRule.RuleType.PAYE,
            period.jurisdiction,
            period.start_date,
        )
        paye = calculate_paye(taxable_income - employee_pension, paye_rule)

        loan_deductions = ZERO
        active_loans = EmployeeLoan.objects.filter(
            organization_id=organization.pk,
            employee_id=employee.pk,
            status__in=[EmployeeLoan.Status.APPROVED, EmployeeLoan.Status.ACTIVE],
            start_date__lte=period.end_date,
        )
        for loan in active_loans:
            amount = min(loan.monthly_repayment, loan.outstanding)
            loan_deductions += money(amount)
        loan_deductions = min(loan_deductions, gross * Decimal("0.40"))

        other_deductions = ZERO
        for deduction in (
            EmployeeDeduction.objects.filter(
                organization_id=organization.pk,
                employee_id=employee.pk,
                effective_from__lte=period.end_date,
                is_active=True,
            )
            .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=period.start_date))
            .select_related("deduction_type")
            .order_by("deduction_type__name")
        ):
            if deduction.deduction_type.kind in {
                DeductionType.Kind.PAYE,
                DeductionType.Kind.PENSION_EMPLOYEE,
                DeductionType.Kind.PENSION_EMPLOYER,
                DeductionType.Kind.SDL_EMPLOYER,
                DeductionType.Kind.WCF_EMPLOYER,
            }:
                continue
            other_deductions += money(deduction.amount)
            PayrollComponent.objects.create(
                organization=organization,
                run=run,
                code=deduction.deduction_type.code,
                name=deduction.deduction_type.name,
                category=PayrollComponent.Category.EMPLOYEE_DEDUCTION,
                amount=money(deduction.amount),
                source_type="DeductionType",
                source_id=deduction.deduction_type.pk,
            )

        sdl_rule = effective_rule(
            organization,
            StatutoryRule.RuleType.SDL,
            period.jurisdiction,
            period.start_date,
        )
        wcf_rule = effective_rule(
            organization,
            StatutoryRule.RuleType.WCF,
            period.jurisdiction,
            period.start_date,
        )
        sdl = (
            statutory_employer_contributions(gross, employee_count, sdl_rule, "sdl")
            if sdl_rule and sdl_rule.status == StatutoryRule.Status.VERIFIED
            else ZERO
        )
        wcf = (
            statutory_employer_contributions(gross, employee_count, wcf_rule, "wcf")
            if wcf_rule and wcf_rule.status == StatutoryRule.Status.VERIFIED
            else ZERO
        )
        if loan_deductions:
            PayrollComponent.objects.create(
                organization=organization,
                run=run,
                code="loan_repayment",
                name="Loan repayment",
                category=PayrollComponent.Category.EMPLOYEE_DEDUCTION,
                amount=loan_deductions,
            )
        if employee_pension:
            PayrollComponent.objects.create(
                organization=organization,
                run=run,
                code="pension_employee",
                name="Employee pension",
                category=PayrollComponent.Category.EMPLOYEE_DEDUCTION,
                amount=employee_pension,
            )
        if paye:
            PayrollComponent.objects.create(
                organization=organization,
                run=run,
                code="paye",
                name="PAYE",
                category=PayrollComponent.Category.EMPLOYEE_DEDUCTION,
                amount=paye,
            )
        if employer_pension:
            PayrollComponent.objects.create(
                organization=organization,
                run=run,
                code="pension_employer",
                name="Employer pension",
                category=PayrollComponent.Category.EMPLOYER_CONTRIBUTION,
                amount=employer_pension,
            )
        if sdl:
            PayrollComponent.objects.create(
                organization=organization,
                run=run,
                code="sdl",
                name="SDL employer contribution",
                category=PayrollComponent.Category.EMPLOYER_CONTRIBUTION,
                amount=sdl,
            )
        if wcf:
            PayrollComponent.objects.create(
                organization=organization,
                run=run,
                code="wcf",
                name="WCF employer contribution",
                category=PayrollComponent.Category.EMPLOYER_CONTRIBUTION,
                amount=wcf,
            )

        employee_deductions = money(paye + employee_pension + loan_deductions + other_deductions + nonapproved_leave)
        net_salary = money(gross - employee_deductions)
        run.gross_salary = money(gross)
        run.taxable_income = money(taxable_income)
        run.paye = paye
        run.employee_pension = employee_pension
        run.employee_deductions = employee_deductions
        run.employer_pension = employer_pension
        run.sdl = sdl
        run.wcf = wcf
        run.net_salary = net_salary
        run.status = PayrollRun.Status.CALCULATED
        run.calculated_at = timezone.now()
        run.calculation_breakdown = {
            "basic_salary": str(run.basic_salary),
            "taxable_income": str(run.taxable_income),
            "gross_salary": str(run.gross_salary),
            "paye": str(paye),
            "employee_pension": str(employee_pension),
            "employer_pension": str(employer_pension),
            "sdl": str(sdl),
            "wcf": str(wcf),
            "loan_repayment": str(loan_deductions),
            "other_deductions": str(other_deductions),
            "unpaid_leave": str(unpaid_leave),
            "absence": str(absence),
            "overtime": str(overtime),
            "net_salary": str(net_salary),
        }
        run.save()
        PayrollPayment.objects.get_or_create(
            organization=organization,
            run=run,
            defaults={
                "payment_reference": f"{period.year}{period.month:02d}-{run.employee.employee_number}",
                "bank_name": salary.bank_name,
                "bank_account": salary.bank_account,
                "amount": net_salary,
            },
        )
        processed += 1
    period.status = PayrollPeriod.Status.AWAITING_APPROVAL
    period.save(update_fields=["status", "updated_at"])
    return processed


def generate_simple_payslip_pdf(run):
    def escape(value):
        return str(value).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    lines = [
        f"{run.organization.name}",
        f"PAYSLIP - {run.period.start_date.isoformat()} to {run.period.end_date.isoformat()}",
        f"Employee: {run.employee.first_name} {run.employee.last_name}",
        f"Employee number: {run.employee.employee_number}",
        f"Basic salary: {run.basic_salary}",
        "Components:",
    ]
    for component in run.components.order_by("category", "name"):
        lines.append(f"{component.name}: {component.amount} ({component.category})")
    lines.extend([
        f"Gross salary: {run.gross_salary}",
        f"PAYE: {run.paye}",
        f"Employee pension: {run.employee_pension}",
        f"Other deductions: {run.employee_deductions}",
        f"Employer pension: {run.employer_pension}",
        f"SDL: {run.sdl}",
        f"WCF: {run.wcf}",
        f"Net salary: {run.net_salary}",
        f"Payment date: {run.period.payment_date.isoformat()}",
    ])
    content = "BT\n/F1 10 Tf\n50 790 Td\n"
    for index, line in enumerate(lines):
        content += ("T* " if index else "") + f"({escape(line)}) Tj\n"
    content += "ET\n"
    stream = content.encode("latin-1", "replace")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{number} 0 obj\n".encode("ascii"))
        pdf.extend(obj)
        pdf.extend(b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii")
    )
    return bytes(pdf)
