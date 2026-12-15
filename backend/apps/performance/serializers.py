from decimal import Decimal
from datetime import date

from rest_framework import serializers

from apps.core.permissions import has_organization_permission
from apps.employees.models import Employee
from apps.performance.models import (
    Assessment, AssessmentRevision, Competency, CompetencyAssessment, CompetencyMapping,
    DevelopmentRecommendation, Feedback, KPI, Objective, PerformanceApprovalEvent,
    PerformanceCycle, PerformanceEvidence, PerformanceEvidencePolicy, PerformanceImprovementPlan,
    PerformanceNotification, PerformanceReminderPolicy, PerformanceWorkflowStage, PIPHistory,
    RatingScale,
)
from apps.permissions.models import Role


class TenantSerializer(serializers.ModelSerializer):
    class Meta:
        fields = "__all__"
        read_only_fields = ("id", "organization", "created_at", "updated_at")

    def validate(self, attrs):
        attrs = super().validate(attrs)
        organization = getattr(self.context.get("request"), "organization", None)
        if organization:
            for name, value in attrs.items():
                if hasattr(value, "organization_id") and value.organization_id != organization.pk:
                    raise serializers.ValidationError({name: "Related records must belong to this organization."})
        return attrs


def serializer_for(model):
    protected_fields = {
        PerformanceCycle: ("status",),
        Assessment: (
            "manager_rating", "manager_review", "reviewer", "submitted_at", "reviewed_at",
            "overall_rating", "status", "current_stage", "resume_stage", "approval_status",
        ),
        AssessmentRevision: ("author",),
        Feedback: ("author", "dedupe_key"),
        PerformanceEvidence: ("uploaded_by", "mime_type"),
        PIPHistory: ("actor",),
        PerformanceNotification: ("user",),
        PerformanceApprovalEvent: ("assessment", "stage", "stage_name", "actor", "decision", "comment", "rating", "acted_at"),
        KPI: ("achievement", "formula", "formula_explanation"),
        PerformanceImprovementPlan: ("created_by", "approver", "approved_at", "status"),
        PerformanceWorkflowStage: ("organization",),
        DevelopmentRecommendation: ("status", "review_comment"),
    }
    fields = {
        "model": model,
        "fields": "__all__",
        "read_only_fields": ("id", "organization", "created_at", "updated_at") + protected_fields.get(model, ()),
    }
    return type(
        f"{model.__name__}Serializer",
        (TenantSerializer,),
        {
            **({"file": serializers.FileField(use_url=False)} if model is PerformanceEvidence else {}),
            "Meta": type("Meta", (), fields),
        },
    )


BasePerformanceCycleSerializer = serializer_for(PerformanceCycle)
BaseObjectiveSerializer = serializer_for(Objective)
BaseKPISerializer = serializer_for(KPI)
AssessmentSerializer = serializer_for(Assessment)
AssessmentRevisionSerializer = serializer_for(AssessmentRevision)
CompetencySerializer = serializer_for(Competency)
CompetencyMappingSerializer = serializer_for(CompetencyMapping)
CompetencyAssessmentSerializer = serializer_for(CompetencyAssessment)
FeedbackSerializer = serializer_for(Feedback)
PerformanceEvidenceSerializer = serializer_for(PerformanceEvidence)
PIPHistorySerializer = serializer_for(PIPHistory)
DevelopmentRecommendationSerializer = serializer_for(DevelopmentRecommendation)
PerformanceNotificationSerializer = serializer_for(PerformanceNotification)
BasePerformanceWorkflowStageSerializer = serializer_for(PerformanceWorkflowStage)
PerformanceApprovalEventSerializer = serializer_for(PerformanceApprovalEvent)
BasePerformanceEvidencePolicySerializer = serializer_for(PerformanceEvidencePolicy)
BasePerformanceReminderPolicySerializer = serializer_for(PerformanceReminderPolicy)

BasePerformanceEvidenceSerializer = PerformanceEvidenceSerializer


