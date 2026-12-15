from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from decimal import Decimal

from apps.employees.models import Employee
from apps.organizations.models import TenantBoundModel
from apps.performance.storage import performance_evidence_path
from apps.employees.storage import private_employee_storage


def default_reminder_intervals():
    return [7, 3, 1]


def default_evidence_extensions():
    return [".pdf", ".jpg", ".jpeg", ".png", ".webp"]


class PerformanceCycle(TenantBoundModel):
    class Type(models.TextChoices):
        ANNUAL = "annual", "Annual"
        SEMI_ANNUAL = "semi_annual", "Semi-annual"
        QUARTERLY = "quarterly", "Quarterly"
        PROBATION = "probation", "Probation"
        CUSTOM = "custom", "Custom"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SCHEDULED = "scheduled", "Scheduled"
        ACTIVE = "active", "Active"
        UNDER_REVIEW = "under_review", "Under review"
        COMPLETED = "completed", "Completed"
        CLOSED = "closed", "Closed"
        ARCHIVED = "archived", "Archived"

    name = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    cycle_type = models.CharField(max_length=16, choices=Type.choices, default=Type.CUSTOM)
    starts_on = models.DateField()
    ends_on = models.DateField()
    review_deadline = models.DateField(null=True, blank=True)
    applicable_departments = models.ManyToManyField("departments.Department", blank=True, related_name="performance_cycles")
    employee_groups = models.JSONField(default=list, blank=True)
    workflow = models.JSONField(default=list, blank=True)
    self_weight = models.DecimalField(max_digits=5, decimal_places=2, default=40)
    manager_weight = models.DecimalField(max_digits=5, decimal_places=2, default=60)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DRAFT)
    minimum_360_responses = models.PositiveSmallIntegerField(default=3)

    class Meta:
        ordering = ["-starts_on"]
        constraints = [
            models.CheckConstraint(condition=models.Q(ends_on__gte=models.F("starts_on")), name="perf_cycle_dates_valid"),
            models.CheckConstraint(condition=models.Q(minimum_360_responses__gte=2), name="perf_cycle_360_minimum_valid"),
            models.CheckConstraint(condition=models.Q(self_weight__gte=0, manager_weight__gte=0), name="perf_cycle_rating_weights_nonnegative"),
            models.CheckConstraint(condition=models.Q(self_weight__lte=100, manager_weight__lte=100), name="perf_cycle_rating_weights_max"),
            models.UniqueConstraint(fields=["organization", "name"], name="perf_cycle_name_org_unique"),
        ]


class PerformanceWorkflowStage(TenantBoundModel):
    class Type(models.TextChoices):
        SELF_ASSESSMENT = "self_assessment", "Employee self-assessment"
        LINE_MANAGER = "line_manager", "Line manager review"
        DEPARTMENT_HEAD = "department_head", "Department head review"
        HR_REVIEW = "hr_review", "HR review"
        FINAL_APPROVAL = "final_approval", "Final approval"

    cycle = models.ForeignKey(PerformanceCycle, on_delete=models.CASCADE, related_name="approval_stages")
    sequence = models.PositiveSmallIntegerField()
    name = models.CharField(max_length=100)
    stage_type = models.CharField(max_length=24, choices=Type.choices)
    reviewer_employee = models.ForeignKey(
        Employee, on_delete=models.PROTECT, null=True, blank=True,
        related_name="performance_approval_stages",
    )
    reviewer_role_code = models.CharField(max_length=80, blank=True)
    enabled = models.BooleanField(default=True)

    class Meta:
        ordering = ["sequence"]
        constraints = [
            models.UniqueConstraint(fields=["cycle", "sequence"], name="perf_stage_sequence_unique"),
            models.UniqueConstraint(fields=["cycle", "name"], name="perf_stage_name_unique"),
        ]
        indexes = [models.Index(fields=["organization", "cycle", "enabled", "sequence"], name="perf_stage_org_cycle_idx")]


