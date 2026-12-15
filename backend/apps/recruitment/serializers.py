from django.contrib.auth import get_user_model
from rest_framework import serializers

from apps.accounts.models import Membership
from apps.core.permissions import has_organization_permission
from apps.departments.models import Department, JobGrade, Position, WorkLocation
from apps.employees.models import Employee
from apps.organizations.models import Organization
from apps.recruitment.models import (
    Application,
    ApplicationEvent,
    Candidate,
    CandidateScreening,
    Interview,
    InterviewAssessment,
    InterviewPanelMember,
    JobOffer,
    JobRequisition,
    OnboardingDocument,
    Onboarding,
    OnboardingTask,
    OnboardingTemplate,
    OnboardingTemplateTask,
    ProbationReview,
    RecruitmentApproval,
    RecruitmentCriterion,
    RecruitmentNotification,
    RecruitmentWorkflowStep,
    Vacancy,
)


def user_display(user):
    return " ".join(
        part for part in (user.first_name, user.last_name) if part
    ) or user.email


def employee_display(employee):
    return " ".join(part for part in (employee.first_name, employee.last_name) if part)


def validate_criterion_scores(value, kind, request):
    if not isinstance(value, dict):
        raise serializers.ValidationError("Scores must be an object keyed by configured criterion code.")
    if any(
        not isinstance(score, (int, float))
        or isinstance(score, bool)
        or score < 1
        or score > 5
        for score in value.values()
    ):
        raise serializers.ValidationError("Each criterion score must be a number from 1 to 5.")
    if request is None or not hasattr(request, "organization"):
        return value
    criteria = RecruitmentCriterion.objects.filter(
        organization=request.organization, kind=kind, is_active=True
    )
    configured = set(criteria.values_list("code", flat=True))
    if configured and set(value) - configured:
        raise serializers.ValidationError("Remove scores for criteria not configured by this organization.")
    required = set(criteria.filter(required=True).values_list("code", flat=True))
    if required - set(value):
        raise serializers.ValidationError(
            {"missing": sorted(required - set(value))}
        )
    return value


class OrganizationReferenceField(serializers.PrimaryKeyRelatedField):
    def get_queryset(self):
        queryset = super().get_queryset()
        request = self.context.get("request")
        if queryset is not None and request is not None and hasattr(request, "organization"):
            queryset = queryset.filter(organization_id=request.organization.pk)
        return queryset


class RecruitmentWorkflowStepSerializer(serializers.ModelSerializer):
    class Meta:
        model = RecruitmentWorkflowStep
        fields = ["id", "workflow", "sequence", "role_code"]
        read_only_fields = ["id"]


class JobRequisitionSerializer(serializers.ModelSerializer):
    department_name = serializers.CharField(source="department.name", read_only=True)
    position_title = serializers.CharField(source="position.title", read_only=True)
    requested_by_name = serializers.SerializerMethodField()

    department = OrganizationReferenceField(queryset=Department.objects.all())
    position = OrganizationReferenceField(queryset=Position.objects.all())
    job_grade = OrganizationReferenceField(queryset=JobGrade.objects.all(), required=False, allow_null=True)
    reporting_manager = OrganizationReferenceField(
        queryset=Employee.objects.all(), required=False, allow_null=True
    )
    vacancies = serializers.IntegerField(min_value=1, max_value=500)
    proposed_salary_min = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=0, required=False, allow_null=True
    )
    proposed_salary_max = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=0, required=False, allow_null=True
    )

    class Meta:
        model = JobRequisition
        fields = [
            "id", "title", "department", "department_name", "position", "position_title",
            "vacancies", "employment_type", "job_grade", "proposed_salary_min",
            "proposed_salary_max", "required_qualifications", "required_experience",
            "responsibilities", "justification", "requested_start_date", "reporting_manager",
            "requested_by_name", "status", "submitted_at", "created_at",
        ]
        read_only_fields = ["id", "status", "submitted_at", "created_at", "requested_by_name"]

    def get_fields(self):
        fields = super().get_fields()
        request = self.context.get("request")
        membership = getattr(request, "membership", None)
        if not membership or not has_organization_permission(membership, "recruitment.salary.read"):
            fields.pop("proposed_salary_min", None)
            fields.pop("proposed_salary_max", None)
        return fields

    def get_requested_by_name(self, obj):
        return user_display(obj.requested_by)

    def validate(self, attrs):
        department = attrs.get("department", getattr(self.instance, "department", None))
        position = attrs.get("position", getattr(self.instance, "position", None))
        if position and position.department_id and department and position.department_id != department.pk:
            raise serializers.ValidationError({"position": "Choose a position in the selected department."})
        minimum = attrs.get("proposed_salary_min", getattr(self.instance, "proposed_salary_min", None))
        maximum = attrs.get("proposed_salary_max", getattr(self.instance, "proposed_salary_max", None))
        if minimum is not None and maximum is not None and maximum < minimum:
            raise serializers.ValidationError({"proposed_salary_max": "Maximum salary must be at least the minimum."})
        return attrs


