import csv
import io
import json
import re
import zipfile
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from xml.sax.saxutils import escape

from django.db.models import Avg, Count, F, OuterRef, Q, Subquery, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from apps.attendance.models import AttendanceCorrectionRequest, AttendanceRecord
from apps.audit.services import record_audit_event
from apps.core.permissions import has_organization_permission
from apps.departments.models import Branch, Department, Position
from apps.employees.models import Employee, EmployeeHistory
from apps.ess.models import ESSRequestEvent, GeneralHRRequest, HRAnnouncement, HRDocumentRequest, ProfileChangeRequest
from apps.leaves.models import LeaveBalanceEntry, LeaveRequest, LeaveType
from apps.organizations.models import OrganizationSettings
from apps.payroll.models import PayrollComponent, PayrollPeriod, PayrollRun
from apps.performance.models import Assessment, DevelopmentRecommendation, KPI, Objective, PerformanceCycle, PerformanceImprovementPlan
from apps.recruitment.models import Application, Interview, JobOffer, JobRequisition, Vacancy
from apps.training.models import TrainingCourse, TrainingEnrollment


REPORT_CATEGORIES = {
    "workforce": "Workforce reports",
    "employees": "Employee reports",
    "attendance": "Attendance reports",
    "leave": "Leave reports",
    "payroll": "Payroll reports",
    "recruitment": "Recruitment reports",
    "performance": "Performance reports",
    "training": "Training reports",
    "organization": "Organization reports",
    "ess": "ESS and HR request reports",
}
CATEGORY_PERMISSION = {
    "workforce": "reports.view_workforce", "employees": "reports.view_employee_details",
    "attendance": "reports.view_attendance", "leave": "reports.view_leave",
    "payroll": "reports.view_payroll", "recruitment": "reports.view_recruitment",
    "performance": "reports.view_performance", "training": "reports.view_training",
    "organization": "reports.view_workforce", "ess": "reports.view_workforce",
}
EXIT_STATUSES = [Employee.Status.TERMINATED, Employee.Status.RESIGNED, Employee.Status.RETIRED]
PRESENT_STATUSES = [AttendanceRecord.Status.PRESENT, AttendanceRecord.Status.LATE, AttendanceRecord.Status.HALF_DAY, AttendanceRecord.Status.REMOTE_WORK]
SKIPPED_ATTENDANCE_STATUSES = [AttendanceRecord.Status.ON_LEAVE, AttendanceRecord.Status.HOLIDAY, AttendanceRecord.Status.WEEKEND]
MAX_RANGE_DAYS = 366 * 5
PAGE_SIZE = 100
MAX_EXPORT_ROWS = 10000


def has_report_permission(membership, category):
    code = CATEGORY_PERMISSION.get(category)
    return bool(code and has_organization_permission(membership, code))


def require_category(request, category):
    if category not in REPORT_CATEGORIES:
        raise NotFound(f"Report category '{category}' not found.")
    if not has_report_permission(request.membership, category):
        raise PermissionDenied("You do not have access to this report category.")


def employee_queryset(organization, membership, user, filters=None):
    filters = filters or {}
    queryset = Employee.objects.filter(organization=organization).select_related("department", "branch", "position", "manager")
    role_codes = set(membership.roles.values_list("code", flat=True))
    has_all_workforce = has_organization_permission(membership, "reports.view_workforce.all")
    if "department_manager" in role_codes and not has_all_workforce:
        manager = Employee.objects.filter(organization=organization, user=user).first()
        if manager:
            queryset = queryset.filter(Q(pk=manager.pk) | Q(manager_id=manager.pk))
        else:
            queryset = queryset.none()
    if filters.get("department"):
        queryset = queryset.filter(department_id=filters["department"])
    if filters.get("branch"):
        queryset = queryset.filter(branch_id=filters["branch"])
    if filters.get("position"):
        queryset = queryset.filter(position_id=filters["position"])
    if filters.get("employee"):
        queryset = queryset.filter(pk=filters["employee"])
    if filters.get("manager"):
        queryset = queryset.filter(manager_id=filters["manager"])
    if filters.get("employment_status"):
        queryset = queryset.filter(status=filters["employment_status"])
    if filters.get("employment_type"):
        queryset = queryset.filter(employment_type=filters["employment_type"])
    return queryset


def _valid_uuid(value, model, organization, name):
    if not value:
        return None
    try:
        identifier = str(value)
        row = model.objects.filter(pk=identifier, organization=organization).first()
    except (ValueError, TypeError):
        row = None
    if row is None:
        raise ValidationError({name: "Choose a valid record in this organization."})
    return str(row.pk)


def parse_filters(request):
    params = request.query_params
    today = timezone.localdate()
    first_of_month = today.replace(day=1)
    raw_start = params.get("from") or params.get("start_date") or first_of_month.isoformat()
    raw_end = params.get("to") or params.get("end_date") or today.isoformat()
    try:
        start = date.fromisoformat(raw_start)
        end = date.fromisoformat(raw_end)
    except (TypeError, ValueError) as exc:
        raise ValidationError({"date_range": "Use ISO dates in from/to (YYYY-MM-DD)."}) from exc
    if end < start:
        raise ValidationError({"to": "The end date must be on or after the start date."})
    if end > today:
        raise ValidationError({"to": "Future report dates are not supported."})
    if (end - start).days > MAX_RANGE_DAYS:
        raise ValidationError({"date_range": "Choose a range no longer than five years."})
    organization = request.organization
    filters = {
        "from": start, "to": end,
        "department": _valid_uuid(params.get("department"), Department, organization, "department"),
        "branch": _valid_uuid(params.get("branch"), Branch, organization, "branch"),
        "position": _valid_uuid(params.get("position"), Position, organization, "position"),
        "employee": _valid_uuid(params.get("employee"), Employee, organization, "employee"),
        "manager": _valid_uuid(params.get("manager"), Employee, organization, "manager"),
        "period": _valid_uuid(params.get("period"), PayrollPeriod, organization, "period"),
        "leave_type": _valid_uuid(params.get("leave_type"), LeaveType, organization, "leave_type"),
        "vacancy": _valid_uuid(params.get("vacancy"), Vacancy, organization, "vacancy"),
        "cycle": _valid_uuid(params.get("cycle"), PerformanceCycle, organization, "cycle"),
        "training_category": (params.get("training_category") or "").strip()[:80],
    }
    status_value = params.get("employment_status")
    if status_value:
        if status_value not in Employee.Status.values:
            raise ValidationError({"employment_status": "Choose a supported employment status."})
        filters["employment_status"] = status_value
    employment_type = params.get("employment_type")
    if employment_type:
        if employment_type not in Employee.EmploymentType.values:
            raise ValidationError({"employment_type": "Choose a supported employment type."})
        filters["employment_type"] = employment_type
    return filters