class Objective(TenantBoundModel):
    class Type(models.TextChoices):
        ORGANIZATION = "organization", "Organization"
        DEPARTMENT = "department", "Department"
        TEAM = "team", "Team"
        INDIVIDUAL = "individual", "Individual"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        ACTIVE = "active", "Active"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    class Priority(models.TextChoices):
        LOW = "low", "Low"
        MEDIUM = "medium", "Medium"
        HIGH = "high", "High"

    cycle = models.ForeignKey(PerformanceCycle, on_delete=models.CASCADE, related_name="objectives")
    employee = models.ForeignKey(
        Employee, on_delete=models.CASCADE, related_name="performance_objectives", null=True, blank=True
    )
    department = models.ForeignKey(
        "departments.Department", on_delete=models.CASCADE, related_name="performance_objectives", null=True, blank=True
    )
    assigned_manager = models.ForeignKey(
        Employee, on_delete=models.SET_NULL, related_name="assigned_performance_objectives", null=True, blank=True
    )
    objective_type = models.CharField(max_length=16, choices=Type.choices, default=Type.INDIVIDUAL)
    parent = models.ForeignKey("self", on_delete=models.CASCADE, related_name="children", null=True, blank=True)
    title = models.CharField(max_length=180)
    description = models.TextField(blank=True)
    priority = models.CharField(max_length=12, choices=Priority.choices, default=Priority.MEDIUM)
    measurement_method = models.CharField(max_length=80, blank=True)
    target_value = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    starts_on = models.DateField(null=True, blank=True)
    due_date = models.DateField(null=True, blank=True)
    weight = models.DecimalField(max_digits=5, decimal_places=2, default=100)
    progress = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)

    class Meta:
        ordering = ["due_date", "title"]
        constraints = [
            models.CheckConstraint(condition=models.Q(progress__gte=0, progress__lte=100), name="perf_objective_progress_range"),
            models.CheckConstraint(condition=models.Q(weight__gt=0, weight__lte=100), name="perf_objective_weight_range"),
        ]
        indexes = [
            models.Index(fields=["organization", "cycle", "department", "status"], name="perf_objective_scope_idx"),
        ]

    def save(self, *args, **kwargs):
        if self.parent_id:
            if (
                self.parent.organization_id != self.organization_id
                or self.parent.cycle_id != self.cycle_id
                or (self.parent.employee_id is not None and self.parent.employee_id != self.employee_id)
                or (self.parent.department_id is not None and self.parent.department_id != self.department_id)
            ):
                raise ValidationError({"parent": "A cascading objective must have a compatible owner, cycle and organization."})
            ancestor = self.parent
            while ancestor is not None:
                if ancestor.pk == self.pk:
                    raise ValidationError({"parent": "Objective hierarchy cannot contain a cycle."})
                ancestor = ancestor.parent
        super().save(*args, **kwargs)