class VacancySerializer(serializers.ModelSerializer):
    department_name = serializers.CharField(source="department.name", read_only=True)
    position_title = serializers.CharField(source="position.title", read_only=True)
    application_count = serializers.IntegerField(read_only=True)
    work_location_record = OrganizationReferenceField(
        queryset=WorkLocation.objects.all(), required=False, allow_null=True
    )
    department = OrganizationReferenceField(queryset=Department.objects.all())
    position = OrganizationReferenceField(queryset=Position.objects.all())
    requisition = OrganizationReferenceField(
        queryset=JobRequisition.objects.all(), required=False, allow_null=True
    )

    class Meta:
        model = Vacancy
        fields = [
            "id", "requisition", "title", "department", "department_name", "position",
            "position_title", "job_description", "responsibilities", "qualifications",
            "experience_requirements", "required_skills", "employment_type", "work_location",
            "work_location_record", "application_deadline", "openings", "salary_range_visible",
            "salary_min", "salary_max", "status", "published_at", "application_count",
            "created_at",
        ]
        read_only_fields = ["id", "status", "published_at", "application_count", "created_at"]

    def get_fields(self):
        fields = super().get_fields()
        request = self.context.get("request")
        membership = getattr(request, "membership", None)
        if not membership or not has_organization_permission(membership, "recruitment.salary.read"):
            fields.pop("salary_min", None)
            fields.pop("salary_max", None)
        return fields

    def validate_required_skills(self, value):
        if not isinstance(value, list) or any(not isinstance(item, str) or len(item) > 100 for item in value):
            raise serializers.ValidationError("Provide a list of skill names, each no longer than 100 characters.")
        if len(value) > 50:
            raise serializers.ValidationError("No more than 50 required skills may be configured.")
        return [item.strip() for item in value if item.strip()]

    def validate(self, attrs):
        department = attrs.get("department", getattr(self.instance, "department", None))
        position = attrs.get("position", getattr(self.instance, "position", None))
        if position and position.department_id and department and position.department_id != department.pk:
            raise serializers.ValidationError({"position": "Choose a position in the selected department."})
        minimum = attrs.get("salary_min", getattr(self.instance, "salary_min", None))
        maximum = attrs.get("salary_max", getattr(self.instance, "salary_max", None))
        if minimum is not None and maximum is not None and maximum < minimum:
            raise serializers.ValidationError({"salary_max": "Maximum salary must be at least the minimum."})
        return attrs


class PublicVacancySerializer(serializers.ModelSerializer):
    department = serializers.CharField(source="department.name")
    organization = serializers.SerializerMethodField()

    class Meta:
        model = Vacancy
        fields = [
            "id", "title", "department", "job_description", "responsibilities",
            "qualifications", "experience_requirements", "required_skills", "employment_type",
            "work_location", "application_deadline", "openings", "salary_range_visible",
            "salary_min", "salary_max", "organization",
        ]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not instance.salary_range_visible:
            data.pop("salary_min", None)
            data.pop("salary_max", None)
        return data

    def get_organization(self, obj):
        return {
            "name": obj.organization.name,
            "logo": obj.organization.logo,
            "website": obj.organization.website,
        }


class CandidateSerializer(serializers.ModelSerializer):
    application_count = serializers.IntegerField(read_only=True)
    employee_id = serializers.UUIDField(read_only=True, allow_null=True)

    class Meta:
        model = Candidate
        fields = [
            "id", "full_name", "email", "phone", "address", "nationality", "education",
            "professional_qualifications", "work_experience", "skills", "employee_id",
            "application_count", "created_at",
        ]
        read_only_fields = ["id", "employee_id", "application_count", "created_at"]


class ApplicationEventSerializer(serializers.ModelSerializer):
    actor_name = serializers.SerializerMethodField()

    class Meta:
        model = ApplicationEvent
        fields = ["id", "status", "action", "note", "actor_name", "created_at"]

    def get_actor_name(self, obj):
        if not obj.actor_id:
            return "Candidate"
        return obj.actor.get_full_name() or obj.actor.email