def _period(start, end):
    today = timezone.localdate()
    return {"from": start.isoformat(), "to": end.isoformat(), "is_complete": end < today, "timezone": timezone.get_current_timezone_name()}


def _scoped_employees(request, filters):
    return employee_queryset(request.organization, request.membership, request.user, filters)


def _monthly(queryset, field, date_field, filters=None):
    rows = queryset.filter(**{f"{date_field}__gte": filters["from"], f"{date_field}__lte": filters["to"]}).annotate(month=TruncMonth(date_field)).values("month").annotate(count=Count("pk")).order_by("month")
    return [{"period": row["month"].date().isoformat() if hasattr(row["month"], "date") else row["month"].isoformat(), "count": row["count"]} for row in rows]


def _dist(queryset, field, label="label"):
    return [{label: row[field] or "Unassigned", "count": row["count"]} for row in queryset.values(field).annotate(count=Count("pk")).order_by(field)[:100]]


def _headcount_at(organization, employees, as_of):
    last_status = EmployeeHistory.objects.filter(
        organization=organization, employee_id=OuterRef("pk"),
        event_type=EmployeeHistory.EventType.STATUS_CHANGE, effective_date__lte=as_of,
    ).order_by("-effective_date", "-created_at").values("changes__to")[:1]
    return employees.annotate(status_at=Subquery(last_status)).filter(hire_date__lte=as_of).exclude(
        Q(status_at__in=EXIT_STATUSES) | Q(status_at__isnull=True, status__in=EXIT_STATUSES)
    ).count()


def _workforce(request, filters, employees):
    organization, start, end = request.organization, filters["from"], filters["to"]
    current = {row["status"]: row["count"] for row in employees.values("status").annotate(count=Count("pk"))}
    hires = employees.filter(hire_date__gte=start, hire_date__lte=end)
    history = EmployeeHistory.objects.filter(
        organization=organization, employee__in=employees,
        event_type=EmployeeHistory.EventType.STATUS_CHANGE,
        effective_date__gte=start, effective_date__lte=end,
        changes__to__in=EXIT_STATUSES,
    )
    exits = history.values("employee_id").distinct().count()
    hire_total = hires.count()
    opening = _headcount_at(organization, employees, start - timedelta(days=1))
    closing = _headcount_at(organization, employees, end)
    average = (opening + closing) / 2 if opening or closing else 0
    turnover = round(exits * 100 / average, 2) if average else None
    growth = round((closing - opening) * 100 / opening, 2) if opening else None
    metrics = {
        "total_employees": employees.count(), "active_employees": current.get(Employee.Status.ACTIVE, 0),
        "inactive_employees": current.get(Employee.Status.INACTIVE, 0) + current.get(Employee.Status.SUSPENDED, 0),
        "employees_on_leave": current.get(Employee.Status.ON_LEAVE, 0),
        "new_hires": hire_total, "resignations": history.filter(changes__to=Employee.Status.RESIGNED).values("employee_id").distinct().count(),
        "terminations": history.filter(changes__to=Employee.Status.TERMINATED).values("employee_id").distinct().count(),
        "retirements": history.filter(changes__to=Employee.Status.RETIRED).values("employee_id").distinct().count(),
        "exits": exits, "opening_headcount": opening, "closing_headcount": closing,
        "workforce_growth_percent": growth, "turnover_rate_percent": turnover,
    }
    status_rows = _dist(employees, "status")
    distributions = {
        "department": _dist(employees, "department__name"),
        "branch": _dist(employees, "branch__name"),
        "position": _dist(employees, "position__title"),
        "employment_type": _dist(employees, "employment_type"),
        "status": status_rows,
    }
    if has_organization_permission(request.membership, "reports.view_sensitive_demographics"):
        distributions["gender"] = _dist(employees.exclude(gender=""), "gender")
    hires_by_month = _monthly(hires, "hire_date", "hire_date", filters)
    exits_by_month = [{"period": row["month"].date().isoformat(), "count": row["count"]} for row in history.annotate(month=TruncMonth("effective_date")).values("month").annotate(count=Count("employee_id", distinct=True)).order_by("month")]
    exit_map = {row["period"]: row["count"] for row in exits_by_month}
    series = [{**row, "hires": row["count"], "exits": exit_map.get(row["period"], 0)} for row in hires_by_month]
    return metrics, distributions, series, []