class KPI(TenantBoundModel):
    class CalculationMethod(models.TextChoices):
        HIGHER_IS_BETTER = "higher_is_better", "Higher is better"
        LOWER_IS_BETTER = "lower_is_better", "Lower is better"
        TARGET_RANGE = "target_range", "Target range"
        PERCENTAGE_COMPLETION = "percentage_completion", "Percentage completion"
        MANUAL = "manual", "Manually assessed"

    objective = models.ForeignKey(Objective, on_delete=models.CASCADE, related_name="kpis")
    name = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    category = models.CharField(max_length=80, blank=True)
    unit = models.CharField(max_length=40, blank=True)
    target = models.DecimalField(max_digits=14, decimal_places=4)
    target_max = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    actual = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    manual_score = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    calculation_method = models.CharField(
        max_length=24, choices=CalculationMethod.choices, default=CalculationMethod.HIGHER_IS_BETTER
    )
    measurement_frequency = models.CharField(max_length=24, default="custom")
    data_source = models.CharField(max_length=180, blank=True)
    effective_from = models.DateField(null=True, blank=True)
    effective_to = models.DateField(null=True, blank=True)
    formula = models.CharField(max_length=240, default="actual / target * 100")
    formula_explanation = models.TextField(default="Achievement percentage = actual divided by target, multiplied by 100.")
    achievement = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True, editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(target__gt=0), name="perf_kpi_target_positive"),
        ]

    def save(self, *args, **kwargs):
        if self.target <= 0:
            raise ValidationError({"target": "KPI target must be greater than zero."})
        if self.calculation_method == self.CalculationMethod.TARGET_RANGE:
            if self.target_max is None or self.target_max < self.target:
                raise ValidationError({"target_max": "Target range requires a maximum greater than or equal to the target."})
        if self.calculation_method == self.CalculationMethod.MANUAL:
            self.formula = "manual assessment"
            self.formula_explanation = "Achievement is assigned by an authorized reviewer; no automatic score is inferred."
            self.achievement = min(max(self.manual_score or Decimal("0"), Decimal("0")), Decimal("99999"))
        elif self.actual is not None and self.target:
            if self.calculation_method == self.CalculationMethod.LOWER_IS_BETTER:
                self.formula = "100 if actual <= target else target / actual * 100"
                self.formula_explanation = "Achievement is 100% when actual is at or below target; otherwise target divided by actual, multiplied by 100."
                result = Decimal("100") if self.actual <= self.target else self.target / self.actual * 100
            elif self.calculation_method == self.CalculationMethod.TARGET_RANGE:
                self.formula = "100 within target..target_max; otherwise distance-adjusted percentage"
                span = self.target_max - self.target
                if self.target <= self.actual <= self.target_max:
                    result = Decimal("100")
                elif span == 0:
                    result = max(Decimal("0"), Decimal("100") - abs(self.actual - self.target) / self.target * 100)
                else:
                    distance = self.target - self.actual if self.actual < self.target else self.actual - self.target_max
                    result = max(Decimal("0"), Decimal("100") - distance / span * 100)
                self.formula_explanation = "Achievement is 100% inside the configured range and decreases by distance outside the range relative to its width."
            else:
                self.formula = "actual / target * 100"
                self.formula_explanation = "Achievement percentage = actual divided by target, multiplied by 100."
                result = self.actual / self.target * 100
            self.achievement = min(max(result, Decimal("0")), Decimal("99999"))
        else:
            self.achievement = None
        super().save(*args, **kwargs)


class RatingScale(TenantBoundModel):
    name = models.CharField(max_length=120)
    minimum = models.DecimalField(max_digits=5, decimal_places=2, default=1)
    maximum = models.DecimalField(max_digits=5, decimal_places=2, default=5)
    levels = models.JSONField(default=list, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["organization", "name"], name="perf_rating_scale_name_unique")]