class ApplicationSerializer(serializers.ModelSerializer):
    candidate_name = serializers.CharField(source="candidate.full_name", read_only=True)
    candidate_email = serializers.EmailField(source="candidate.email", read_only=True)
    vacancy_title = serializers.CharField(source="vacancy.title", read_only=True)
    department_name = serializers.CharField(source="vacancy.department.name", read_only=True)
    resume_name = serializers.SerializerMethodField()
    cover_letter_name = serializers.SerializerMethodField()
    history = ApplicationEventSerializer(many=True, read_only=True)

    class Meta:
        model = Application
        fields = [
            "id", "candidate", "candidate_name", "candidate_email", "vacancy", "vacancy_title",
            "department_name", "status", "resume_name", "cover_letter_name", "cover_letter_text",
            "applied_at", "source", "history",
        ]
        read_only_fields = fields

    def get_resume_name(self, obj):
        return obj.resume.name.rsplit("/", 1)[-1] if obj.resume else ""

    def get_cover_letter_name(self, obj):
        return obj.cover_letter.name.rsplit("/", 1)[-1] if obj.cover_letter else ""


class CandidateScreeningSerializer(serializers.ModelSerializer):
    actor_name = serializers.SerializerMethodField()
    application = OrganizationReferenceField(queryset=Application.objects.all())

    class Meta:
        model = CandidateScreening
        fields = [
            "id", "application", "qualification_assessment", "experience_assessment",
            "skill_scores", "notes", "decision", "actor_name", "created_at",
        ]
        read_only_fields = ["id", "actor_name", "created_at"]

    def validate_skill_scores(self, value):
        return validate_criterion_scores(
            value, RecruitmentCriterion.Kind.SCREENING, self.context.get("request")
        )

    def get_actor_name(self, obj):
        return obj.actor.get_full_name() or obj.actor.email


class InterviewSerializer(serializers.ModelSerializer):
    candidate_name = serializers.CharField(source="application.candidate.full_name", read_only=True)
    vacancy_title = serializers.CharField(source="application.vacancy.title", read_only=True)
    panel_member_ids = serializers.PrimaryKeyRelatedField(
        queryset=get_user_model().objects.all(), many=True, write_only=True, required=False
    )
    application = OrganizationReferenceField(queryset=Application.objects.all())
    panel_members = serializers.SerializerMethodField()

    class Meta:
        model = Interview
        fields = [
            "id", "application", "candidate_name", "vacancy_title", "stage",
            "interview_type", "scheduled_at", "location", "meeting_link", "status",
            "panel_member_ids", "panel_members",
        ]
        read_only_fields = ["id", "status", "panel_members"]

    def get_panel_members(self, obj):
        return [
            {"id": str(member.user_id), "name": user_display(member.user)}
            for member in obj.panel_members.select_related("user")
        ]

    def validate(self, attrs):
        application = attrs.get("application", getattr(self.instance, "application", None))
        if application and application.status in {
            Application.Status.REJECTED, Application.Status.WITHDRAWN, Application.Status.HIRED
        }:
            raise serializers.ValidationError({"application": "This application cannot be scheduled for interview."})
        request = self.context.get("request")
        members = attrs.get("panel_member_ids", [])
        if request and members:
            valid = Membership.objects.filter(
                organization_id=request.organization.pk,
                user_id__in=[member.pk for member in members],
                status=Membership.Status.ACTIVE,
            ).count()
            if valid != len(set(member.pk for member in members)):
                raise serializers.ValidationError({"panel_member_ids": "Panel members must be active organization users."})
        return attrs

    def create(self, validated_data):
        members = validated_data.pop("panel_member_ids", [])
        interview = super().create(validated_data)
        self._set_panel(interview, members)
        return interview

    def update(self, instance, validated_data):
        members = validated_data.pop("panel_member_ids", None)
        interview = super().update(instance, validated_data)
        if members is not None:
            self._set_panel(interview, members)
        return interview

    def _set_panel(self, interview, members):
        InterviewPanelMember.objects.filter(interview=interview).delete()
        InterviewPanelMember.objects.bulk_create([
            InterviewPanelMember(
                organization=interview.organization, interview=interview, user=member
            )
            for member in members
        ])


class InterviewAssessmentSerializer(serializers.ModelSerializer):
    assessor_name = serializers.SerializerMethodField()
    interview = OrganizationReferenceField(queryset=Interview.objects.all())

    class Meta:
        model = InterviewAssessment
        fields = [
            "id", "interview", "assessor_name", "criterion_scores", "feedback",
            "recommendation", "created_at",
        ]
        read_only_fields = ["id", "assessor_name", "created_at"]

    def validate_interview(self, value):
        request = self.context.get("request")
        if request and value.organization_id != request.organization.pk:
            raise serializers.ValidationError("Choose an interview from this organization.")
        return value

    def validate_criterion_scores(self, value):
        return validate_criterion_scores(
            value, RecruitmentCriterion.Kind.INTERVIEW, self.context.get("request")
        )

    def get_assessor_name(self, obj):
        return user_display(obj.assessor)


