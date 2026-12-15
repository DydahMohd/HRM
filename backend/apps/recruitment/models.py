from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower
from django.utils import timezone
from uuid import uuid4

from apps.employees.models import Employee
from apps.employees.storage import private_employee_storage
from apps.organizations.models import TenantBoundModel
from apps.recruitment.storage import candidate_document_path, onboarding_document_path


ONBOARDING_DOCUMENT_TYPES = [
    ("identification", "Identity document"),
    ("academic", "Academic certificate"),
    ("professional", "Professional certificate"),
    ("contract", "Employment contract"),
    ("bank", "Bank details"),
    ("other", "Other"),
]


class RecruitmentWorkflowStep(TenantBoundModel):
    class Workflow(models.TextChoices):
        REQUISITION = "requisition", "Job requisition"
        OFFER = "offer", "Job offer"

    workflow = models.CharField(max_length=16, choices=Workflow.choices)
    sequence = models.PositiveSmallIntegerField()
    role_code = models.SlugField(max_length=40)

    class Meta:
        ordering = ["workflow", "sequence"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "workflow", "sequence"],
                name="recruit_workflow_org_sequence_uniq",
            ),
        ]


class JobRequisition(TenantBoundModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        AWAITING_APPROVAL = "awaiting_approval", "Awaiting approval"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Cancelled"

    title = models.CharField(max_length=180)
    department = models.ForeignKey(
        "departments.Department", on_delete=models.PROTECT, related_name="job_requisitions"
    )
    position = models.ForeignKey(
        "departments.Position", on_delete=models.PROTECT, related_name="job_requisitions"
    )
    vacancies = models.PositiveSmallIntegerField(default=1)
    employment_type = models.CharField(max_length=16, choices=Employee.EmploymentType.choices)
    job_grade = models.ForeignKey(
        "departments.JobGrade", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="job_requisitions",
    )
    proposed_salary_min = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    proposed_salary_max = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    required_qualifications = models.TextField(blank=True)
    required_experience = models.CharField(max_length=180, blank=True)
    responsibilities = models.TextField(blank=True)
    justification = models.TextField()
    requested_start_date = models.DateField(null=True, blank=True)
    reporting_manager = models.ForeignKey(
        "employees.Employee", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="requested_requisitions",
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="job_requisitions"
    )
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.DRAFT)
    submitted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["organization", "status"], name="requisition_org_status_idx")]
        constraints = [
            models.CheckConstraint(
                condition=Q(proposed_salary_min__isnull=True)
                | Q(proposed_salary_max__isnull=True)
                | Q(proposed_salary_max__gte=F("proposed_salary_min")),
                name="requisition_salary_range_valid",
            ),
        ]


class Vacancy(TenantBoundModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"
        CLOSED = "closed", "Closed"
        ARCHIVED = "archived", "Archived"

    requisition = models.ForeignKey(
        JobRequisition, on_delete=models.SET_NULL, null=True, blank=True, related_name="vacancy_records"
    )
    title = models.CharField(max_length=180)
    department = models.ForeignKey(
        "departments.Department", on_delete=models.PROTECT, related_name="vacancies"
    )
    position = models.ForeignKey(
        "departments.Position", on_delete=models.PROTECT, related_name="vacancies"
    )
    job_description = models.TextField()
    responsibilities = models.TextField(blank=True)
    qualifications = models.TextField(blank=True)
    experience_requirements = models.CharField(max_length=180, blank=True)
    required_skills = models.JSONField(default=list, blank=True)
    employment_type = models.CharField(max_length=16, choices=Employee.EmploymentType.choices)
    work_location = models.CharField(max_length=180, blank=True)
    work_location_record = models.ForeignKey(
        "departments.WorkLocation", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="vacancies",
    )
    application_deadline = models.DateField(null=True, blank=True)
    openings = models.PositiveSmallIntegerField(default=1)
    salary_range_visible = models.BooleanField(default=False)
    salary_min = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    salary_max = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DRAFT)
    published_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_vacancies"
    )

    class Meta:
        ordering = ["-published_at", "title"]
        indexes = [
            models.Index(fields=["organization", "status", "application_deadline"], name="vacancy_public_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(salary_min__isnull=True)
                | Q(salary_max__isnull=True)
                | Q(salary_max__gte=F("salary_min")),
                name="vacancy_salary_range_valid",
            ),
        ]