def _attendance(request, filters, employees):
    records = AttendanceRecord.objects.filter(
        organization=request.organization, employee__in=employees,
        attendance_date__gte=filters["from"], attendance_date__lte=filters["to"],
    )
    eligible = records.exclude(status__in=SKIPPED_ATTENDANCE_STATUSES)
    scheduled_count = eligible.count()
    present = eligible.filter(clock_in_at__isnull=False).count()
    absent = eligible.filter(status=AttendanceRecord.Status.ABSENT).count()
    late = eligible.filter(late_minutes__gt=0).count()
    overtime = eligible.aggregate(total=Sum("overtime_minutes"))["total"] or 0
    rate = round(present * 100 / scheduled_count, 2) if scheduled_count else None
    absenteeism = round(absent * 100 / scheduled_count, 2) if scheduled_count else None
    monthly = records.annotate(month=TruncMonth("attendance_date")).values("month").annotate(
        records=Count("pk"), present=Count("pk", filter=Q(clock_in_at__isnull=False)),
        absent=Count("pk", filter=Q(status=AttendanceRecord.Status.ABSENT)),
        late=Count("pk", filter=Q(late_minutes__gt=0)), overtime=Sum("overtime_minutes"),
    ).order_by("month")
    series = [{"period": row["month"].date().isoformat(), "records": row["records"], "present": row["present"], "absent": row["absent"], "late": row["late"], "overtime_minutes": row["overtime"] or 0} for row in monthly]
    department = list(eligible.values("employee__department__name").annotate(
        records=Count("pk"), present=Count("pk", filter=Q(clock_in_at__isnull=False)),
        absent=Count("pk", filter=Q(status=AttendanceRecord.Status.ABSENT)),
    ).order_by("employee__department__name"))
    rows = [{"department": row["employee__department__name"] or "Unassigned", "records": row["records"], "present": row["present"], "absent": row["absent"], "attendance_rate_percent": round(row["present"] * 100 / row["records"], 2) if row["records"] else None} for row in department]
    return {"attendance_rate_percent": rate, "absenteeism_rate_percent": absenteeism, "scheduled_attendance_records": scheduled_count, "present_records": present, "unscheduled_absence_records": absent, "late_arrivals": late, "overtime_minutes": overtime}, rows, series, ["Absenteeism uses persisted attendance records marked absent divided by persisted scheduled records. Missing clock records that are not marked absent are not inferred."]


def _leave(request, filters, employees):
    requests = LeaveRequest.objects.filter(organization=request.organization, employee__in=employees, start_date__lte=filters["to"], end_date__gte=filters["from"])
    if filters.get("leave_type"):
        requests = requests.filter(leave_type_id=filters["leave_type"])
    approved = requests.filter(status=LeaveRequest.Status.APPROVED)
    decisions = requests.filter(status__in=[LeaveRequest.Status.APPROVED, LeaveRequest.Status.REJECTED])
    approved_days = approved.aggregate(total=Sum("total_days"))["total"] or Decimal("0")
    pending = requests.filter(status__in=[LeaveRequest.Status.PENDING, LeaveRequest.Status.CLARIFICATION]).count()
    usage = LeaveBalanceEntry.objects.filter(organization=request.organization, employee__in=employees, effective_date__gte=filters["from"], effective_date__lte=filters["to"], entry_type=LeaveBalanceEntry.EntryType.USAGE).aggregate(total=Sum("amount"))["total"] or Decimal("0")
    credit_entries = LeaveBalanceEntry.objects.filter(organization=request.organization, employee__in=employees, effective_date__gte=filters["from"], effective_date__lte=filters["to"], entry_type__in=[LeaveBalanceEntry.EntryType.ALLOCATION, LeaveBalanceEntry.EntryType.ACCRUAL, LeaveBalanceEntry.EntryType.CARRY_FORWARD]).aggregate(total=Sum("amount"))["total"] or Decimal("0")
    utilization = round(float((-usage) * 100 / credit_entries), 2) if credit_entries else None
    approved_count, rejected_count = approved.count(), requests.filter(status=LeaveRequest.Status.REJECTED).count()
    decision_count = decisions.count()
    approval_rate = round(approved_count * 100 / decision_count, 2) if decision_count else None
    monthly = requests.annotate(month=TruncMonth("start_date")).values("month").annotate(
        requests=Count("pk"), approved=Count("pk", filter=Q(status=LeaveRequest.Status.APPROVED)),
        rejected=Count("pk", filter=Q(status=LeaveRequest.Status.REJECTED)), days=Sum("total_days", filter=Q(status=LeaveRequest.Status.APPROVED)),
    ).order_by("month")
    series = [{"period": row["month"].date().isoformat(), "requests": row["requests"], "approved": row["approved"], "rejected": row["rejected"], "approved_days": str(row["days"] or 0)} for row in monthly]
    dept = requests.values("employee__department__name").annotate(requests=Count("pk"), approved_days=Sum("total_days", filter=Q(status=LeaveRequest.Status.APPROVED))).order_by("employee__department__name")
    distribution = [{"department": row["employee__department__name"] or "Unassigned", "requests": row["requests"], "approved_days": str(row["approved_days"] or 0)} for row in dept]
    types = list(requests.values("leave_type__name", "status").annotate(count=Count("pk"), days=Sum("total_days")).order_by("leave_type__name", "status"))
    return {"requests": requests.count(), "pending_requests": pending, "approved_requests": approved_count, "rejected_requests": rejected_count, "approved_days": str(approved_days), "approval_rate_percent": approval_rate, "rejection_rate_percent": round(rejected_count * 100 / decision_count, 2) if decision_count else None, "leave_utilization_percent": utilization}, distribution + [{"leave_type": row["leave_type__name"], "status": row["status"], "requests": row["count"], "days": str(row["days"] or 0)} for row in types], series, ["Leave utilization is recorded usage ledger days divided by credited allocation/accrual/carry-forward ledger entries in the selected dates. It is null when no credits were recorded in the range."]