class PerformanceEvidenceSerializer(BasePerformanceEvidenceSerializer):
    file = serializers.FileField(write_only=True)
    download_url = serializers.SerializerMethodField()
    employee_name = serializers.SerializerMethodField()
    cycle_name = serializers.CharField(source="cycle.name", read_only=True)

    def get_download_url(self, obj):
        return f"/api/v1/performance/evidence/{obj.pk}/download/"

    def get_employee_name(self, obj):
        return str(obj.employee)

    class Meta(BasePerformanceEvidenceSerializer.Meta):
        fields = "__all__"
        read_only_fields = BasePerformanceEvidenceSerializer.Meta.read_only_fields + (
            "original_filename", "file_size", "sha256", "scan_status", "archived_at", "deleted_at",
        )


class PerformanceWorkflowStageSerializer(BasePerformanceWorkflowStageSerializer):
    cycle_name = serializers.CharField(source="cycle.name", read_only=True)
    reviewer_name = serializers.SerializerMethodField()

    def get_reviewer_name(self, obj):
        return str(obj.reviewer_employee) if obj.reviewer_employee_id else None

    def validate(self, attrs):
        attrs = super().validate(attrs)
        request = self.context.get("request")
        organization = getattr(request, "organization", None)
        cycle = attrs.get("cycle", getattr(self.instance, "cycle", None))
        stage_type = attrs.get("stage_type", getattr(self.instance, "stage_type", None))
        reviewer = attrs.get("reviewer_employee", getattr(self.instance, "reviewer_employee", None))
        role_code = attrs.get("reviewer_role_code", getattr(self.instance, "reviewer_role_code", ""))
        sequence = attrs.get("sequence", getattr(self.instance, "sequence", 0))
        if not sequence:
            raise serializers.ValidationError({"sequence": "Approval stage sequence must be a positive number."})
        if organization and reviewer and reviewer.organization_id != organization.pk:
            raise serializers.ValidationError({"reviewer_employee": "Reviewer must belong to this organization."})
        if cycle and cycle.status not in {PerformanceCycle.Status.DRAFT, PerformanceCycle.Status.SCHEDULED}:
            raise serializers.ValidationError({"cycle": "Stages can only be configured before a cycle is activated."})
        assigned_stage = stage_type in {
            PerformanceWorkflowStage.Type.HR_REVIEW,
            PerformanceWorkflowStage.Type.FINAL_APPROVAL,
        }
        if assigned_stage and bool(reviewer) == bool(role_code):
            raise serializers.ValidationError("HR and final stages require exactly one reviewer employee or reviewer role.")
        if not assigned_stage and (reviewer or role_code):
            raise serializers.ValidationError("Self, line-manager, and department-head stages use their employee relationship for authorization.")
        if role_code:
            role = Role.objects.filter(code=role_code).first()
            if role is None or role.organization_id not in {None, organization.pk if organization else None}:
                raise serializers.ValidationError({"reviewer_role_code": "Choose a role available to this organization."})
        if self.instance and cycle and cycle.pk != self.instance.cycle_id:
            raise serializers.ValidationError({"cycle": "An approval stage cannot be moved to another cycle."})
        return attrs


class PerformanceEvidencePolicySerializer(BasePerformanceEvidencePolicySerializer):
    def validate(self, attrs):
        attrs = super().validate(attrs)
        maximum = attrs.get("max_file_size_bytes", getattr(self.instance, "max_file_size_bytes", 0))
        extensions = attrs.get("allowed_extensions", getattr(self.instance, "allowed_extensions", []))
        supported = {".pdf", ".jpg", ".jpeg", ".png", ".webp"}
        if not isinstance(extensions, list) or not extensions or any(
            not isinstance(value, str) or value.lower() not in supported for value in extensions
        ):
            raise serializers.ValidationError({"allowed_extensions": "Use a non-empty list of supported file extensions."})
        if maximum <= 0 or maximum > 10 * 1024 * 1024:
            raise serializers.ValidationError({"max_file_size_bytes": "File size must be between 1 byte and 10 MB."})
        return attrs