class Assessment(TenantBoundModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SELF_SUBMITTED = "self_submitted", "Self submitted"
        MANAGER_REVIEW = "manager_review", "Manager review"
        COMPLETED = "completed", "Completed"
        REVISION_REQUESTED = "revision_requested", "Revision requested"
        REJECTED = "rejected", "Rejected"

    class ApprovalStatus(models.TextChoices):
        NOT_CONFIGURED = "not_configured", "Workflow not configured"
        IN_PROGRESS = "in_progress", "In progress"
        NEEDS_REVISION = "needs_revision", "Needs revision"
        REJECTED = "rejected", "Rejected"
        APPROVED = "approved", "Approved"

    cycle = models.ForeignKey(PerformanceCycle, on_delete=models.CASCADE, related_name="assessments")
    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name="performance_assessments")
    reviewer = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="reviews_given", null=True, blank=True)
    current_stage = models.ForeignKey(
        PerformanceWorkflowStage, on_delete=models.PROTECT, null=True, blank=True,
        related_name="current_assessments",
    )
    resume_stage = models.ForeignKey(
        PerformanceWorkflowStage, on_delete=models.PROTECT, null=True, blank=True,
        related_name="resumed_assessments",
    )
    approval_status = models.CharField(
        max_length=20, choices=ApprovalStatus.choices, default=ApprovalStatus.NOT_CONFIGURED,
    )
    self_rating = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    manager_rating = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    overall_rating = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, editable=False)
    self_assessment = models.TextField(blank=True)
    manager_review = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    submitted_at = models.DateTimeField(null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["cycle__starts_on", "employee__last_name", "employee__first_name"]
        constraints = [models.UniqueConstraint(fields=["cycle", "employee"], name="perf_assessment_cycle_employee_unique")]
        indexes = [
            models.Index(fields=["organization", "cycle", "status"], name="perf_assess_org_cycle_stat"),
            models.Index(fields=["organization", "employee", "status"], name="perf_assess_org_employee"),
        ]

    def save(self, *args, **kwargs):
        if self.self_rating is not None and self.manager_rating is not None:
            self_weight = self.cycle.self_weight
            manager_weight = self.cycle.manager_weight
            total_weight = self_weight + manager_weight
            if total_weight > 0:
                self.overall_rating = (
                    self.self_rating * self_weight + self.manager_rating * manager_weight
                ) / total_weight
        elif self.manager_rating is not None:
            self.overall_rating = self.manager_rating
        elif self.self_rating is not None:
            self.overall_rating = self.self_rating
        else:
            self.overall_rating = None
        super().save(*args, **kwargs)


class PerformanceApprovalEvent(TenantBoundModel):
    class Decision(models.TextChoices):
        SUBMITTED = "submitted", "Submitted"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        RETURNED = "returned", "Returned for revision"

    assessment = models.ForeignKey(Assessment, on_delete=models.CASCADE, related_name="approval_events")
    stage = models.ForeignKey(
        PerformanceWorkflowStage, on_delete=models.PROTECT, null=True, blank=True,
        related_name="approval_events",
    )
    stage_name = models.CharField(max_length=100)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    decision = models.CharField(max_length=16, choices=Decision.choices)
    comment = models.TextField(blank=True)
    rating = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    acted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["acted_at", "pk"]
        indexes = [models.Index(fields=["organization", "assessment", "acted_at"], name="perf_approval_event_idx")]


class AssessmentRevision(TenantBoundModel):
    assessment = models.ForeignKey(Assessment, on_delete=models.CASCADE, related_name="revisions")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    reason = models.TextField()
    prior_self_assessment = models.TextField(blank=True)
    prior_manager_review = models.TextField(blank=True)
    prior_self_rating = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    prior_manager_rating = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)


class Competency(TenantBoundModel):
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    category = models.CharField(max_length=80, blank=True)
    assessment_criteria = models.TextField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["organization", "name"], name="perf_competency_name_unique")]


class CompetencyMapping(TenantBoundModel):
    competency = models.ForeignKey(Competency, on_delete=models.CASCADE, related_name="mappings")
    position = models.ForeignKey("departments.Position", on_delete=models.CASCADE, related_name="performance_competencies", null=True, blank=True)
    department = models.ForeignKey("departments.Department", on_delete=models.CASCADE, related_name="performance_competencies", null=True, blank=True)
    job_grade = models.ForeignKey("departments.JobGrade", on_delete=models.CASCADE, related_name="performance_competencies", null=True, blank=True)
    expected_rating = models.DecimalField(max_digits=5, decimal_places=2, default=3)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(position__isnull=False)
                | models.Q(department__isnull=False)
                | models.Q(job_grade__isnull=False),
                name="perf_competency_mapping_scope_required",
            ),
        ]


class CompetencyAssessment(TenantBoundModel):
    assessment = models.ForeignKey(Assessment, on_delete=models.CASCADE, related_name="competencies")
    competency = models.ForeignKey(Competency, on_delete=models.PROTECT, related_name="assessments")
    rating = models.DecimalField(max_digits=5, decimal_places=2)
    comments = models.TextField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["assessment", "competency"], name="perf_competency_assessment_unique")]