def _payroll(request, filters, employees):
    runs = PayrollRun.objects.filter(
        organization=request.organization, employee__in=employees,
        period__start_date__gte=filters["from"], period__end_date__lte=filters["to"],
        status__in=[PayrollRun.Status.APPROVED, PayrollRun.Status.LOCKED],
        period__status__in=[PayrollPeriod.Status.APPROVED, PayrollPeriod.Status.LOCKED],
    ).select_related("period", "employee__department")
    if filters.get("period"):
        runs = runs.filter(period_id=filters["period"])
    totals = runs.aggregate(gross=Sum("gross_salary"), net=Sum("net_salary"), paye=Sum("paye"), pension=Sum("employee_pension"), employee_deductions=Sum("employee_deductions"), employer_pension=Sum("employer_pension"), sdl=Sum("sdl"), wcf=Sum("wcf"))
    employer = (totals["employer_pension"] or Decimal("0")) + (totals["sdl"] or Decimal("0")) + (totals["wcf"] or Decimal("0"))
    other_deductions = (totals["employee_deductions"] or Decimal("0")) - (totals["paye"] or Decimal("0")) - (totals["pension"] or Decimal("0"))
    earning_components = PayrollComponent.objects.filter(organization=request.organization, run__in=runs, category=PayrollComponent.Category.EARNING, source_type="AllowanceType").aggregate(total=Sum("amount"))["total"] or Decimal("0")
    by_period = list(runs.values("period__year", "period__month").annotate(gross=Sum("gross_salary"), net=Sum("net_salary"), employer=Sum(F("employer_pension") + F("sdl") + F("wcf"))).order_by("period__year", "period__month"))
    series = [{"period": f"{row['period__year']:04d}-{row['period__month']:02d}", "gross": str(row["gross"] or 0), "net": str(row["net"] or 0), "employer_contributions": str(row["employer"] or 0)} for row in by_period]
    dept = list(runs.values("employee__department__name").annotate(employees=Count("employee_id", distinct=True), gross=Sum("gross_salary"), net=Sum("net_salary")).order_by("employee__department__name"))
    rows = [{"department": row["employee__department__name"] or "Unassigned", "employees": row["employees"], "gross": str(row["gross"] or 0), "net": str(row["net"] or 0)} for row in dept]
    return {"finalized_runs": runs.count(), "gross_payroll": str(totals["gross"] or 0), "net_payroll": str(totals["net"] or 0), "employer_contributions": str(employer), "statutory_deductions": str((totals["paye"] or 0) + (totals["pension"] or 0)), "paye": str(totals["paye"] or 0), "employee_pension": str(totals["pension"] or 0), "allowance_components": str(earning_components), "other_deductions": str(other_deductions)}, rows, series, ["Only runs and periods with approved or locked status are included. Gross payroll includes basic salary and other earnings; allowance components include only components explicitly sourced from an allowance type."]


def _recruitment(request, filters, employees):
    organization, start, end = request.organization, filters["from"], filters["to"]
    vacancies = Vacancy.objects.filter(organization=organization)
    applications = Application.objects.filter(organization=organization, applied_at__date__gte=start, applied_at__date__lte=end)
    if filters.get("department"):
        vacancies = vacancies.filter(department_id=filters["department"])
        applications = applications.filter(vacancy__department_id=filters["department"])
    if filters.get("vacancy"):
        applications = applications.filter(vacancy_id=filters["vacancy"])
        vacancies = vacancies.filter(pk=filters["vacancy"])
    if not has_organization_permission(request.membership, "reports.view_recruitment.all"):
        # Department managers can only see vacancies in departments represented by their authorized reports.
        if "department_manager" in set(request.membership.roles.values_list("code", flat=True)):
            department_ids = employees.exclude(department_id__isnull=True).values_list("department_id", flat=True).distinct()
            vacancies = vacancies.filter(department_id__in=department_ids)
            applications = applications.filter(vacancy__department_id__in=department_ids)
    interviews = Interview.objects.filter(organization=organization, scheduled_at__date__gte=start, scheduled_at__date__lte=end, application__in=applications)
    offers = JobOffer.objects.filter(organization=organization, application__in=applications)
    status_counts = list(applications.values("status").annotate(count=Count("pk")).order_by("status"))
    accepted = list(offers.filter(status=JobOffer.Status.ACCEPTED, accepted_at__date__gte=start, accepted_at__date__lte=end, application__vacancy__published_at__isnull=False).values_list("accepted_at", "application__vacancy__published_at"))
    days = [(accepted_at.date() - opened_at.date()).days for accepted_at, opened_at in accepted if accepted_at and opened_at]
    avg_time = round(sum(days) / len(days), 1) if days else None
    open_vacancies = vacancies.filter(status=Vacancy.Status.PUBLISHED).count()
    applications_count = applications.count()
    interviewed = interviews.filter(status=Interview.Status.COMPLETED).count()
    offers_issued = offers.filter(status__in=[JobOffer.Status.ISSUED, JobOffer.Status.ACCEPTED], created_at__date__gte=start, created_at__date__lte=end).count()
    hires = applications.filter(status=Application.Status.HIRED).count() + offers.filter(status=JobOffer.Status.ACCEPTED, employee__isnull=False).count()
    by_vacancy = list(applications.values("vacancy__title", "vacancy__department__name").annotate(applications=Count("pk")).order_by("vacancy__title")[:100])
    rows = [{"vacancy": row["vacancy__title"], "department": row["vacancy__department__name"], "applications": row["applications"]} for row in by_vacancy]
    trend = list(applications.annotate(month=TruncMonth("applied_at")).values("month").annotate(applications=Count("pk")).order_by("month"))
    series = [{"period": row["month"].date().isoformat(), "applications": row["applications"]} for row in trend]
    return {"open_vacancies": open_vacancies, "applications_received": applications_count, "shortlisted": applications.filter(status=Application.Status.SHORTLISTED).count(), "interviews_completed": interviewed, "offers_issued": offers_issued, "hires": hires, "average_time_to_hire_days": avg_time, "application_to_hire_percent": round(hires * 100 / applications_count, 2) if applications_count else None, "status_distribution": status_counts}, rows, series, ["Time to hire is accepted offer date minus vacancy publication date. Only accepted offers linked to a published vacancy with both timestamps are included."]