class Candidate(TenantBoundModel):
    full_name = models.CharField(max_length=180)
    email = models.EmailField()
    phone = models.CharField(max_length=40, blank=True)
    address = models.CharField(max_length=350, blank=True)
    nationality = models.CharField(max_length=80, blank=True)
    education = models.JSONField(default=list, blank=True)
    professional_qualifications = models.JSONField(default=list, blank=True)
    work_experience = models.JSONField(default=list, blank=True)
    skills = models.JSONField(default=list, blank=True)
    employee = models.OneToOneField(
        "employees.Employee", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="recruitment_candidate",
    )

    class Meta:
        ordering = ["full_name"]
        constraints = [
            models.UniqueConstraint(
                Lower("email"), F("organization"), name="candidate_org_email_ci_uniq"
            ),
        ]
        indexes = [models.Index(fields=["organization", "full_name"], name="candidate_org_name_idx")]


class Application(TenantBoundModel):
    class Status(models.TextChoices):
        SUBMITTED = "submitted", "Submitted"
        UNDER_REVIEW = "under_review", "Under review"
        SHORTLISTED = "shortlisted", "Shortlisted"
        INTERVIEW_SCHEDULED = "interview_scheduled", "Interview scheduled"
        INTERVIEWED = "interviewed", "Interviewed"
        SELECTED = "selected", "Selected"
        OFFER_ISSUED = "offer_issued", "Offer issued"
        OFFER_ACCEPTED = "offer_accepted", "Offer accepted"
        OFFER_REJECTED = "offer_rejected", "Offer rejected"
        HIRED = "hired", "Hired"
        REJECTED = "rejected", "Rejected"
        WITHDRAWN = "withdrawn", "Withdrawn"

    candidate = models.ForeignKey(Candidate, on_delete=models.PROTECT, related_name="applications")
    vacancy = models.ForeignKey(Vacancy, on_delete=models.PROTECT, related_name="applications")
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.SUBMITTED)
    resume = models.FileField(
        storage=private_employee_storage, upload_to=candidate_document_path, max_length=512
    )
    cover_letter = models.FileField(
        storage=private_employee_storage, upload_to=candidate_document_path, blank=True, max_length=512
    )
    cover_letter_text = models.TextField(blank=True)
    applied_at = models.DateTimeField(default=timezone.now)
    source = models.CharField(max_length=80, blank=True)

    class Meta:
        ordering = ["-applied_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["candidate", "vacancy"], name="application_candidate_vacancy_uniq"
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "status"], name="application_org_status_idx"),
            models.Index(fields=["organization", "applied_at"], name="application_org_applied_idx"),
        ]


class ApplicationEvent(TenantBoundModel):
    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="history")
    status = models.CharField(max_length=24, choices=Application.Status.choices)
    action = models.CharField(max_length=32)
    note = models.TextField(blank=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="recruitment_application_events",
    )

    class Meta:
        ordering = ["created_at"]


class CandidateScreening(TenantBoundModel):
    class Decision(models.TextChoices):
        PENDING = "pending", "Pending"
        PASS = "pass", "Pass"
        HOLD = "hold", "Hold"
        FAIL = "fail", "Fail"

    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="screenings")
    qualification_assessment = models.TextField(blank=True)
    experience_assessment = models.TextField(blank=True)
    skill_scores = models.JSONField(default=dict, blank=True)
    notes = models.TextField(blank=True)
    decision = models.CharField(max_length=12, choices=Decision.choices, default=Decision.PENDING)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="candidate_screenings"
    )

    class Meta:
        ordering = ["-created_at"]


class RecruitmentCriterion(TenantBoundModel):
    class Kind(models.TextChoices):
        SCREENING = "screening", "Candidate screening"
        INTERVIEW = "interview", "Interview scorecard"

    kind = models.CharField(max_length=16, choices=Kind.choices)
    code = models.SlugField(max_length=48)
    name = models.CharField(max_length=120)
    description = models.CharField(max_length=500, blank=True)
    weight = models.PositiveSmallIntegerField(default=1)
    required = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    sequence = models.PositiveSmallIntegerField(default=1)

    class Meta:
        ordering = ["kind", "sequence", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "kind", "code"],
                name="recruitment_criterion_org_code_uniq",
            ),
        ]