class PerformanceReminderPolicySerializer(BasePerformanceReminderPolicySerializer):
    def validate(self, attrs):
        attrs = super().validate(attrs)
        for field in ("self_reminder_days", "manager_reminder_days", "hr_reminder_days", "pip_review_reminder_days"):
            values = attrs.get(field, getattr(self.instance, field, []))
            if not isinstance(values, list) or any(
                not isinstance(value, int) or isinstance(value, bool) or value < 0 or value > 365
                for value in values
            ) or len(values) != len(set(values)):
                raise serializers.ValidationError({field: "Provide unique reminder offsets as whole days from 0 to 365."})
        return attrs


BaseCompetencyMappingSerializer = CompetencyMappingSerializer


class CompetencyMappingSerializer(BaseCompetencyMappingSerializer):
    competency_name = serializers.CharField(source="competency.name", read_only=True)
    position_name = serializers.CharField(source="position.title", read_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True)
    job_grade_name = serializers.CharField(source="job_grade.name", read_only=True)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        position = attrs.get("position", getattr(self.instance, "position", None))
        department = attrs.get("department", getattr(self.instance, "department", None))
        grade = attrs.get("job_grade", getattr(self.instance, "job_grade", None))
        if not any((position, department, grade)):
            raise serializers.ValidationError("Map a competency to a position, department, or job grade.")
        if position and department and position.department_id != department.pk:
            raise serializers.ValidationError({"department": "Selected position does not belong to this department."})
        return attrs

BaseCompetencyAssessmentSerializer = CompetencyAssessmentSerializer


class CompetencyAssessmentSerializer(BaseCompetencyAssessmentSerializer):
    competency_name = serializers.CharField(source="competency.name", read_only=True)
    employee_name = serializers.SerializerMethodField()
    cycle_name = serializers.CharField(source="assessment.cycle.name", read_only=True)

    def get_employee_name(self, obj):
        return str(obj.assessment.employee)


class ObjectiveSerializer(BaseObjectiveSerializer):
    employee_name = serializers.SerializerMethodField()
    cycle_name = serializers.CharField(source="cycle.name", read_only=True)
    is_self = serializers.SerializerMethodField()

    def get_employee_name(self, obj):
        return str(obj.employee) if obj.employee_id else None

    def get_is_self(self, obj):
        request = self.context.get("request")
        return bool(request and obj.employee_id and obj.employee.user_id == request.user.pk)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        employee = attrs.get("employee", getattr(self.instance, "employee", None))
        department = attrs.get("department", getattr(self.instance, "department", None))
        objective_type = attrs.get(
            "objective_type", getattr(self.instance, "objective_type", "individual")
        )
        if objective_type == "individual" and employee is None:
            raise serializers.ValidationError({"employee": "Individual objectives require an employee owner."})
        if objective_type in {"department", "team"} and department is None:
            raise serializers.ValidationError({"department": "Department and team objectives require a department."})
        if objective_type == "organization" and (employee is not None or department is not None):
            raise serializers.ValidationError({"employee": "Organization objectives cannot be assigned to an employee or department."})
        if employee is not None and department is not None and employee.department_id != department.pk:
            raise serializers.ValidationError({"department": "The employee must belong to the selected department."})
        parent = attrs.get("parent")
        if parent is not None and employee is not None and parent.employee_id != employee.pk:
            raise serializers.ValidationError({"parent": "A cascading objective must have the same owner."})
        cycle = attrs.get("cycle", getattr(self.instance, "cycle", None))
        if parent is not None and cycle is not None and parent.cycle_id != cycle.pk:
            raise serializers.ValidationError({"parent": "A cascading objective must use the same cycle."})
        ancestor = parent
        while ancestor is not None:
            if self.instance is not None and ancestor.pk == self.instance.pk:
                raise serializers.ValidationError({"parent": "Objective hierarchy cannot contain a cycle."})
            ancestor = ancestor.parent
        return attrs