class Feedback(TenantBoundModel):
    class Kind(models.TextChoices):
        PEER = "peer", "Peer"
        MANAGER = "manager", "Manager"
        RECOGNITION = "recognition", "Recognition"
        DEVELOPMENT = "development", "Development"

    class Visibility(models.TextChoices):
        EMPLOYEE_MANAGER = "employee_manager", "Employee and manager"
        HR_ONLY = "hr_only", "HR only"
        AUTHORIZED_REVIEWERS = "authorized_reviewers", "Authorized reviewers"

    cycle = models.ForeignKey(PerformanceCycle, on_delete=models.CASCADE, related_name="feedback")
    recipient = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name="received_performance_feedback")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="performance_feedback")
    kind = models.CharField(max_length=16, choices=Kind.choices, default=Kind.PEER)
    message = models.TextField()
    anonymous = models.BooleanField(default=False)
    visibility = models.CharField(max_length=24, choices=Visibility.choices, default=Visibility.EMPLOYEE_MANAGER)
    dedupe_key = models.CharField(max_length=64, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["organization", "created_at"], name="perf_evidence_retention_idx")]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "dedupe_key"],
                condition=~models.Q(dedupe_key=""),
                name="perf_feedback_dedupe_unique",
            ),
        ]


class PerformanceEvidence(TenantBoundModel):
    class ScanStatus(models.TextChoices):
        UNSCANNED = "unscanned", "Not scanned"
        PENDING = "pending_scan", "Awaiting scan"
        VERIFIED = "verified", "Scanner verified"
        REJECTED = "rejected", "Scanner rejected"
        ARCHIVED = "archived", "Archived"
        DELETED = "deleted", "Deleted by retention policy"

    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name="performance_evidence")
    cycle = models.ForeignKey(PerformanceCycle, on_delete=models.CASCADE, related_name="evidence")
    objective = models.ForeignKey(Objective, on_delete=models.SET_NULL, related_name="evidence", null=True, blank=True)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    file = models.FileField(
        storage=private_employee_storage, upload_to=performance_evidence_path,
        max_length=512, blank=True,
    )
    mime_type = models.CharField(max_length=120)
    caption = models.CharField(max_length=240, blank=True)
    original_filename = models.CharField(max_length=255, blank=True)
    file_size = models.PositiveBigIntegerField(default=0)
    sha256 = models.CharField(max_length=64, blank=True)
    scan_status = models.CharField(max_length=16, choices=ScanStatus.choices, default=ScanStatus.UNSCANNED)
    archived_at = models.DateTimeField(null=True, blank=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class PerformanceEvidencePolicy(TenantBoundModel):
    class RetentionAction(models.TextChoices):
        ARCHIVE = "archive", "Archive"
        DELETE = "delete", "Delete file and retain audit metadata"

    retention_days = models.PositiveIntegerField(null=True, blank=True)
    retention_action = models.CharField(
        max_length=12, choices=RetentionAction.choices, default=RetentionAction.ARCHIVE,
    )
    require_scanning = models.BooleanField(default=False)
    allowed_extensions = models.JSONField(default=default_evidence_extensions)
    max_file_size_bytes = models.PositiveBigIntegerField(default=10 * 1024 * 1024)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization"], name="perf_evidence_policy_org_unique"),
            models.CheckConstraint(
                condition=models.Q(max_file_size_bytes__gt=0),
                name="perf_evidence_policy_file_size_positive",
            ),
        ]


class PerformanceImprovementPlan(TenantBoundModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PENDING_APPROVAL = "pending_approval", "Pending approval"
        ACTIVE = "active", "Active"
        UNDER_REVIEW = "under_review", "Under review"
        EXTENDED = "extended", "Extended"
        COMPLETED = "completed", "Completed"
        UNSUCCESSFUL = "unsuccessful", "Unsuccessful"
        CLOSED = "closed", "Closed"

    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name="improvement_plans")
    cycle = models.ForeignKey(PerformanceCycle, on_delete=models.CASCADE, related_name="improvement_plans")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_improvement_plans")
    approver = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="approved_improvement_plans")
    title = models.CharField(max_length=180)
    goals = models.JSONField(default=list)
    performance_gaps = models.TextField(blank=True)
    required_actions = models.TextField(blank=True)
    support_required = models.TextField(blank=True)
    review_dates = models.JSONField(default=list, blank=True)
    outcome = models.TextField(blank=True)
    decision_reason = models.TextField(blank=True)
    starts_on = models.DateField()
    ends_on = models.DateField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    approved_at = models.DateTimeField(null=True, blank=True)