class Interview(TenantBoundModel):
    class InterviewType(models.TextChoices):
        PHONE = "phone", "Phone"
        VIDEO = "video", "Video"
        IN_PERSON = "in_person", "In person"
        TECHNICAL = "technical", "Technical"
        PANEL = "panel", "Panel"

    class Status(models.TextChoices):
        SCHEDULED = "scheduled", "Scheduled"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="interviews")
    stage = models.CharField(max_length=80, default="Interview")
    interview_type = models.CharField(max_length=16, choices=InterviewType.choices)
    scheduled_at = models.DateTimeField()
    location = models.CharField(max_length=180, blank=True)
    meeting_link = models.URLField(blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.SCHEDULED)

    class Meta:
        ordering = ["scheduled_at"]
        indexes = [models.Index(fields=["organization", "scheduled_at"], name="interview_org_date_idx")]


class InterviewPanelMember(TenantBoundModel):
    interview = models.ForeignKey(Interview, on_delete=models.CASCADE, related_name="panel_members")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="recruitment_panels")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["interview", "user"], name="interview_panel_member_uniq"),
        ]


class InterviewAssessment(TenantBoundModel):
    class Recommendation(models.TextChoices):
        STRONG_YES = "strong_yes", "Strong yes"
        YES = "yes", "Yes"
        HOLD = "hold", "Hold"
        NO = "no", "No"
        STRONG_NO = "strong_no", "Strong no"

    interview = models.ForeignKey(Interview, on_delete=models.CASCADE, related_name="assessments")
    assessor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="interview_assessments"
    )
    criterion_scores = models.JSONField(default=dict, blank=True)
    feedback = models.TextField(blank=True)
    recommendation = models.CharField(max_length=12, choices=Recommendation.choices)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["interview", "assessor"], name="interview_assessor_uniq"),
        ]


class RecruitmentApproval(TenantBoundModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    requisition = models.ForeignKey(
        JobRequisition, on_delete=models.CASCADE, null=True, blank=True, related_name="approvals"
    )
    offer = models.ForeignKey(
        "JobOffer", on_delete=models.CASCADE, null=True, blank=True, related_name="approvals"
    )
    sequence = models.PositiveSmallIntegerField()
    role_code = models.SlugField(max_length=40)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="recruitment_approvals",
    )
    comments = models.TextField(blank=True)
    acted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["sequence"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(requisition__isnull=False, offer__isnull=True)
                    | Q(requisition__isnull=True, offer__isnull=False)
                ),
                name="recruitment_approval_one_parent",
            ),
            models.UniqueConstraint(
                fields=["requisition", "sequence"], condition=Q(requisition__isnull=False),
                name="requisition_approval_sequence_uniq",
            ),
            models.UniqueConstraint(
                fields=["offer", "sequence"], condition=Q(offer__isnull=False),
                name="offer_approval_sequence_uniq",
            ),
        ]


class JobOffer(TenantBoundModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        AWAITING_APPROVAL = "awaiting_approval", "Awaiting approval"
        APPROVED = "approved", "Approved"
        ISSUED = "issued", "Issued"
        ACCEPTED = "accepted", "Accepted"
        REJECTED = "rejected", "Rejected"
        WITHDRAWN = "withdrawn", "Withdrawn"
        EXPIRED = "expired", "Expired"

    application = models.OneToOneField(Application, on_delete=models.PROTECT, related_name="offer")
    position = models.ForeignKey("departments.Position", on_delete=models.PROTECT, related_name="job_offers")
    department = models.ForeignKey("departments.Department", on_delete=models.PROTECT, related_name="job_offers")
    proposed_salary = models.DecimalField(max_digits=12, decimal_places=2)
    allowances = models.JSONField(default=list, blank=True)
    employment_type = models.CharField(max_length=16, choices=Employee.EmploymentType.choices)
    contract_duration = models.CharField(max_length=120, blank=True)
    start_date = models.DateField()
    reporting_manager = models.ForeignKey(
        "employees.Employee", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="offered_positions",
    )
    expires_at = models.DateField()
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.DRAFT)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_job_offers"
    )
    acceptance_token = models.UUIDField(default=uuid4, unique=True, editable=False)
    accepted_at = models.DateTimeField(null=True, blank=True)
    employee = models.OneToOneField(
        "employees.Employee", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="hiring_offer",
    )

    class Meta:
        ordering = ["-created_at"]