class PerformanceCycleSerializer(BasePerformanceCycleSerializer):
    def validate(self, attrs):
        attrs = super().validate(attrs)
        minimum = attrs.get("minimum_360_responses", getattr(self.instance, "minimum_360_responses", 3))
        if minimum < 2:
            raise serializers.ValidationError({"minimum_360_responses": "At least two responses are required for anonymity."})
        self_weight = attrs.get("self_weight", getattr(self.instance, "self_weight", 40))
        manager_weight = attrs.get("manager_weight", getattr(self.instance, "manager_weight", 60))
        if self_weight + manager_weight != 100:
            raise serializers.ValidationError({"self_weight": "Self and manager rating weights must total 100."})
        organization = getattr(self.context.get("request"), "organization", None)
        departments = attrs.get("applicable_departments")
        if organization is not None and departments is not None and any(
            department.organization_id != organization.pk for department in departments
        ):
            raise serializers.ValidationError({"applicable_departments": "Departments must belong to this organization."})
        employee_groups = attrs.get("employee_groups", getattr(self.instance, "employee_groups", []))
        supported_groups = {value for value, _label in Employee.EmploymentType.choices}
        if not isinstance(employee_groups, list) or any(group not in supported_groups for group in employee_groups):
            raise serializers.ValidationError({
                "employee_groups": "Employee groups must be employment type codes from the existing employee model."
            })
        return attrs


class KPISerializer(BaseKPISerializer):
    objective_title = serializers.CharField(source="objective.title", read_only=True)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        target = attrs.get("target", getattr(self.instance, "target", None))
        if target is not None and target <= 0:
            raise serializers.ValidationError({"target": "KPI target must be greater than zero."})
        method = attrs.get("calculation_method", getattr(self.instance, "calculation_method", "higher_is_better"))
        target_max = attrs.get("target_max", getattr(self.instance, "target_max", None))
        if method == "target_range" and (target_max is None or target is None or target_max < target):
            raise serializers.ValidationError({"target_max": "A valid maximum is required for target-range KPIs."})
        score = attrs.get("manual_score", getattr(self.instance, "manual_score", None))
        if score is not None and method != "manual":
            raise serializers.ValidationError({"manual_score": "Manual scores are only valid for manually assessed KPIs."})
        if score is not None and not 0 <= score <= 100:
            raise serializers.ValidationError({"manual_score": "Manual score must be between 0 and 100."})
        actual = attrs.get("actual", getattr(self.instance, "actual", None))
        if actual is not None and actual < 0:
            raise serializers.ValidationError({"actual": "KPI actual results cannot be negative."})
        starts = attrs.get("effective_from", getattr(self.instance, "effective_from", None))
        ends = attrs.get("effective_to", getattr(self.instance, "effective_to", None))
        if starts and ends and ends < starts:
            raise serializers.ValidationError({"effective_to": "Effective end date must be on or after the start date."})
        return attrs


BaseAssessmentSerializer = AssessmentSerializer


class AssessmentSerializer(BaseAssessmentSerializer):
    employee_name = serializers.SerializerMethodField()
    cycle_name = serializers.CharField(source="cycle.name", read_only=True)
    current_stage_name = serializers.CharField(source="current_stage.name", read_only=True, allow_null=True)
    is_self = serializers.SerializerMethodField()

    def get_employee_name(self, obj):
        return str(obj.employee)

    def get_is_self(self, obj):
        request = self.context.get("request")
        return bool(request and obj.employee.user_id == request.user.pk)


BaseRatingScaleSerializer = serializer_for(RatingScale)


class RatingScaleSerializer(BaseRatingScaleSerializer):
    def validate(self, attrs):
        attrs = super().validate(attrs)
        minimum = attrs.get("minimum", getattr(self.instance, "minimum", None))
        maximum = attrs.get("maximum", getattr(self.instance, "maximum", None))
        if minimum is not None and maximum is not None and minimum >= maximum:
            raise serializers.ValidationError({"maximum": "Maximum must be greater than minimum."})
        levels = attrs.get("levels", getattr(self.instance, "levels", []))
        if not isinstance(levels, list) or any(not isinstance(level, dict) for level in levels):
            raise serializers.ValidationError({"levels": "Levels must be a list of objects."})
        values = []
        for level in levels:
            try:
                score = Decimal(str(level["value"]))
                label = level["label"]
            except (KeyError, TypeError, ValueError, ArithmeticError):
                raise serializers.ValidationError({"levels": "Each level requires a numeric value and text label."})
            if not isinstance(label, str) or not label.strip() or score < minimum or score > maximum:
                raise serializers.ValidationError({"levels": "Level labels must be non-empty and values must be within the configured range."})
            values.append(score)
        if len(values) != len(set(values)):
            raise serializers.ValidationError({"levels": "Rating values must be unique."})
        return attrs