class PIPHistory(TenantBoundModel):
    plan = models.ForeignKey(PerformanceImprovementPlan, on_delete=models.CASCADE, related_name="history")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=40)
    note = models.TextField(blank=True)
    from_status = models.CharField(max_length=20, blank=True)
    to_status = models.CharField(max_length=20, blank=True)


class DevelopmentRecommendation(TenantBoundModel):
    class Category(models.TextChoices):
        SKILL = "skill", "Skill development"
        COMPETENCY = "competency", "Competency gap"
        CAREER = "career", "Career development"
        LEADERSHIP = "leadership", "Leadership"
        OTHER = "other", "Other"

    class Priority(models.TextChoices):
        LOW = "low", "Low"
        MEDIUM = "medium", "Medium"
        HIGH = "high", "High"
        CRITICAL = "critical", "Critical"

    class Status(models.TextChoices):
        RECOMMENDED = "recommended", "Recommended"
        UNDER_REVIEW = "under_review", "Under review"
        APPROVED = "approved", "Approved for future training integration"
        DEFERRED = "deferred", "Deferred"
        CANCELLED = "cancelled", "Cancelled"

    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name="development_recommendations")
    cycle = models.ForeignKey(PerformanceCycle, on_delete=models.CASCADE, related_name="recommendations")
    title = models.CharField(max_length=180)
    description = models.TextField(blank=True)
    resource_url = models.URLField(blank=True)
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.OTHER)
    required_skills = models.JSONField(default=list, blank=True)
    competency_gaps = models.ManyToManyField(Competency, blank=True, related_name="development_recommendations")
    recommended_subjects = models.JSONField(default=list, blank=True)
    priority = models.CharField(max_length=12, choices=Priority.choices, default=Priority.MEDIUM)
    suggested_completion_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.RECOMMENDED)
    review_comment = models.TextField(blank=True)

    class Meta:
        indexes = [models.Index(fields=["organization", "status", "suggested_completion_date"], name="perf_dev_status_due_idx")]


class PerformanceReminderPolicy(TenantBoundModel):
    enabled = models.BooleanField(default=True)
    self_reminder_days = models.JSONField(default=default_reminder_intervals)
    manager_reminder_days = models.JSONField(default=default_reminder_intervals)
    hr_reminder_days = models.JSONField(default=default_reminder_intervals)
    pip_review_reminder_days = models.JSONField(default=default_reminder_intervals)
    escalation_after_days = models.PositiveSmallIntegerField(default=3)
    notify_hr_on_escalation = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization"], name="perf_reminder_policy_org_unique"),
        ]


class PerformanceNotification(TenantBoundModel):
    class DeliveryStatus(models.TextChoices):
        DELIVERED = "delivered", "Delivered in app"
        FAILED = "failed", "Failed"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="performance_notifications")
    category = models.CharField(max_length=40)
    message = models.CharField(max_length=240)
    target_url = models.CharField(max_length=240, blank=True)
    object_id = models.UUIDField(null=True, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)
    delivery_status = models.CharField(
        max_length=12, choices=DeliveryStatus.choices, default=DeliveryStatus.DELIVERED,
    )
    delivered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization", "user", "category", "object_id"], name="perf_notification_dedupe_unique"),
        ]

    def save(self, *args, **kwargs):
        if self.delivery_status == self.DeliveryStatus.DELIVERED and self.delivered_at is None:
            self.delivered_at = timezone.now()
        super().save(*args, **kwargs)