def _performance(request, filters, employees):
    cycles = PerformanceCycle.objects.filter(organization=request.organization, starts_on__lte=filters["to"], ends_on__gte=filters["from"])
    if filters.get("cycle"):
        cycles = cycles.filter(pk=filters["cycle"])
    if filters.get("department"):
        cycles = cycles.filter(Q(applicable_departments__isnull=True) | Q(applicable_departments__id=filters["department"])).distinct()
    assessments = Assessment.objects.filter(organization=request.organization, employee__in=employees, cycle__in=cycles)
    total = assessments.count()
    completed = assessments.filter(status=Assessment.Status.COMPLETED).count()
    completed_assessments = assessments.filter(status=Assessment.Status.COMPLETED, overall_rating__isnull=False)
    can_view_ratings = has_organization_permission(request.membership, "reports.view_performance.ratings")
    average_rating = completed_assessments.aggregate(value=Avg("overall_rating"))["value"] if can_view_ratings else None
    objectives = Objective.objects.filter(organization=request.organization, employee__in=employees, cycle__in=cycles).exclude(status=Objective.Status.CANCELLED)
    objective_total = objectives.count()
    objective_done = objectives.filter(status=Objective.Status.COMPLETED).count()
    kpis = KPI.objects.filter(organization=request.organization, objective__in=objectives, achievement__isnull=False)
    kpi_average = kpis.aggregate(value=Avg("achievement"))["value"]
    pips = PerformanceImprovementPlan.objects.filter(organization=request.organization, employee__in=employees, status__in=["pending_approval", "active", "under_review", "extended"])
    by_dept_query = completed_assessments.values("employee__department__name").annotate(reviews=Count("pk"))
    if can_view_ratings:
        by_dept_query = by_dept_query.annotate(average_rating=Avg("overall_rating"))
    by_dept = list(by_dept_query.order_by("employee__department__name"))
    rows = [{"department": row["employee__department__name"] or "Unassigned", "reviews": row["reviews"], "average_rating": str(row["average_rating"]) if row["average_rating"] is not None else None} for row in by_dept]
    rating_rows = list(completed_assessments.values("overall_rating").annotate(count=Count("pk")).order_by("overall_rating")) if can_view_ratings else []
    distribution = [{"rating": str(row["overall_rating"]), "count": row["count"]} for row in rating_rows]
    trend_query = completed_assessments.values("cycle__name", "cycle__starts_on").annotate(reviews=Count("pk"))
    if can_view_ratings:
        trend_query = trend_query.annotate(average_rating=Avg("overall_rating"))
    trend = list(trend_query.order_by("cycle__starts_on"))
    series = [{"period": row["cycle__starts_on"].isoformat(), "cycle": row["cycle__name"], "reviews": row["reviews"], "average_rating": str(row["average_rating"]) if row["average_rating"] is not None else None} for row in trend]
    quality = ["Rating summaries contain completed assessments only. Feedback text, peer identities, reviewer comments, and unapproved ratings are excluded."]
    if not can_view_ratings:
        rows = [{"department": row["department"], "reviews": row["reviews"]} for row in rows]
        series = [{"period": row["period"], "cycle": row["cycle"], "reviews": row["reviews"]} for row in series]
        quality.append("Rating summaries are hidden because performance rating report permission was not granted.")
    metrics = {"assessments": total, "completed_reviews": completed, "review_completion_percent": round(completed * 100 / total, 2) if total else None, "objective_completion_percent": round(objective_done * 100 / objective_total, 2) if objective_total else None, "average_kpi_achievement_percent": str(kpi_average) if kpi_average is not None else None, "active_improvement_plans": pips.count()}
    if can_view_ratings:
        metrics.update({"average_approved_rating": str(average_rating) if average_rating is not None else None, "rating_distribution": distribution})
    return metrics, rows, series, quality


def _training(request, filters, employees):
    enrollments = TrainingEnrollment.objects.filter(organization=request.organization, employee__in=employees, requested_at__date__gte=filters["from"], requested_at__date__lte=filters["to"])
    courses = TrainingCourse.objects.filter(organization=request.organization, status=TrainingCourse.Status.PUBLISHED)
    if filters.get("training_category"):
        enrollments = enrollments.filter(course__category__iexact=filters["training_category"])
        courses = courses.filter(category__iexact=filters["training_category"])
    eligible = enrollments.filter(status__in=[TrainingEnrollment.Status.APPROVED, TrainingEnrollment.Status.IN_PROGRESS, TrainingEnrollment.Status.COMPLETED, TrainingEnrollment.Status.FAILED])
    completed = enrollments.filter(status=TrainingEnrollment.Status.COMPLETED).count()
    eligible_count = eligible.count()
    by_course = list(enrollments.values("course__title", "course__category").annotate(enrollments=Count("pk"), completed=Count("pk", filter=Q(status=TrainingEnrollment.Status.COMPLETED))).order_by("course__title")[:100])
    rows = [{"course": row["course__title"], "category": row["course__category"], "enrollments": row["enrollments"], "completed": row["completed"]} for row in by_course]
    trend = list(enrollments.annotate(month=TruncMonth("requested_at")).values("month").annotate(enrollments=Count("pk"), completed=Count("pk", filter=Q(status=TrainingEnrollment.Status.COMPLETED))).order_by("month"))
    series = [{"period": row["month"].date().isoformat(), "enrollments": row["enrollments"], "completed": row["completed"]} for row in trend]
    return {"enrolled_employees": enrollments.values("employee_id").distinct().count(), "enrollments": enrollments.count(), "eligible_assignments": eligible_count, "completed": completed, "completion_percent": round(completed * 100 / eligible_count, 2) if eligible_count else None, "published_opportunities": courses.count(), "training_expenditure": None, "training_effectiveness": None}, rows, series, ["Training expenditure is unavailable because course or enrollment cost is not stored. Effectiveness is unavailable because training outcome measures are not stored."]


def _recruitment_filter_base(request, filters, employees):
    return _recruitment(request, filters, employees)


def _ess(request, filters, employees):
    org, start, end = request.organization, filters["from"], filters["to"]
    profile = ProfileChangeRequest.objects.filter(organization=org, employee__in=employees, submitted_at__date__gte=start, submitted_at__date__lte=end)
    documents = HRDocumentRequest.objects.filter(organization=org, employee__in=employees, submitted_at__date__gte=start, submitted_at__date__lte=end)
    general = GeneralHRRequest.objects.filter(organization=org, employee__in=employees, submitted_at__date__gte=start, submitted_at__date__lte=end)
    corrections = AttendanceCorrectionRequest.objects.filter(organization=org, employee__in=employees, created_at__date__gte=start, created_at__date__lte=end)
    leave = LeaveRequest.objects.filter(organization=org, employee__in=employees, submitted_at__date__gte=start, submitted_at__date__lte=end)
    rows = []
    for label, query in (("Profile change", profile), ("HR document", documents), ("General HR", general), ("Attendance correction", corrections), ("Leave", leave)):
        rows.append({"request_type": label, "requests": query.count(), "pending": query.filter(status__in=["pending", "submitted", "under_review", "clarification"]).count()})
    events = ESSRequestEvent.objects.filter(
        organization=org, created_at__date__gte=start, created_at__date__lte=end,
    ).filter(
        Q(request_type="profile_change", request_id__in=profile.values_list("pk", flat=True))
        | Q(request_type="document", request_id__in=documents.values_list("pk", flat=True))
        | Q(request_type="general", request_id__in=general.values_list("pk", flat=True))
    ).count()
    announcements = HRAnnouncement.objects.filter(organization=org, status="published", publish_at__date__gte=start, publish_at__date__lte=end).count()
    return {"profile_change_requests": profile.count(), "document_requests": documents.count(), "general_hr_requests": general.count(), "attendance_corrections": corrections.count(), "leave_requests": leave.count(), "request_decision_events": events, "announcements_published": announcements}, rows, [], []