class RecruitmentApprovalSerializer(serializers.ModelSerializer):
    actor_name = serializers.SerializerMethodField()

    class Meta:
        model = RecruitmentApproval
        fields = ["id", "sequence", "role_code", "status", "actor_name", "comments", "acted_at"]

    def get_actor_name(self, obj):
        if not obj.actor_id:
            return ""
        return user_display(obj.actor)


class JobOfferSerializer(serializers.ModelSerializer):
    candidate_name = serializers.CharField(source="application.candidate.full_name", read_only=True)
    candidate_email = serializers.EmailField(source="application.candidate.email", read_only=True)
    position_title = serializers.CharField(source="position.title", read_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True)
    approvals = RecruitmentApprovalSerializer(many=True, read_only=True)
    employee_number = serializers.CharField(source="employee.employee_number", read_only=True)
    position = OrganizationReferenceField(queryset=Position.objects.all())
    department = OrganizationReferenceField(queryset=Department.objects.all())
    reporting_manager = OrganizationReferenceField(
        queryset=Employee.objects.all(), required=False, allow_null=True
    )
    application = OrganizationReferenceField(queryset=Application.objects.all())

    class Meta:
        model = JobOffer
        fields = [
            "id", "application", "candidate_name", "candidate_email", "position",
            "position_title", "department", "department_name", "proposed_salary",
            "allowances", "employment_type", "contract_duration", "start_date",
            "reporting_manager", "expires_at", "status", "approvals", "employee_number",
            "accepted_at", "created_at",
        ]
        read_only_fields = [
            "id", "status", "approvals", "employee_number", "accepted_at", "created_at",
        ]

    def validate_proposed_salary(self, value):
        if value < 0:
            raise serializers.ValidationError("Salary must not be negative.")
        return value

    def validate_allowances(self, value):
        if not isinstance(value, list) or len(value) > 30:
            raise serializers.ValidationError("Provide no more than 30 allowance entries.")
        for item in value:
            if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                raise serializers.ValidationError("Each allowance must include a name.")
            if len(item["name"]) > 120:
                raise serializers.ValidationError("Allowance names must be no longer than 120 characters.")
        return value

    def get_fields(self):
        fields = super().get_fields()
        request = self.context.get("request")
        membership = getattr(request, "membership", None)
        allowed = membership and (
            has_organization_permission(membership, "recruitment.salary.read")
            or has_organization_permission(membership, "recruitment.salary.manage")
        )
        if not allowed:
            fields.pop("proposed_salary", None)
            fields.pop("allowances", None)
        return fields

    def validate(self, attrs):
        application = attrs.get("application", getattr(self.instance, "application", None))
        if application and application.status not in {
            Application.Status.SELECTED, Application.Status.OFFER_ISSUED,
            Application.Status.OFFER_REJECTED,
        }:
            raise serializers.ValidationError({"application": "Only selected candidates can receive an offer."})
        return attrs


class OnboardingTemplateSerializer(serializers.ModelSerializer):
    class Meta:
        model = OnboardingTemplate
        fields = ["id", "name", "description", "is_active", "created_at"]
        read_only_fields = ["id", "created_at"]


class OnboardingTemplateTaskSerializer(serializers.ModelSerializer):
    class Meta:
        model = OnboardingTemplateTask
        fields = ["id", "template", "title", "description", "document_type", "required", "sequence"]
        read_only_fields = ["id"]


class OnboardingTaskSerializer(serializers.ModelSerializer):
    assignee_name = serializers.SerializerMethodField()

    class Meta:
        model = OnboardingTask
        fields = [
            "id", "onboarding", "title", "description", "document_type", "required", "sequence",
            "assigned_to", "assignee_name", "due_date", "completed_at", "notes",
        ]
        read_only_fields = [
            "id", "onboarding", "title", "description", "document_type",
            "required", "sequence", "completed_at",
        ]

    def validate_assigned_to(self, value):
        request = self.context.get("request")
        if value is not None and request and not Membership.objects.filter(
            organization_id=request.organization.pk,
            user_id=value.pk,
            status=Membership.Status.ACTIVE,
        ).exists():
            raise serializers.ValidationError("Choose an active member of this organization.")
        return value

    def get_assignee_name(self, obj):
        if not obj.assigned_to_id:
            return ""
        return user_display(obj.assigned_to)