BasePIPSerializer = serializer_for(PerformanceImprovementPlan)


class PerformanceImprovementPlanSerializer(BasePIPSerializer):
    employee_name = serializers.SerializerMethodField()
    cycle_name = serializers.CharField(source="cycle.name", read_only=True)

    def get_employee_name(self, obj):
        return str(obj.employee)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        starts = attrs.get("starts_on", getattr(self.instance, "starts_on", None))
        ends = attrs.get("ends_on", getattr(self.instance, "ends_on", None))
        if starts and ends and ends < starts:
            raise serializers.ValidationError({"ends_on": "End date must be on or after the start date."})
        goals = attrs.get("goals", getattr(self.instance, "goals", []))
        if not isinstance(goals, list):
            raise serializers.ValidationError({"goals": "Goals must be a list."})
        review_dates = attrs.get("review_dates", getattr(self.instance, "review_dates", []))
        if not isinstance(review_dates, list):
            raise serializers.ValidationError({"review_dates": "Review dates must be a list of ISO dates or date objects."})
        parsed_dates = []
        for item in review_dates:
            value = item.get("date") if isinstance(item, dict) else item
            if not isinstance(value, str):
                raise serializers.ValidationError({"review_dates": "Each review date must be YYYY-MM-DD or an object with a date field."})
            try:
                parsed_dates.append(date.fromisoformat(value))
            except ValueError:
                raise serializers.ValidationError({"review_dates": "Review dates must use YYYY-MM-DD."})
        if len(parsed_dates) != len(set(parsed_dates)):
            raise serializers.ValidationError({"review_dates": "Review dates must be unique."})
        return attrs


BaseDevelopmentRecommendationSerializer = DevelopmentRecommendationSerializer


class DevelopmentRecommendationSerializer(BaseDevelopmentRecommendationSerializer):
    employee_name = serializers.SerializerMethodField()
    cycle_name = serializers.CharField(source="cycle.name", read_only=True)

    def get_employee_name(self, obj):
        return str(obj.employee)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        organization = getattr(self.context.get("request"), "organization", None)
        gaps = attrs.get("competency_gaps")
        if organization is not None and gaps is not None and any(
            competency.organization_id != organization.pk for competency in gaps
        ):
            raise serializers.ValidationError({"competency_gaps": "Competencies must belong to this organization."})
        for field in ("required_skills", "recommended_subjects"):
            values = attrs.get(field, getattr(self.instance, field, []))
            if not isinstance(values, list) or any(not isinstance(value, str) or not value.strip() for value in values):
                raise serializers.ValidationError({field: "Provide a list of non-empty text values."})
        return attrs


class FeedbackReadSerializer(FeedbackSerializer):
    author = serializers.SerializerMethodField()
    recipient_name = serializers.SerializerMethodField()
    cycle_name = serializers.CharField(source="cycle.name", read_only=True)

    class Meta(FeedbackSerializer.Meta):
        fields = "__all__"

    def get_author(self, obj):
        request = self.context.get("request")
        if obj.anonymous and not (
            request and has_organization_permission(request.membership, "performance.feedback.identity")
        ):
            return None
        return str(obj.author_id)

    def get_recipient_name(self, obj):
        return str(obj.recipient)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data.pop("dedupe_key", None)
        request = self.context.get("request")
        may_identify = request and has_organization_permission(
            request.membership, "performance.feedback.identity"
        )
        if instance.anonymous and not may_identify:
            data.pop("created_at", None)
            data.pop("updated_at", None)
        return data