def _employee_records(request, filters, employees):
    rows = employees.order_by("last_name", "first_name")
    page = _int_param(request, "page", 1, minimum=1, maximum=1000000)
    page_size = _int_param(request, "page_size", PAGE_SIZE, minimum=1, maximum=PAGE_SIZE)
    total = rows.count()
    page_rows = rows[(page - 1) * page_size:page * page_size]
    results = [{"employee_number": row.employee_number, "name": f"{row.first_name} {row.last_name}".strip(), "department": row.department.name if row.department_id else None, "branch": row.branch.name if row.branch_id else None, "position": row.position.title if row.position_id else None, "manager": str(row.manager) if row.manager_id else None, "status": row.status, "employment_type": row.employment_type, "hire_date": row.hire_date.isoformat()} for row in page_rows]
    return {"total": total, "page": page, "page_size": page_size}, [], [], [], results


def _organization(request, filters, employees):
    departments = Department.objects.filter(organization=request.organization).values("name", "parent__name").annotate(employee_count=Count("employees", filter=Q(employees__in=employees))).order_by("name")
    branches = Branch.objects.filter(organization=request.organization).values("name").annotate(employee_count=Count("employees", filter=Q(employees__in=employees))).order_by("name")
    positions = Position.objects.filter(organization=request.organization).values("title", "department__name").annotate(employee_count=Count("employees", filter=Q(employees__in=employees))).order_by("title")
    rows = [{"department": row["name"], "parent": row["parent__name"], "employees": row["employee_count"]} for row in departments]
    rows += [{"branch": row["name"], "employees": row["employee_count"]} for row in branches]
    rows += [{"position": row["title"], "department": row["department__name"], "employees": row["employee_count"]} for row in positions]
    return {"departments": Department.objects.filter(organization=request.organization).count(), "branches": Branch.objects.filter(organization=request.organization).count(), "positions": Position.objects.filter(organization=request.organization).count(), "employees_in_scope": employees.count()}, rows, [], []


def _int_param(request, key, default, minimum, maximum):
    raw = request.query_params.get(key, default)
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValidationError({key: "Enter a whole number."}) from exc
    if not minimum <= value <= maximum:
        raise ValidationError({key: f"Choose a value from {minimum} to {maximum}."})
    return value


def build_report(request, category, filters=None):
    require_category(request, category)
    filters = filters or parse_filters(request)
    employees = _scoped_employees(request, filters)
    period = _period(filters["from"], filters["to"])
    metrics, rows, series, quality = {}, [], [], []
    if category == "workforce":
        metrics, distributions, series, quality = _workforce(request, filters, employees)
        rows = distributions["department"]
        extra = {"distributions": distributions}
    elif category == "employees":
        metrics, rows, series, quality, results = _employee_records(request, filters, employees)
        extra = {"results": results}
    elif category == "attendance": metrics, rows, series, quality = _attendance(request, filters, employees); extra = {"department_comparison": rows}
    elif category == "leave": metrics, rows, series, quality = _leave(request, filters, employees); extra = {"breakdown": rows}
    elif category == "payroll": metrics, rows, series, quality = _payroll(request, filters, employees); extra = {"department_distribution": rows}
    elif category == "recruitment": metrics, rows, series, quality = _recruitment_filter_base(request, filters, employees); extra = {"breakdown": rows}
    elif category == "performance": metrics, rows, series, quality = _performance(request, filters, employees); extra = {"department_comparison": rows}
    elif category == "training": metrics, rows, series, quality = _training(request, filters, employees); extra = {"course_breakdown": rows}
    elif category == "organization": metrics, rows, series, quality = _organization(request, filters, employees); extra = {"structure": rows}
    else: metrics, rows, series, quality = _ess(request, filters, employees); extra = {"request_breakdown": rows}
    meta = {"category": category, "title": REPORT_CATEGORIES[category], "period": period, "filters": {key: value.isoformat() if isinstance(value, date) else value for key, value in filters.items() if value not in (None, "")}, "generated_at": timezone.now().isoformat(), "quality_notes": quality, "pagination": None}
    result = {"meta": meta, "metrics": metrics, "series": series, "results": rows, **extra}
    if category == "employees":
        result["meta"]["pagination"] = {"page": metrics["page"], "page_size": metrics["page_size"], "total": metrics["total"]}
    return result


def dashboard_report(request, filters=None):
    filters = filters or parse_filters(request)
    allowed = [key for key in REPORT_CATEGORIES if key != "employees" and has_report_permission(request.membership, key)]
    reports = {category: build_report(request, category, filters) for category in allowed}
    kpis = {}
    workforce = reports.get("workforce", {}).get("metrics", {})
    for key in ("total_employees", "active_employees", "new_hires", "exits", "turnover_rate_percent", "workforce_growth_percent"):
        if key in workforce: kpis[key] = workforce[key]
    for category, keys in {"attendance": ["attendance_rate_percent", "absenteeism_rate_percent", "overtime_minutes"], "leave": ["pending_requests", "leave_utilization_percent"], "payroll": ["gross_payroll", "net_payroll"], "recruitment": ["open_vacancies", "applications_received", "hires"], "performance": ["review_completion_percent", "active_improvement_plans"], "training": ["enrolled_employees", "completion_percent"]}.items():
        metrics = reports.get(category, {}).get("metrics", {})
        for key in keys:
            if key in metrics: kpis[key] = metrics[key]
    return {"meta": {"period": _period(filters["from"], filters["to"]), "generated_at": timezone.now().isoformat(), "visible_categories": allowed}, "kpis": kpis, "reports": reports}