class OnboardingSerializer(serializers.ModelSerializer):
    candidate_name = serializers.CharField(source="offer.application.candidate.full_name", read_only=True)
    vacancy_title = serializers.CharField(source="offer.application.vacancy.title", read_only=True)
    tasks = OnboardingTaskSerializer(many=True, read_only=True)
    documents = serializers.SerializerMethodField()
    employee_number = serializers.CharField(source="offer.employee.employee_number", read_only=True)

    class Meta:
        model = Onboarding
        fields = [
            "id", "offer", "candidate_name", "vacancy_title", "template", "status",
            "started_at", "completed_at", "tasks", "employee_number",
            "documents",
        ]
        read_only_fields = fields

    def get_documents(self, obj):
        return OnboardingDocumentSerializer(obj.documents.all(), many=True).data


class OnboardingDocumentSerializer(serializers.ModelSerializer):
    file_name = serializers.SerializerMethodField()
    file = serializers.FileField(write_only=True)
    onboarding = OrganizationReferenceField(queryset=Onboarding.objects.all())

    class Meta:
        model = OnboardingDocument
        fields = ["id", "onboarding", "document_type", "name", "file", "file_name", "mime_type", "created_at"]
        read_only_fields = ["id", "file_name", "mime_type", "created_at"]

    def validate_onboarding(self, value):
        request = self.context.get("request")
        if request and value.organization_id != request.organization.pk:
            raise serializers.ValidationError("Choose onboarding in this organization.")
        return value

    def get_file_name(self, obj):
        return obj.file.name.rsplit("/", 1)[-1] if obj.file else ""


class RecruitmentCriterionSerializer(serializers.ModelSerializer):
    class Meta:
        model = RecruitmentCriterion
        fields = ["id", "kind", "code", "name", "description", "weight", "required", "is_active", "sequence"]
        read_only_fields = ["id"]

    def validate_weight(self, value):
        if value < 1 or value > 100:
            raise serializers.ValidationError("Criterion weight must be between 1 and 100.")
        return value


class ProbationReviewSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.first_name", read_only=True)
    employee_last_name = serializers.CharField(source="employee.last_name", read_only=True)
    supervisor_name = serializers.SerializerMethodField()

    employee = OrganizationReferenceField(queryset=Employee.objects.all())
    supervisor = OrganizationReferenceField(
        queryset=Employee.objects.all(), required=False, allow_null=True
    )

    class Meta:
        model = ProbationReview
        fields = [
            "id", "employee", "employee_name", "employee_last_name", "start_date",
            "end_date", "duration_months", "supervisor", "supervisor_name", "review_date",
            "evaluation_comments", "decision", "extended_to", "actor",
        ]
        read_only_fields = ["id", "actor"]

    def get_supervisor_name(self, obj):
        if not obj.supervisor_id:
            return ""
        return employee_display(obj.supervisor)

    def validate(self, attrs):
        start = attrs.get("start_date", getattr(self.instance, "start_date", None))
        end = attrs.get("end_date", getattr(self.instance, "end_date", None))
        if start and end and end < start:
            raise serializers.ValidationError({"end_date": "Probation end date must not precede its start."})
        if attrs.get("decision") == ProbationReview.Decision.EXTEND and not attrs.get(
            "extended_to", getattr(self.instance, "extended_to", None)
        ):
            raise serializers.ValidationError({"extended_to": "Provide the authorized extension end date."})
        return attrs


class RecruitmentNotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = RecruitmentNotification
        fields = ["id", "category", "message", "target_url", "read_at", "created_at"]
        read_only_fields = ["id", "category", "message", "target_url", "created_at"]


class PublicApplicationSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=180)
    email = serializers.EmailField()
    phone = serializers.CharField(max_length=40, required=False, allow_blank=True)
    address = serializers.CharField(max_length=350, required=False, allow_blank=True)
    nationality = serializers.CharField(max_length=80, required=False, allow_blank=True)
    cover_letter_text = serializers.CharField(max_length=8000, required=False, allow_blank=True)
    resume = serializers.FileField()
    cover_letter = serializers.FileField(required=False, allow_null=True)
    website = serializers.CharField(required=False, allow_blank=True, write_only=True, max_length=200)

    def validate_full_name(self, value):
        if len(value.strip().split()) < 2:
            raise serializers.ValidationError("Enter your first and last name.")
        return value.strip()


class PublicOfferResponseSerializer(serializers.Serializer):
    response = serializers.ChoiceField(choices=["accepted", "rejected"])
    comments = serializers.CharField(required=False, allow_blank=True, max_length=2000)