class OnboardingTemplate(TenantBoundModel):
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "name"], name="onboarding_template_name_uniq"),
        ]


class OnboardingTemplateTask(TenantBoundModel):
    template = models.ForeignKey(OnboardingTemplate, on_delete=models.CASCADE, related_name="tasks")
    title = models.CharField(max_length=180)
    description = models.TextField(blank=True)
    document_type = models.CharField(max_length=16, choices=ONBOARDING_DOCUMENT_TYPES, blank=True)
    required = models.BooleanField(default=True)
    sequence = models.PositiveSmallIntegerField(default=1)

    class Meta:
        ordering = ["sequence"]
        constraints = [
            models.UniqueConstraint(fields=["template", "sequence"], name="onboard_template_task_sequence_uniq"),
        ]


class Onboarding(TenantBoundModel):
    class Status(models.TextChoices):
        IN_PROGRESS = "in_progress", "In progress"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    offer = models.OneToOneField(JobOffer, on_delete=models.PROTECT, related_name="onboarding")
    template = models.ForeignKey(
        OnboardingTemplate, on_delete=models.PROTECT, related_name="onboardings"
    )
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.IN_PROGRESS)
    started_at = models.DateTimeField(default=timezone.now)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-started_at"]


class OnboardingTask(TenantBoundModel):
    onboarding = models.ForeignKey(Onboarding, on_delete=models.CASCADE, related_name="tasks")
    title = models.CharField(max_length=180)
    description = models.TextField(blank=True)
    document_type = models.CharField(max_length=16, choices=ONBOARDING_DOCUMENT_TYPES, blank=True)
    required = models.BooleanField(default=True)
    sequence = models.PositiveSmallIntegerField(default=1)
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="recruitment_onboarding_tasks",
    )
    due_date = models.DateField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["sequence"]


class OnboardingDocument(TenantBoundModel):
    class DocumentType(models.TextChoices):
        IDENTIFICATION = "identification", "Identity document"
        ACADEMIC = "academic", "Academic certificate"
        PROFESSIONAL = "professional", "Professional certificate"
        CONTRACT = "contract", "Employment contract"
        BANK = "bank", "Bank details"
        OTHER = "other", "Other"

    onboarding = models.ForeignKey(Onboarding, on_delete=models.CASCADE, related_name="documents")
    document_type = models.CharField(max_length=16, choices=ONBOARDING_DOCUMENT_TYPES)
    name = models.CharField(max_length=180)
    file = models.FileField(
        storage=private_employee_storage,
        upload_to=onboarding_document_path,
        max_length=512,
    )
    mime_type = models.CharField(max_length=120)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="recruitment_onboarding_documents",
    )

    class Meta:
        ordering = ["-created_at"]


class ProbationReview(TenantBoundModel):
    class Decision(models.TextChoices):
        PENDING = "pending", "Pending"
        CONFIRM = "confirm", "Confirm employment"
        EXTEND = "extend", "Extend probation"
        TERMINATE = "terminate", "Do not confirm"

    employee = models.OneToOneField(
        "employees.Employee", on_delete=models.PROTECT, related_name="probation_review"
    )
    start_date = models.DateField()
    end_date = models.DateField()
    duration_months = models.PositiveSmallIntegerField()
    supervisor = models.ForeignKey(
        "employees.Employee", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="probation_supervisees",
    )
    review_date = models.DateField()
    evaluation_comments = models.TextField(blank=True)
    decision = models.CharField(max_length=12, choices=Decision.choices, default=Decision.PENDING)
    extended_to = models.DateField(null=True, blank=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="probation_reviews",
    )


class RecruitmentNotification(TenantBoundModel):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="recruitment_notifications"
    )
    category = models.CharField(max_length=40)
    message = models.CharField(max_length=300)
    target_url = models.CharField(max_length=500, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