def build_export_report(request, category, filters=None):
    filters = filters or parse_filters(request)
    if category != "employees":
        report = build_report(request, category, filters)
        if len(report.get("results", [])) > MAX_EXPORT_ROWS:
            raise ValidationError({"export": f"Narrow filters to export no more than {MAX_EXPORT_ROWS} rows."})
        return report
    from types import SimpleNamespace
    export_request = SimpleNamespace(organization=request.organization, membership=request.membership, user=request.user, query_params={"page": 1, "page_size": PAGE_SIZE})
    report = build_report(export_request, category, filters)
    total = report["metrics"]["total"]
    if total > MAX_EXPORT_ROWS:
        raise ValidationError({"employee": f"Narrow filters to export no more than {MAX_EXPORT_ROWS} employee rows."})
    all_rows = []
    for page in range(1, (total + PAGE_SIZE - 1) // PAGE_SIZE + 1):
        proxy = SimpleNamespace(organization=request.organization, membership=request.membership, user=request.user, query_params={"page": page, "page_size": PAGE_SIZE})
        page_report = build_report(proxy, category, filters)
        all_rows.extend(page_report["results"])
    report["results"] = all_rows
    report["meta"]["pagination"] = {"page": 1, "page_size": len(all_rows), "total": total}
    return report


def validate_custom_configuration(request, config):
    if not isinstance(config, dict): raise ValidationError({"configuration": "Provide an object with category and fields."})
    if set(config) - {"category", "fields", "filters"}:
        raise ValidationError({"configuration": "Use only category, fields and filters."})
    category = config.get("category")
    require_category(request, category)
    if not has_organization_permission(request.membership, "reports.create_custom"):
        raise PermissionDenied("You do not have permission to create custom reports.")
    field_registry = {
        "employees": {"employee_number": "employee_number", "name": "first_name", "department": "department__name", "branch": "branch__name", "position": "position__title", "status": "status", "employment_type": "employment_type", "hire_date": "hire_date"},
        "attendance": {"attendance_date": "attendance_date", "status": "status", "department": "employee__department__name", "branch": "employee__branch__name", "late_minutes": "late_minutes", "overtime_minutes": "overtime_minutes"},
        "leave": {"leave_type": "leave_type__name", "status": "status", "start_date": "start_date", "end_date": "end_date", "days": "total_days", "department": "employee__department__name"},
        "payroll": {"year": "period__year", "month": "period__month", "department": "employee__department__name"},
        "recruitment": {"vacancy": "vacancy__title", "status": "status", "applied_at": "applied_at", "department": "vacancy__department__name"},
        "performance": {"cycle": "cycle__name", "status": "status", "department": "employee__department__name", "rating": "overall_rating"},
        "training": {"course": "course__title", "category": "course__category", "status": "status", "progress": "progress", "due_date": "due_date"},
    }
    allowed = field_registry.get(category, {})
    requested = config.get("fields")
    if not isinstance(requested, list) or not requested or len(requested) > 12 or any(not isinstance(field, str) or field not in allowed for field in requested) or len(set(requested)) != len(requested):
        raise ValidationError({"fields": "Choose 1 to 12 fields from the selected category's allowed fields."})
    if category == "performance" and "rating" in requested and not has_organization_permission(request.membership, "reports.view_performance.ratings"):
        raise PermissionDenied("Rating detail requires explicit performance rating report permission.")
    if category == "employees" and "name" in requested and not has_organization_permission(request.membership, "reports.view_employee_details"):
        raise PermissionDenied("Employee-identifiable reports require explicit employee detail permission.")
    if category == "payroll" and not has_organization_permission(request.membership, "reports.view_payroll"):
        raise PermissionDenied("Payroll report permission is required.")
    filters = config.get("filters", {})
    if not isinstance(filters, dict) or set(filters) - {"from", "to", "department", "branch", "position", "employment_status", "employment_type", "employee", "manager", "period", "leave_type", "vacancy", "cycle", "training_category"}:
        raise ValidationError({"filters": "Use only supported report filters."})
    return {"category": category, "fields": requested, "filters": filters}


def run_custom_report(request, configuration):
    config = validate_custom_configuration(request, configuration)
    parsed = parse_filter_mapping(config["filters"], request.organization)
    employees = employee_queryset(request.organization, request.membership, request.user, parsed)
    category, fields = config["category"], config["fields"]
    mapping = {
        "employees": (Employee.objects.filter(organization=request.organization, pk__in=employees.values("pk")).select_related("department", "branch", "position"), {"employee_number": "employee_number", "name": "first_name", "department": "department__name", "branch": "branch__name", "position": "position__title", "status": "status", "employment_type": "employment_type", "hire_date": "hire_date"}),
        "attendance": (AttendanceRecord.objects.filter(organization=request.organization, employee__in=employees, attendance_date__gte=parsed["from"], attendance_date__lte=parsed["to"]), {"attendance_date": "attendance_date", "status": "status", "department": "employee__department__name", "branch": "employee__branch__name", "late_minutes": "late_minutes", "overtime_minutes": "overtime_minutes"}),
        "leave": (LeaveRequest.objects.filter(organization=request.organization, employee__in=employees, start_date__lte=parsed["to"], end_date__gte=parsed["from"]), {"leave_type": "leave_type__name", "status": "status", "start_date": "start_date", "end_date": "end_date", "days": "total_days", "department": "employee__department__name"}),
        "payroll": (PayrollRun.objects.filter(organization=request.organization, employee__in=employees, status__in=["approved", "locked"], period__status__in=["approved", "locked"], period__start_date__gte=parsed["from"], period__end_date__lte=parsed["to"]), {"year": "period__year", "month": "period__month", "department": "employee__department__name"}),
        "recruitment": (Application.objects.filter(organization=request.organization, applied_at__date__gte=parsed["from"], applied_at__date__lte=parsed["to"]), {"vacancy": "vacancy__title", "status": "status", "applied_at": "applied_at", "department": "vacancy__department__name"}),
        "performance": (Assessment.objects.filter(organization=request.organization, employee__in=employees, cycle__starts_on__lte=parsed["to"], cycle__ends_on__gte=parsed["from"]), {"cycle": "cycle__name", "status": "status", "department": "employee__department__name", "rating": "overall_rating"}),
        "training": (TrainingEnrollment.objects.filter(organization=request.organization, employee__in=employees, requested_at__date__gte=parsed["from"], requested_at__date__lte=parsed["to"]), {"course": "course__title", "category": "course__category", "status": "status", "progress": "progress", "due_date": "due_date"}),
    }
    queryset, fields_map = mapping[category]
    if category == "payroll" and parsed.get("period"):
        queryset = queryset.filter(period_id=parsed["period"])
    if category == "leave" and parsed.get("leave_type"):
        queryset = queryset.filter(leave_type_id=parsed["leave_type"])
    if category == "performance" and parsed.get("cycle"):
        queryset = queryset.filter(cycle_id=parsed["cycle"])
    if category == "training" and parsed.get("training_category"):
        queryset = queryset.filter(course__category__iexact=parsed["training_category"])
    if category == "recruitment":
        if parsed.get("vacancy"):
            queryset = queryset.filter(vacancy_id=parsed["vacancy"])
        if parsed.get("department"):
            queryset = queryset.filter(vacancy__department_id=parsed["department"])
    selected_paths = [fields_map[field] for field in fields]
    if category == "payroll":
        rows = list(queryset.values(*selected_paths).annotate(records=Count("pk"), gross=Sum("gross_salary"), net=Sum("net_salary")).order_by(*selected_paths)[:MAX_EXPORT_ROWS])
    else:
        rows = list(queryset.values(*selected_paths).order_by(*selected_paths)[:MAX_EXPORT_ROWS])
    result_rows = [{field: row[fields_map[field]] for field in fields} | ({"records": row["records"], "gross": str(row["gross"] or 0), "net": str(row["net"] or 0)} if category == "payroll" else {}) for row in rows]
    return {"meta": {"category": category, "fields": fields, "generated_at": timezone.now().isoformat(), "row_limit": MAX_EXPORT_ROWS}, "results": result_rows}


def parse_filter_mapping(params, organization):
    from types import SimpleNamespace
    return parse_filters(SimpleNamespace(query_params=params, organization=organization))


def csv_safe(value):
    if value is None: return ""
    if isinstance(value, (dict, list)): value = json.dumps(value, ensure_ascii=False, default=str)
    text = str(value)
    if re.match(r"^[\s]*[=+\-@]", text): return "'" + text
    return text


def export_csv(rows, columns=None, metadata=None):
    output = io.StringIO(newline="")
    if not columns:
        columns = list(dict.fromkeys(key for row in rows for key in row.keys()))
    writer = csv.writer(output, lineterminator="\r\n")
    metadata = metadata or {}
    writer.writerow([csv_safe(metadata.get("title", "SmartHR Report"))])
    writer.writerow([f"Generated: {metadata.get('generated_at', timezone.now().isoformat())}"])
    if metadata.get("period"):
        writer.writerow([f"Period: {metadata['period'].get('from', '')} to {metadata['period'].get('to', '')}"])
    if metadata.get("filters"):
        writer.writerow([f"Filters: {json.dumps(metadata['filters'], ensure_ascii=False, default=str)}"])
    writer.writerow([])
    writer.writerow([csv_safe(column.replace("_", " ").title()) for column in columns])
    writer.writerows([[csv_safe(row.get(column)) for column in columns] for row in rows])
    return output.getvalue().encode("utf-8-sig")


def export_xlsx(rows, columns=None, title="SmartHR Report", metadata=None):
    if not columns: columns = list(dict.fromkeys(key for row in rows for key in row.keys()))
    def cell(value, ref):
        if value is None: return f'<c r="{ref}"/>'
        if isinstance(value, bool): return f'<c r="{ref}" t="b"><v>{1 if value else 0}</v></c>'
        if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool): return f'<c r="{ref}"><v>{value}</v></c>'
        text = value.isoformat() if isinstance(value, (date, datetime)) else json.dumps(value, ensure_ascii=False, default=str) if isinstance(value, (dict, list)) else str(value)
        return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape(text)}</t></is></c>'
    def col(n):
        result = ""
        while n:
            n, rem = divmod(n - 1, 26)
            result = chr(65 + rem) + result
        return result
    metadata = metadata or {}
    generated = metadata.get("generated_at", timezone.now().isoformat())
    period = metadata.get("period", {})
    filters = metadata.get("filters", {})
    sheet_rows = [f'<row r="1">{cell(title, "A1")}</row>', f'<row r="2">{cell("Generated: " + generated, "A2")}</row>', f'<row r="3">{cell("Period: " + str(period.get("from", "")) + " to " + str(period.get("to", "")), "A3")}</row>', f'<row r="4">{cell("Filters: " + json.dumps(filters, ensure_ascii=False, default=str), "A4")}</row>', f'<row r="5">{''.join(cell(c.replace("_", " ").title(), f"{col(i)}5") for i,c in enumerate(columns,1))}</row>']
    for row_num, row in enumerate(rows, 6):
        sheet_rows.append(f'<row r="{row_num}">{''.join(cell(row.get(c), f"{col(i)}{row_num}") for i,c in enumerate(columns,1))}</row>')
    workbook = io.BytesIO()
    with zipfile.ZipFile(workbook, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
        archive.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        archive.writestr("xl/workbook.xml", f'<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="{escape(title[:31])}" sheetId="1" r:id="rId1"/></sheets></workbook>')
        archive.writestr("xl/_rels/workbook.xml.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        archive.writestr("xl/worksheets/sheet1.xml", f'<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>{"".join(sheet_rows)}</sheetData></worksheet>')
    return workbook.getvalue()
