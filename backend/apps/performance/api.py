import csv
import hashlib
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import PurePath
from uuid import UUID

from django.db import IntegrityError, transaction
from django.db.models import Avg, Case, Count, DecimalField, Exists, F, IntegerField, OuterRef, Q, Subquery, Value, When
from django.http import FileResponse, HttpResponse
from django.utils import timezone
from rest_framework import filters
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import ModelViewSet

from apps.audit.services import record_audit_event
from apps.core.permissions import IsOrganizationMember, has_organization_permission
from apps.core.uploads import validate_private_upload
from apps.departments.models import Department
from apps.employees.models import Employee
from apps.performance.models import (
    Assessment, AssessmentRevision, Competency, CompetencyAssessment, CompetencyMapping,
    DevelopmentRecommendation, Feedback, KPI, Objective, PerformanceCycle, PerformanceEvidence,
    PerformanceApprovalEvent, PerformanceEvidencePolicy, PerformanceImprovementPlan,
    PerformanceNotification, PerformanceReminderPolicy, PerformanceWorkflowStage,
    PIPHistory, RatingScale,
)
from apps.performance.serializers import (
    AssessmentRevisionSerializer, AssessmentSerializer, CompetencyAssessmentSerializer,
    CompetencyMappingSerializer, CompetencySerializer, DevelopmentRecommendationSerializer,
    FeedbackReadSerializer, FeedbackSerializer, KPISerializer, ObjectiveSerializer,
    PerformanceApprovalEventSerializer, PerformanceCycleSerializer, PerformanceEvidencePolicySerializer,
    PerformanceEvidenceSerializer, PerformanceImprovementPlanSerializer,
    PerformanceNotificationSerializer, PerformanceReminderPolicySerializer,
    PerformanceWorkflowStageSerializer, PIPHistorySerializer, RatingScaleSerializer,
)
from apps.performance.services import (
    audit_scheduled_evidence_change,
    inspect_performance_upload,
    notify_current_approval_stage,
    performance_evidence_policy,
    training_recommendation_payloads,
)
from apps.performance.workflow import act_on_stage, enabled_stages, next_stage


def allowed(request, *codes):
    return any(has_organization_permission(request.membership, code) for code in codes)


def caller_employee(request):
    return Employee.objects.filter(organization=request.organization, user=request.user).first()


def validate_rating(organization, value):
    if value in (None, ""):
        raise ValidationError({"rating": "A rating is required."})
    try:
        rating = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError({"rating": "Enter a valid numeric rating."})
    if not rating.is_finite():
        raise ValidationError({"rating": "Enter a finite numeric rating."})
    scales = RatingScale.objects.filter(organization=organization)
    if scales.exists():
        if not scales.filter(minimum__lte=rating, maximum__gte=rating).exists():
            raise ValidationError({"rating": "Rating is outside the configured scale."})
    elif not Decimal("1") <= rating <= Decimal("5"):
        raise ValidationError({"rating": "Rating must be between 1 and 5."})


class PerformanceAccess:
    def check_permission(self, request, write=False, *extra):
        required = ("performance.manage",) if write else ("performance.read", "performance.manage", "performance.read.all")
        if not allowed(request, *(required + extra)):
            raise PermissionDenied("You do not have permission to perform this performance operation.")

    def scope_employees(self, request, queryset):
        if allowed(request, "performance.read.all", "performance.manage"):
            return queryset
        me = caller_employee(request)
        if me is None:
            return queryset.none()
        department_ids = Department.objects.filter(
            organization=request.organization, manager=me,
        ).values("pk")
        return queryset.filter(
            Q(pk=me.pk) | Q(manager_id=me.pk) | Q(department_id__in=department_ids)
        ).distinct()

    def scope_employee_relation(self, request, queryset, relation):
        if allowed(request, "performance.read.all", "performance.manage"):
            return queryset
        me = caller_employee(request)
        if me is None:
            return queryset.none()
        department_ids = Department.objects.filter(
            organization=request.organization, manager=me,
        ).values("pk")
        return queryset.filter(
            Q(**{f"{relation}__user": request.user})
            | Q(**{f"{relation}__manager_id": me.pk})
            | Q(**{f"{relation}__department_id__in": department_ids})
        ).distinct()


class PerformanceViewSet(PerformanceAccess, ModelViewSet):
    permission_classes = [IsAuthenticated, IsOrganizationMember]
    http_method_names = ["get", "post", "put", "patch", "head", "options"]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = []
    field_filters = {}
    permission_for_action = {}
    relation = None

    def get_queryset(self):
        self.check_permission(self.request)
        qs = self.queryset.filter(organization=self.request.organization)
        if self.relation:
            qs = self.scope_employee_relation(self.request, qs, self.relation)
        elif self.queryset.model is Employee:
            qs = self.scope_employees(self.request, qs)
        return qs

    def filter_queryset(self, queryset):
        queryset = super().filter_queryset(queryset)
        for parameter, field in self.field_filters.items():
            value = self.request.query_params.get(parameter)
            if not value:
                continue
            if parameter in {"cycle", "department", "branch", "position", "employee", "manager"}:
                try:
                    value = str(UUID(value))
                except (ValueError, TypeError, AttributeError):
                    raise ValidationError({parameter: "Provide a valid record UUID."})
            queryset = queryset.filter(**{field: value})
        return queryset

    def create(self, request, *args, **kwargs):
        self.check_permission(request, True)
        return super().create(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        self.check_permission(request, True)
        return super().update(request, *args, **kwargs)

    def partial_update(self, request, *args, **kwargs):
        self.check_permission(request, True)
        return super().partial_update(request, *args, **kwargs)

    def perform_create(self, serializer):
        serializer.save(organization=self.request.organization)
        record_audit_event(request=self.request, action="create", entity_type=serializer.instance._meta.label, object_id=serializer.instance.pk)

    def perform_update(self, serializer):
        serializer.save()
        record_audit_event(
            request=self.request, action="update", entity_type=serializer.instance._meta.label,
            object_id=serializer.instance.pk,
        )


class PerformanceCycleViewSet(PerformanceViewSet):
    queryset = PerformanceCycle.objects.all()
    serializer_class = PerformanceCycleSerializer
    search_fields = ["name", "description"]
    field_filters = {"status": "status"}

    @action(detail=True, methods=["post"])
    def schedule(self, request, pk=None):
        self.check_permission(request, True)
        cycle = self.get_object()
        if cycle.status != PerformanceCycle.Status.DRAFT:
            raise ValidationError({"status": "Only draft cycles may be scheduled."})
        cycle.status = PerformanceCycle.Status.SCHEDULED
        cycle.save(update_fields=["status", "updated_at"])
        record_audit_event(request=request, action="schedule", entity_type="performance.PerformanceCycle", object_id=cycle.pk)
        return Response(self.get_serializer(cycle).data)

    @action(detail=True, methods=["post"])
    def activate(self, request, pk=None):
        self.check_permission(request, True)
        cycle = self.get_object()
        if cycle.status not in {PerformanceCycle.Status.DRAFT, PerformanceCycle.Status.SCHEDULED}:
            raise ValidationError({"status": "Only draft or scheduled cycles may be activated."})
        configured_stages = PerformanceWorkflowStage.objects.filter(
            organization=request.organization, cycle=cycle,
        ).exists()
        cycle_stages = enabled_stages(cycle)
        if configured_stages and not cycle_stages:
            raise ValidationError({"stages": "Enable at least one approval stage before activating this cycle."})
        self_stages = [
            stage for stage in cycle_stages
            if stage.stage_type == PerformanceWorkflowStage.Type.SELF_ASSESSMENT
        ]
        if len(self_stages) > 1 or (self_stages and cycle_stages[0].pk != self_stages[0].pk):
            raise ValidationError({
                "stages": "Use at most one employee self-assessment stage, and place it first.",
            })
        with transaction.atomic():
            cycle.status = PerformanceCycle.Status.ACTIVE
            cycle.save(update_fields=["status", "updated_at"])
            first_stage = cycle_stages[0] if cycle_stages else None
            employees = Employee.objects.filter(
                organization=request.organization,
                status=Employee.Status.ACTIVE,
            ).select_related("user")
            department_ids = list(cycle.applicable_departments.values_list("pk", flat=True))
            if department_ids:
                employees = employees.filter(department_id__in=department_ids)
            if cycle.employee_groups:
                employees = employees.filter(employment_type__in=cycle.employee_groups)
            for employee in employees.iterator():
                assessment, _created = Assessment.objects.get_or_create(
                    organization=request.organization,
                    cycle=cycle,
                    employee=employee,
                    defaults={
                        "reviewer": employee.manager,
                        "current_stage": first_stage,
                        "approval_status": (
                            Assessment.ApprovalStatus.IN_PROGRESS if first_stage
                            else Assessment.ApprovalStatus.NOT_CONFIGURED
                        ),
                    },
                )
                if first_stage and assessment.current_stage_id is None and assessment.status == Assessment.Status.DRAFT:
                    assessment.current_stage = first_stage
                    assessment.approval_status = Assessment.ApprovalStatus.IN_PROGRESS
                    assessment.save(update_fields=["current_stage", "approval_status", "updated_at"])
                if employee.user_id:
                    PerformanceNotification.objects.get_or_create(
                        organization=request.organization,
                        user=employee.user,
                        category="cycle_started",
                        object_id=assessment.pk,
                        defaults={
                            "message": f"Your self-assessment for {cycle.name} is ready.",
                            "target_url": "/performance",
                        },
                    )
        record_audit_event(request=request, action="activate", entity_type="performance.PerformanceCycle", object_id=cycle.pk)
        return Response(self.get_serializer(cycle).data)

    @action(detail=True, methods=["post"])
    def close(self, request, pk=None):
        self.check_permission(request, True)
        cycle = self.get_object()
        if cycle.status != PerformanceCycle.Status.ACTIVE:
            raise ValidationError({"status": "Only active cycles may be closed."})
        cycle.status = PerformanceCycle.Status.CLOSED
        cycle.save(update_fields=["status", "updated_at"])
        record_audit_event(request=request, action="close", entity_type="performance.PerformanceCycle", object_id=cycle.pk)
        return Response(self.get_serializer(cycle).data)

    @action(detail=True, methods=["post"])
    def complete(self, request, pk=None):
        self.check_permission(request, True)
        cycle = self.get_object()
        if cycle.status != PerformanceCycle.Status.CLOSED:
            raise ValidationError({"status": "Only closed cycles may be completed."})
        if cycle.assessments.exclude(status=Assessment.Status.COMPLETED).exists():
            raise ValidationError({"status": "All assessments must be completed before closing the cycle."})
        cycle.status = PerformanceCycle.Status.COMPLETED
        cycle.save(update_fields=["status", "updated_at"])
        record_audit_event(request=request, action="complete", entity_type="performance.PerformanceCycle", object_id=cycle.pk)
        return Response(self.get_serializer(cycle).data)

    @action(detail=True, methods=["post"])
    def archive(self, request, pk=None):
        self.check_permission(request, True)
        cycle = self.get_object()
        if cycle.status not in {PerformanceCycle.Status.CLOSED, PerformanceCycle.Status.COMPLETED}:
            raise ValidationError({"status": "Only closed or completed cycles may be archived."})
        cycle.status = PerformanceCycle.Status.ARCHIVED
        cycle.save(update_fields=["status", "updated_at"])
        record_audit_event(request=request, action="archive", entity_type="performance.PerformanceCycle", object_id=cycle.pk)
        return Response(self.get_serializer(cycle).data)


class PerformanceWorkflowStageViewSet(PerformanceViewSet):
    queryset = PerformanceWorkflowStage.objects.select_related("cycle", "reviewer_employee").all()
    serializer_class = PerformanceWorkflowStageSerializer
    search_fields = ["name", "reviewer_role_code", "cycle__name"]
    field_filters = {"cycle": "cycle_id", "enabled": "enabled"}

    def perform_create(self, serializer):
        cycle = serializer.validated_data["cycle"]
        if cycle.organization_id != self.request.organization.pk:
            raise ValidationError({"cycle": "Cycle must belong to this organization."})
        if cycle.status not in {PerformanceCycle.Status.DRAFT, PerformanceCycle.Status.SCHEDULED}:
            raise ValidationError({"cycle": "Approval stages can only be configured before activation."})
        super().perform_create(serializer)

    def perform_update(self, serializer):
        cycle = serializer.instance.cycle
        if cycle.status not in {PerformanceCycle.Status.DRAFT, PerformanceCycle.Status.SCHEDULED}:
            raise ValidationError({"cycle": "Approval stages are locked after cycle activation."})
        super().perform_update(serializer)


class PerformanceApprovalEventViewSet(PerformanceViewSet):
    queryset = PerformanceApprovalEvent.objects.select_related(
        "assessment", "assessment__employee", "stage", "actor",
    ).all()
    serializer_class = PerformanceApprovalEventSerializer
    relation = "assessment__employee"
    http_method_names = ["get", "head", "options"]
    search_fields = ["stage_name", "comment", "assessment__employee__first_name", "assessment__employee__last_name"]
    field_filters = {"cycle": "assessment__cycle_id", "employee": "assessment__employee_id"}


class ObjectiveViewSet(PerformanceViewSet):
    queryset = Objective.objects.select_related("employee", "cycle", "parent").all()
    serializer_class = ObjectiveSerializer
    search_fields = ["title", "description", "employee__first_name", "employee__last_name"]
    field_filters = {
        "cycle": "cycle_id",
        "employee": "employee_id",
        "department": "department_id",
        "status": "status",
    }

    def get_queryset(self):
        self.check_permission(self.request)
        queryset = self.queryset.filter(organization=self.request.organization)
        if allowed(self.request, "performance.manage", "performance.read.all"):
            return queryset
        me = caller_employee(self.request)
        if me is None:
            return queryset.none()
        managed_departments = Department.objects.filter(
            organization=self.request.organization, manager=me
        ).values("pk")
        return queryset.filter(
            Q(employee=me)
            | Q(employee__manager=me)
            | Q(assigned_manager=me)
            | Q(department_id__in=managed_departments)
        ).distinct()

    def perform_create(self, serializer):
        employee = serializer.validated_data.get("employee")
        if employee and not self._may_manage_employee(employee):
            raise PermissionDenied("Objectives may only be managed for yourself or a direct report.")
        department = serializer.validated_data.get("department")
        me = caller_employee(self.request)
        if not allowed(self.request, "performance.manage") and (
            department is None or me is None
            or not Department.objects.filter(pk=department.pk, manager=me).exists()
        ):
            raise PermissionDenied("Department managers may only create objectives for their department.")
        if employee is None and not department and not allowed(self.request, "performance.manage"):
            raise PermissionDenied("Organization-level objectives require performance management permission.")
        if serializer.validated_data.get("status") == Objective.Status.COMPLETED:
            raise ValidationError({"status": "Objectives cannot be created as completed."})
        super().perform_create(serializer)

    def create(self, request, *args, **kwargs):
        self.check_permission(request)
        return super(PerformanceViewSet, self).create(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        self.check_permission(request)
        instance = self.get_object()
        if not self._may_manage_objective(instance):
            raise PermissionDenied("You may only update your objectives or those of direct reports.")
        return super(PerformanceViewSet, self).update(request, *args, **kwargs)

    def partial_update(self, request, *args, **kwargs):
        self.check_permission(request)
        instance = self.get_object()
        if not self._may_manage_objective(instance):
            raise PermissionDenied("You may only update your objectives or those of direct reports.")
        return super(PerformanceViewSet, self).partial_update(request, *args, **kwargs)

    def perform_update(self, serializer):
        original = self.get_object()
        employee = serializer.validated_data.get("employee", original.employee)
        if (employee.pk if employee else None) != original.employee_id:
            raise ValidationError({"employee": "Objective ownership cannot be changed."})
        if serializer.validated_data.get("cycle", original.cycle).pk != original.cycle_id:
            raise ValidationError({"cycle": "Objective cycle cannot be changed."})
        department = serializer.validated_data.get("department", original.department)
        if (department.pk if department else None) != original.department_id:
            raise ValidationError({"department": "Objective department cannot be changed."})
        if serializer.validated_data.get("status") == Objective.Status.COMPLETED:
            if not allowed(self.request, "performance.manage", "performance.review.all"):
                raise PermissionDenied("Only an authorized reviewer may confirm objective completion.")
            if not original.evidence.exists():
                raise ValidationError({"status": "Attach supporting evidence before confirming completion."})
        super().perform_update(serializer)

    def _may_manage_employee(self, employee):
        me = caller_employee(self.request)
        return allowed(self.request, "performance.manage") or employee.user_id == self.request.user.pk or (
            me is not None and (
                employee.manager_id == me.pk
                or Department.objects.filter(pk=employee.department_id, manager=me).exists()
            )
        )

    def _may_manage_objective(self, objective):
        if allowed(self.request, "performance.manage"):
            return True
        me = caller_employee(self.request)
        return bool(
            me and (
                (objective.employee_id and objective.employee.user_id == self.request.user.pk)
                or (objective.employee_id and objective.employee.manager_id == me.pk)
                or objective.assigned_manager_id == me.pk
                or (objective.department_id and Department.objects.filter(
                    pk=objective.department_id, manager=me
                ).exists())
            )
        )


class KPIViewSet(PerformanceViewSet):
    queryset = KPI.objects.select_related("objective", "objective__employee").all()
    serializer_class = KPISerializer
    search_fields = ["name", "description", "category", "objective__title"]
    field_filters = {
        "cycle": "objective__cycle_id",
        "employee": "objective__employee_id",
        "department": "objective__department_id",
        "status": "objective__status",
    }

    def get_queryset(self):
        self.check_permission(self.request)
        queryset = self.queryset.filter(organization=self.request.organization)
        if allowed(self.request, "performance.manage", "performance.read.all"):
            return queryset
        me = caller_employee(self.request)
        if me is None:
            return queryset.none()
        managed_departments = Department.objects.filter(
            organization=self.request.organization, manager=me
        ).values("pk")
        return queryset.filter(
            Q(objective__employee=me)
            | Q(objective__employee__manager=me)
            | Q(objective__assigned_manager=me)
            | Q(objective__department_id__in=managed_departments)
        ).distinct()

    def update(self, request, *args, **kwargs):
        return self.partial_update(request, *args, **kwargs)

    def partial_update(self, request, *args, **kwargs):
        self.check_permission(request)
        instance = self.get_object()
        employee = instance.objective.employee
        manager = caller_employee(request)
        can_manage = allowed(request, "performance.manage")
        may_update = can_manage or employee.user_id == request.user.pk or (
            manager is not None and (
                employee.manager_id == manager.pk
                or Department.objects.filter(pk=employee.department_id, manager=manager).exists()
            )
        )
        if not may_update:
            raise PermissionDenied("You may only update KPIs for yourself or a direct report.")
        if not can_manage and set(request.data) - {"actual"}:
            raise PermissionDenied("Employees and managers may update only the KPI actual result.")
        if "manual_score" in request.data and not allowed(request, "performance.review.all"):
            raise PermissionDenied("Only authorized performance reviewers may assign a manual score.")
        serializer = self.get_serializer(instance, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        updated = serializer.save()
        record_audit_event(request=request, action="update", entity_type="performance.KPI", object_id=updated.pk)
        return Response(self.get_serializer(updated).data)


class RatingScaleViewSet(PerformanceViewSet):
    queryset = RatingScale.objects.all()
    serializer_class = RatingScaleSerializer
    search_fields = ["name"]


class AssessmentViewSet(PerformanceViewSet):
    queryset = Assessment.objects.select_related("employee", "cycle", "reviewer").all()
    serializer_class = AssessmentSerializer
    relation = "employee"
    http_method_names = ["get", "post", "head", "options"]
    search_fields = ["employee__first_name", "employee__last_name", "employee__employee_number", "cycle__name"]
    field_filters = {
        "cycle": "cycle_id",
        "employee": "employee_id",
        "department": "employee__department_id",
        "branch": "employee__branch_id",
        "position": "employee__position_id",
        "manager": "employee__manager_id",
        "status": "status",
    }

    def perform_create(self, serializer):
        employee = serializer.validated_data["employee"]
        cycle = serializer.validated_data["cycle"]
        if employee.user_id != self.request.user.pk and not self._is_manager_of(employee) and not allowed(self.request, "performance.manage", "performance.review.all"):
            raise PermissionDenied("You can only create an assessment for yourself or a direct report.")
        stage = next(iter(enabled_stages(cycle)), None)
        workflow_configured = PerformanceWorkflowStage.objects.filter(
            organization=self.request.organization, cycle=cycle,
        ).exists()
        if employee.user_id == self.request.user.pk:
            values = serializer.validated_data
            if values.get("self_rating") is not None:
                validate_rating(self.request.organization, values["self_rating"])
            serializer.save(
                organization=self.request.organization, status=Assessment.Status.DRAFT,
                manager_rating=None, manager_review="", reviewer=None, reviewed_at=None,
                current_stage=stage,
                approval_status=(
                    Assessment.ApprovalStatus.IN_PROGRESS
                    if workflow_configured and stage
                    else Assessment.ApprovalStatus.NOT_CONFIGURED
                ),
            )
            record_audit_event(request=self.request, action="create", entity_type="performance.Assessment", object_id=serializer.instance.pk)
            return
        serializer.save(
            organization=self.request.organization,
            status=Assessment.Status.DRAFT,
            self_rating=None,
            manager_rating=None,
            self_assessment="",
            manager_review="",
            reviewer=employee.manager,
            submitted_at=None,
            reviewed_at=None,
            current_stage=stage,
            approval_status=(
                Assessment.ApprovalStatus.IN_PROGRESS
                if workflow_configured and stage
                else Assessment.ApprovalStatus.NOT_CONFIGURED
            ),
        )
        record_audit_event(request=self.request, action="create", entity_type="performance.Assessment", object_id=serializer.instance.pk)

    def create(self, request, *args, **kwargs):
        self.check_permission(request)
        return super(PerformanceViewSet, self).create(request, *args, **kwargs)

    def _is_manager_of(self, employee):
        me = caller_employee(self.request)
        return me and employee.manager_id == me.pk

    @action(detail=False, methods=["post"], url_path="create-self")
    def create_self(self, request):
        self.check_permission(request)
        employee = caller_employee(request)
        if employee is None:
            raise ValidationError({"employee": "Your account is not linked to an employee profile."})
        cycle_id = request.data.get("cycle")
        cycle = PerformanceCycle.objects.filter(
            organization=request.organization,
            pk=cycle_id,
            status=PerformanceCycle.Status.ACTIVE,
        ).first()
        if cycle is None:
            raise ValidationError({"cycle": "Select an active performance cycle."})
        if cycle.applicable_departments.exists() and not cycle.applicable_departments.filter(pk=employee.department_id).exists():
            raise PermissionDenied("This cycle is not available to your department.")
        assessment, created = Assessment.objects.get_or_create(
            organization=request.organization,
            cycle=cycle,
            employee=employee,
            defaults={
                "reviewer": employee.manager,
                "current_stage": next(iter(enabled_stages(cycle)), None),
                "approval_status": (
                    Assessment.ApprovalStatus.IN_PROGRESS
                    if PerformanceWorkflowStage.objects.filter(
                        organization=request.organization, cycle=cycle, enabled=True,
                    ).exists()
                    else Assessment.ApprovalStatus.NOT_CONFIGURED
                ),
            },
        )
        if created:
            record_audit_event(
                request=request, action="create_self_assessment",
                entity_type="performance.Assessment", object_id=assessment.pk,
            )
        response_status = 201 if created else 200
        return Response(self.get_serializer(assessment).data, status=response_status)

    @action(detail=True, methods=["post"], url_path="submit-self")
    def submit_self(self, request, pk=None):
        self.check_permission(request)
        with transaction.atomic():
            assessment = Assessment.objects.select_for_update().get(
                pk=self.get_object().pk, organization=request.organization,
            )
            if assessment.employee.user_id != request.user.pk:
                raise PermissionDenied("Only the employee may submit their self-assessment.")
            if assessment.status not in {Assessment.Status.DRAFT, Assessment.Status.REVISION_REQUESTED}:
                raise ValidationError({"status": "This self-assessment is not editable."})
            serializer = self.get_serializer(assessment, data=request.data, partial=True)
            serializer.is_valid(raise_exception=True)
            if serializer.validated_data.get("self_rating") is not None:
                validate_rating(request.organization, serializer.validated_data["self_rating"])
            was_revision = assessment.status == Assessment.Status.REVISION_REQUESTED
            assessment = serializer.save(
                status=Assessment.Status.SELF_SUBMITTED, submitted_at=timezone.now(),
                employee=assessment.employee, cycle=assessment.cycle,
                manager_rating=assessment.manager_rating if was_revision else None,
                manager_review=assessment.manager_review if was_revision else "",
                reviewer=assessment.reviewer if was_revision else None,
                reviewed_at=None,
            )
            if assessment.approval_status != Assessment.ApprovalStatus.NOT_CONFIGURED:
                if was_revision:
                    return_stage = assessment.resume_stage
                    if return_stage is None:
                        raise ValidationError({"workflow": "The original approval stage is unavailable; contact HR."})
                    self_stage = assessment.current_stage
                    PerformanceApprovalEvent.objects.create(
                        organization=assessment.organization,
                        assessment=assessment,
                        stage=self_stage,
                        stage_name=self_stage.name if self_stage else "Employee self-assessment",
                        actor=request.user,
                        decision=PerformanceApprovalEvent.Decision.SUBMITTED,
                        comment="Revised self-assessment submitted.",
                    )
                    assessment.current_stage = return_stage
                    assessment.resume_stage = None
                    assessment.approval_status = Assessment.ApprovalStatus.IN_PROGRESS
                    assessment.save(update_fields=[
                        "current_stage", "resume_stage", "approval_status", "updated_at",
                    ])
                else:
                    current_stage = assessment.current_stage
                    if current_stage and current_stage.stage_type == PerformanceWorkflowStage.Type.SELF_ASSESSMENT:
                        PerformanceApprovalEvent.objects.create(
                            organization=assessment.organization,
                            assessment=assessment,
                            stage=current_stage,
                            stage_name=current_stage.name,
                            actor=request.user,
                            decision=PerformanceApprovalEvent.Decision.SUBMITTED,
                            comment="Employee self-assessment submitted.",
                            rating=assessment.self_rating,
                        )
                        following = next_stage(assessment.cycle, current_stage)
                        assessment.current_stage = following
                        if following is None:
                            assessment.status = Assessment.Status.COMPLETED
                            assessment.approval_status = Assessment.ApprovalStatus.APPROVED
                            assessment.reviewed_at = timezone.now()
                        elif following.stage_type == PerformanceWorkflowStage.Type.LINE_MANAGER:
                            assessment.status = Assessment.Status.MANAGER_REVIEW
                        assessment.save(update_fields=[
                            "current_stage", "status", "approval_status", "reviewed_at", "updated_at",
                        ])
                    else:
                        PerformanceApprovalEvent.objects.create(
                            organization=assessment.organization,
                            assessment=assessment,
                            stage=None,
                            stage_name="Employee self-assessment",
                            actor=request.user,
                            decision=PerformanceApprovalEvent.Decision.SUBMITTED,
                            comment="Employee self-assessment submitted.",
                            rating=assessment.self_rating,
                        )
            record_audit_event(
                request=request, action="self_submit",
                entity_type="performance.Assessment", object_id=assessment.pk,
            )
            if assessment.current_stage_id:
                notify_current_approval_stage(assessment)
            elif assessment.employee.manager and assessment.employee.manager.user_id:
                PerformanceNotification.objects.get_or_create(
                    organization=assessment.organization, user=assessment.employee.manager.user,
                    category="manager_review", object_id=assessment.pk,
                    defaults={"message": "A self-assessment is ready for your review.", "target_url": f"/performance/assessments/{assessment.pk}"},
                )
            return Response(self.get_serializer(assessment).data)

    @action(detail=True, methods=["post"], url_path="manager-review")
    def manager_review(self, request, pk=None):
        self.check_permission(request)
        with transaction.atomic():
            assessment = Assessment.objects.select_for_update().select_related(
                "employee", "employee__manager", "employee__department__manager", "cycle", "current_stage",
            ).get(pk=self.get_object().pk, organization=request.organization)
            manager_review = request.data.get("manager_review", "")
            if not isinstance(manager_review, str):
                raise ValidationError({"manager_review": "Review text must be a string."})
            manager_rating = request.data.get("manager_rating")
            validate_rating(request.organization, manager_rating)
            if assessment.approval_status == Assessment.ApprovalStatus.IN_PROGRESS:
                stage = assessment.current_stage
                if stage is None or stage.stage_type != PerformanceWorkflowStage.Type.LINE_MANAGER:
                    raise ValidationError({"stage": "The current workflow stage is not a line-manager review."})
                act_on_stage(
                    assessment=assessment,
                    stage=stage,
                    request=request,
                    decision=PerformanceApprovalEvent.Decision.APPROVED,
                    comment=manager_review,
                    rating=Decimal(str(manager_rating)),
                )
                action = "manager_review_stage_approved"
            else:
                if not self._is_manager_of(assessment.employee) and not allowed(request, "performance.review.all"):
                    raise PermissionDenied("Only the employee's manager may review this assessment.")
                if assessment.status != Assessment.Status.SELF_SUBMITTED:
                    raise ValidationError({"status": "Only submitted self-assessments can be reviewed."})
                assessment.manager_review = manager_review
                assessment.manager_rating = Decimal(str(manager_rating))
                assessment.status = Assessment.Status.COMPLETED
                assessment.reviewed_at = timezone.now()
                assessment.reviewer = caller_employee(request)
                assessment.save()
                action = "manager_review"
            record_audit_event(
                request=request, action=action,
                entity_type="performance.Assessment", object_id=assessment.pk,
            )
            if assessment.current_stage_id:
                notify_current_approval_stage(assessment)
            elif assessment.status == Assessment.Status.COMPLETED and assessment.employee.user_id:
                PerformanceNotification.objects.get_or_create(
                    organization=assessment.organization, user=assessment.employee.user,
                    category="review_complete", object_id=assessment.pk,
                    defaults={"message": "Your performance review is complete.", "target_url": "/performance"},
                )
            return Response(self.get_serializer(assessment).data)

    @action(detail=True, methods=["post"], url_path="stage-decision")
    def stage_decision(self, request, pk=None):
        self.check_permission(request)
        with transaction.atomic():
            assessment = Assessment.objects.select_for_update().select_related(
                "employee", "employee__manager", "employee__department__manager", "cycle", "current_stage",
            ).get(pk=self.get_object().pk, organization=request.organization)
            if assessment.approval_status != Assessment.ApprovalStatus.IN_PROGRESS or not assessment.current_stage_id:
                raise ValidationError({"stage": "This assessment has no pending approval stage."})
            decision = request.data.get("decision")
            comment = request.data.get("comment")
            rating = request.data.get("rating")
            if rating not in (None, ""):
                validate_rating(request.organization, rating)
                rating = Decimal(str(rating))
            event = act_on_stage(
                assessment=assessment,
                stage=assessment.current_stage,
                request=request,
                decision=decision,
                comment=comment,
                rating=rating,
            )
            record_audit_event(
                request=request,
                action=f"approval_stage_{event.decision}",
                entity_type="performance.Assessment",
                object_id=assessment.pk,
                metadata={"stage": event.stage_name, "decision": event.decision},
            )
            if assessment.current_stage_id:
                notify_current_approval_stage(assessment)
            elif assessment.employee.user_id:
                category = "review_rejected" if event.decision == PerformanceApprovalEvent.Decision.REJECTED else "review_complete"
                message = "Your performance review was rejected." if event.decision == PerformanceApprovalEvent.Decision.REJECTED else "Your performance review is complete."
                PerformanceNotification.objects.get_or_create(
                    organization=assessment.organization,
                    user=assessment.employee.user,
                    category=category,
                    object_id=assessment.pk,
                    defaults={"message": message, "target_url": "/performance"},
                )
            return Response(self.get_serializer(assessment).data)

    @action(detail=True, methods=["post"], url_path="request-revision")
    def request_revision(self, request, pk=None):
        self.check_permission(request)
        assessment = self.get_object()
        if assessment.approval_status == Assessment.ApprovalStatus.IN_PROGRESS:
            reason = request.data.get("reason")
            if not isinstance(reason, str) or not reason.strip():
                raise ValidationError({"reason": "A reason is required when returning an assessment."})
            with transaction.atomic():
                assessment = Assessment.objects.select_for_update().select_related(
                    "employee", "current_stage", "cycle",
                ).get(pk=assessment.pk, organization=request.organization)
                event = act_on_stage(
                    assessment=assessment,
                    stage=assessment.current_stage,
                    request=request,
                    decision=PerformanceApprovalEvent.Decision.RETURNED,
                    comment=reason,
                )
                record_audit_event(
                    request=request, action="approval_stage_returned",
                    entity_type="performance.Assessment", object_id=assessment.pk,
                    metadata={"stage": event.stage_name},
                )
                if assessment.employee.user_id:
                    PerformanceNotification.objects.get_or_create(
                        organization=assessment.organization,
                        user=assessment.employee.user,
                        category="revision_requested",
                        object_id=assessment.pk,
                        defaults={
                            "message": f"Your performance assessment needs revision: {reason[:120]}",
                            "target_url": "/performance",
                        },
                    )
                return Response(self.get_serializer(assessment).data)
        if not self._is_manager_of(assessment.employee) and not allowed(request, "performance.review.all"):
            raise PermissionDenied("Only the employee's manager may request a revision.")
        if assessment.status != Assessment.Status.SELF_SUBMITTED:
            raise ValidationError({"status": "Revision can only be requested after self submission."})
        reason = request.data.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            raise ValidationError({"reason": "A reason is required when returning an assessment."})
        AssessmentRevision.objects.create(
            organization=assessment.organization, assessment=assessment, author=request.user,
            reason=reason.strip(), prior_self_assessment=assessment.self_assessment,
            prior_manager_review=assessment.manager_review, prior_self_rating=assessment.self_rating,
            prior_manager_rating=assessment.manager_rating,
        )
        assessment.status = Assessment.Status.REVISION_REQUESTED
        assessment.save(update_fields=["status", "updated_at"])
        record_audit_event(request=request, action="revision_requested", entity_type="performance.Assessment", object_id=assessment.pk)
        return Response(self.get_serializer(assessment).data)


class AssessmentRevisionViewSet(PerformanceViewSet):
    queryset = AssessmentRevision.objects.select_related("assessment", "assessment__employee").all()
    serializer_class = AssessmentRevisionSerializer
    relation = "assessment__employee"
    http_method_names = ["get", "head", "options"]
    search_fields = ["reason", "assessment__employee__first_name", "assessment__employee__last_name"]
    field_filters = {"cycle": "assessment__cycle_id", "employee": "assessment__employee_id"}


class CompetencyViewSet(PerformanceViewSet):
    queryset = Competency.objects.all()
    serializer_class = CompetencySerializer
    search_fields = ["name", "description", "category"]


class CompetencyMappingViewSet(PerformanceViewSet):
    queryset = CompetencyMapping.objects.select_related("competency").all()
    serializer_class = CompetencyMappingSerializer
    search_fields = ["competency__name"]


class CompetencyAssessmentViewSet(PerformanceViewSet):
    queryset = CompetencyAssessment.objects.select_related("assessment", "assessment__employee").all()
    serializer_class = CompetencyAssessmentSerializer
    search_fields = ["comments", "competency__name", "assessment__employee__first_name", "assessment__employee__last_name"]
    field_filters = {
        "cycle": "assessment__cycle_id",
        "employee": "assessment__employee_id",
        "department": "assessment__employee__department_id",
        "status": "assessment__status",
    }
    relation = "assessment__employee"

    def create(self, request, *args, **kwargs):
        self.check_permission(request)
        return super(PerformanceViewSet, self).create(request, *args, **kwargs)

    def perform_create(self, serializer):
        assessment = serializer.validated_data["assessment"]
        employee = assessment.employee
        me = caller_employee(self.request)
        if not (
            allowed(self.request, "performance.manage", "performance.review.all")
            or (
                me is not None
                and (
                    employee.manager_id == me.pk
                    or Department.objects.filter(pk=employee.department_id, manager=me).exists()
                )
            )
        ):
            raise PermissionDenied("Only the employee's manager or an authorized reviewer may assess competencies.")
        if assessment.status != Assessment.Status.SELF_SUBMITTED and not allowed(
            self.request, "performance.manage", "performance.review.all"
        ):
            raise ValidationError({"assessment": "Competencies can be assessed after self-assessment submission."})
        competency = serializer.validated_data["competency"]
        mappings = CompetencyMapping.objects.filter(
            organization=self.request.organization,
            competency=competency,
        )
        if mappings.exists():
            grade_id = employee.position.grade_id if employee.position_id and employee.position.grade_id else None
            scope = Q(pk__in=[])
            if employee.position_id:
                scope |= Q(position_id=employee.position_id)
            if employee.department_id:
                scope |= Q(department_id=employee.department_id)
            if grade_id:
                scope |= Q(job_grade_id=grade_id)
            relevant = mappings.filter(scope).exists()
            if not relevant:
                raise ValidationError({"competency": "This competency is not mapped to the employee's role."})
        validate_rating(self.request.organization, serializer.validated_data["rating"])
        super().perform_create(serializer)


class FeedbackViewSet(PerformanceViewSet):
    queryset = Feedback.objects.select_related("recipient", "author").all()
    serializer_class = FeedbackReadSerializer
    relation = "recipient"
    search_fields = ["message", "recipient__first_name", "recipient__last_name"]
    field_filters = {
        "cycle": "cycle_id",
        "employee": "recipient_id",
        "department": "recipient__department_id",
        "branch": "recipient__branch_id",
        "position": "recipient__position_id",
        "manager": "recipient__manager_id",
    }

    def get_serializer_class(self):
        return FeedbackSerializer if self.action in {"create", "update", "partial_update"} else FeedbackReadSerializer

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.action not in {"list", "retrieve"}:
            return queryset
        if not allowed(self.request, "performance.manage"):
            queryset = queryset.exclude(visibility=Feedback.Visibility.HR_ONLY)
        eligible = (
            Feedback.objects.filter(
                organization=self.request.organization,
                recipient_id=OuterRef("recipient_id"),
                cycle_id=OuterRef("cycle_id"),
                anonymous=True,
            )
            .order_by()
            .values("recipient_id", "cycle_id")
            .annotate(response_count=Count("pk"))
            .filter(response_count__gte=F("cycle__minimum_360_responses"))
        )
        return queryset.annotate(threshold_met=Exists(eligible)).filter(
            Q(anonymous=False) | Q(threshold_met=True)
        )

    def perform_create(self, serializer):
        recipient = serializer.validated_data["recipient"]
        me = caller_employee(self.request)
        if me is None or recipient.pk == me.pk or not self._may_access_recipient(recipient, me):
            raise PermissionDenied("360 feedback must be given to a peer or a direct report.")
        material = f"{recipient.pk}:{self.request.user.pk}:{serializer.validated_data['cycle'].pk}:{serializer.validated_data.get('kind')}".encode()
        dedupe_key = hashlib.sha256(material).hexdigest()
        try:
            with transaction.atomic():
                instance = serializer.save(organization=self.request.organization, author=self.request.user, dedupe_key=dedupe_key)
        except IntegrityError:
            raise ValidationError({"feedback": "Duplicate feedback for this employee and cycle."})
        record_audit_event(request=self.request, action="create", entity_type="performance.Feedback", object_id=instance.pk)
        if recipient.user_id:
            PerformanceNotification.objects.get_or_create(
                organization=instance.organization,
                user=recipient.user,
                category="feedback_received",
                object_id=instance.pk,
                defaults={
                    "message": "You received performance feedback.",
                    "target_url": "/performance",
                },
            )
        response_count = Feedback.objects.filter(
            organization=instance.organization, recipient=recipient, cycle=instance.cycle,
            anonymous=True,
        ).count()
        if recipient.user_id and response_count >= instance.cycle.minimum_360_responses:
            PerformanceNotification.objects.get_or_create(
                organization=instance.organization, user=recipient.user, category="feedback_ready",
                object_id=instance.cycle_id,
                defaults={
                    "message": "Your 360 feedback is ready to view.",
                    "target_url": f"/performance/feedback/360-summary/?employee={recipient.pk}&cycle={instance.cycle_id}",
                },
            )

    def create(self, request, *args, **kwargs):
        self.check_permission(request)
        return super(PerformanceViewSet, self).create(request, *args, **kwargs)

    def _may_access_recipient(self, recipient, me):
        return recipient.manager_id == me.pk or me.manager_id == recipient.pk or (
            me.department_id is not None and me.department_id == recipient.department_id
        )

    @action(detail=False, methods=["get"], url_path="360-summary")
    def summary_360(self, request):
        self.check_permission(request)
        recipient_id = request.query_params.get("employee")
        if not recipient_id:
            raise ValidationError({"employee": "This parameter is required."})
        cycle_id = request.query_params.get("cycle")
        if not cycle_id:
            raise ValidationError({"cycle": "This parameter is required."})
        recipient = self.scope_employees(request, Employee.objects.filter(organization=request.organization)).filter(pk=recipient_id).first()
        if recipient is None:
            raise PermissionDenied("You may not view feedback for this employee.")
        feedback = Feedback.objects.filter(organization=request.organization, recipient=recipient, cycle_id=cycle_id)
        if not allowed(request, "performance.manage"):
            feedback = feedback.exclude(visibility=Feedback.Visibility.HR_ONLY)
        feedback = feedback.filter(anonymous=True)
        threshold = PerformanceCycle.objects.filter(
            organization=request.organization, pk=cycle_id
        ).values_list("minimum_360_responses", flat=True).first()
        if threshold is None:
            raise ValidationError({"cycle": "Cycle does not exist in this organization."})
        count = feedback.count()
        if count < threshold:
            return Response({"employee": str(recipient.pk), "published": False, "minimum_required": threshold})
        return Response({"employee": str(recipient.pk), "published": True, "response_count": count, "feedback": self.get_serializer(feedback, many=True).data})


class PerformanceEvidenceViewSet(PerformanceViewSet):
    queryset = PerformanceEvidence.objects.select_related("employee", "cycle").all()
    serializer_class = PerformanceEvidenceSerializer
    relation = "employee"
    search_fields = ["caption", "employee__first_name", "employee__last_name"]
    field_filters = {
        "cycle": "cycle_id",
        "employee": "employee_id",
        "department": "employee__department_id",
        "branch": "employee__branch_id",
        "position": "employee__position_id",
        "manager": "employee__manager_id",
    }
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def perform_create(self, serializer):
        upload = self.request.FILES.get("file")
        employee = serializer.validated_data["employee"]
        me = caller_employee(self.request)
        department_managed = bool(
            me and Department.objects.filter(
                organization=self.request.organization,
                pk=employee.department_id,
                manager=me,
            ).exists()
        )
        if not allowed(self.request, "performance.manage") and employee.user_id != self.request.user.pk and not (
            me and (employee.manager_id == me.pk or department_managed)
        ):
            raise PermissionDenied("Evidence may only be uploaded for yourself or a direct report.")
        policy = performance_evidence_policy(self.request.organization)
        upload_metadata = inspect_performance_upload(upload, policy)
        if upload_metadata["scan_status"] == PerformanceEvidence.ScanStatus.REJECTED:
            raise ValidationError({"file": "The configured malware scanner rejected this file."})
        objective = serializer.validated_data.get("objective")
        cycle = serializer.validated_data["cycle"]
        if objective and (
            objective.employee_id != employee.pk
            or objective.cycle_id != cycle.pk
        ):
            raise ValidationError({"objective": "Evidence objective must belong to this employee and cycle."})
        serializer.save(
            organization=self.request.organization,
            uploaded_by=self.request.user,
            **upload_metadata,
        )
        record_audit_event(request=self.request, action="evidence_upload", entity_type="performance.PerformanceEvidence", object_id=serializer.instance.pk)

    def create(self, request, *args, **kwargs):
        self.check_permission(request)
        return super(PerformanceViewSet, self).create(request, *args, **kwargs)

    @action(detail=True, methods=["get"])
    def download(self, request, pk=None):
        evidence = self.get_object()
        if evidence.scan_status in {
            PerformanceEvidence.ScanStatus.PENDING,
            PerformanceEvidence.ScanStatus.REJECTED,
            PerformanceEvidence.ScanStatus.ARCHIVED,
            PerformanceEvidence.ScanStatus.DELETED,
        } or not evidence.file:
            raise PermissionDenied("This evidence file is not available for download.")
        policy = performance_evidence_policy(request.organization)
        if policy.require_scanning and evidence.scan_status != PerformanceEvidence.ScanStatus.VERIFIED:
            raise PermissionDenied("Organization policy requires malware verification before download.")
        record_audit_event(
            request=request,
            action="evidence_download",
            entity_type="performance.PerformanceEvidence",
            object_id=evidence.pk,
            metadata={"scan_status": evidence.scan_status},
        )
        return FileResponse(
            evidence.file.open("rb"),
            as_attachment=True,
            filename=PurePath(evidence.file.name).name,
            content_type=evidence.mime_type,
            headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
        )

    @action(detail=True, methods=["post"])
    def archive(self, request, pk=None):
        if not allowed(request, "performance.manage"):
            raise PermissionDenied("Only performance administrators may archive evidence.")
        evidence = self.get_object()
        if evidence.scan_status in {PerformanceEvidence.ScanStatus.DELETED, PerformanceEvidence.ScanStatus.ARCHIVED}:
            raise ValidationError({"scan_status": "This evidence is already archived or deleted."})
        evidence.scan_status = PerformanceEvidence.ScanStatus.ARCHIVED
        evidence.archived_at = timezone.now()
        evidence.save(update_fields=["scan_status", "archived_at", "updated_at"])
        audit_scheduled_evidence_change(evidence, "manual_archive", actor=request.user)
        record_audit_event(
            request=request, action="evidence_archive",
            entity_type="performance.PerformanceEvidence", object_id=evidence.pk,
        )
        return Response(self.get_serializer(evidence).data)


class PIPViewSet(PerformanceViewSet):
    queryset = PerformanceImprovementPlan.objects.select_related("employee", "cycle").all()
    serializer_class = PerformanceImprovementPlanSerializer
    relation = "employee"
    search_fields = ["title", "employee__first_name", "employee__last_name"]
    field_filters = {
        "cycle": "cycle_id",
        "employee": "employee_id",
        "department": "employee__department_id",
        "branch": "employee__branch_id",
        "position": "employee__position_id",
        "manager": "employee__manager_id",
        "status": "status",
    }

    def perform_create(self, serializer):
        employee = serializer.validated_data["employee"]
        me = caller_employee(self.request)
        if not allowed(self.request, "performance.manage") and not (me and employee.manager_id == me.pk):
            raise PermissionDenied("A PIP may only be created for a direct report.")
        instance = serializer.save(
            organization=self.request.organization, created_by=self.request.user,
            status=PerformanceImprovementPlan.Status.DRAFT, approver=None, approved_at=None,
        )
        record_audit_event(request=self.request, action="create", entity_type="performance.PIP", object_id=instance.pk)

    def create(self, request, *args, **kwargs):
        self.check_permission(request)
        return super(PerformanceViewSet, self).create(request, *args, **kwargs)

    @action(detail=True, methods=["post"])
    def submit(self, request, pk=None):
        plan = self.get_object()
        if plan.created_by_id != request.user.pk and not allowed(request, "performance.manage"):
            raise PermissionDenied("Only the plan author may submit it.")
        if plan.status != plan.Status.DRAFT:
            raise ValidationError({"status": "Only draft plans may be submitted."})
        note = request.data.get("note")
        if not isinstance(note, str) or not note.strip():
            raise ValidationError({"note": "A reason is required when submitting a PIP."})
        self._transition(plan, request, plan.Status.PENDING_APPROVAL, "submitted")
        return Response(self.get_serializer(plan).data)

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        plan = self.get_object()
        if not allowed(request, "performance.pip.approve", "performance.manage"):
            raise PermissionDenied("PIP approval permission is required.")
        if plan.status != plan.Status.PENDING_APPROVAL:
            raise ValidationError({"status": "Only pending plans may be approved."})
        note = request.data.get("note")
        if not isinstance(note, str) or not note.strip():
            raise ValidationError({"note": "A documented reason is required to approve a PIP."})
        self._transition(plan, request, plan.Status.ACTIVE, "approved", approver=request.user, approved_at=timezone.now())
        return Response(self.get_serializer(plan).data)

    @action(detail=True, methods=["post"], url_path="update-status")
    def update_status(self, request, pk=None):
        plan = self.get_object()
        if not allowed(request, "performance.manage", "performance.pip.approve"):
            raise PermissionDenied("PIP management permission is required.")
        new_status = request.data.get("status")
        allowed_statuses = {
            plan.Status.UNDER_REVIEW,
            plan.Status.EXTENDED,
            plan.Status.COMPLETED,
            plan.Status.UNSUCCESSFUL,
            plan.Status.CLOSED,
        }
        if new_status not in allowed_statuses or plan.status not in {
            plan.Status.ACTIVE, plan.Status.UNDER_REVIEW, plan.Status.EXTENDED
        }:
            raise ValidationError({"status": "This PIP cannot transition to the requested status."})
        note = request.data.get("note")
        if not isinstance(note, str) or not note.strip():
            raise ValidationError({"note": "A documented reason is required for this PIP decision."})
        transition_fields: dict[str, object] = {"decision_reason": note.strip()}
        if "outcome" in request.data:
            outcome = request.data["outcome"]
            if not isinstance(outcome, str):
                raise ValidationError({"outcome": "Outcome must be text."})
            transition_fields["outcome"] = outcome
        if new_status == plan.Status.EXTENDED:
            extension_date = request.data.get("ends_on")
            try:
                extension_date = date.fromisoformat(extension_date)
            except (TypeError, ValueError):
                raise ValidationError({"ends_on": "Provide a valid extended completion date."})
            if extension_date <= plan.ends_on:
                raise ValidationError({"ends_on": "An extension must move the completion date later."})
            transition_fields["ends_on"] = extension_date
        self._transition(plan, request, new_status, "status_changed", **transition_fields)
        return Response(self.get_serializer(plan).data)

    def _transition(self, plan, request, new_status, action_name, **fields):
        old = plan.status
        plan.status = new_status
        for key, value in fields.items():
            setattr(plan, key, value)
        plan.save()
        PIPHistory.objects.create(organization=plan.organization, plan=plan, actor=request.user, action=action_name,
                                  note=request.data.get("note", ""), from_status=old, to_status=new_status)
        record_audit_event(request=request, action=action_name, entity_type="performance.PIP", object_id=plan.pk)


class PIPHistoryViewSet(PerformanceViewSet):
    queryset = PIPHistory.objects.select_related("plan", "plan__employee").all()
    serializer_class = PIPHistorySerializer
    relation = "plan__employee"
    http_method_names = ["get", "head", "options"]
    search_fields = ["action", "note", "plan__title"]
    field_filters = {"employee": "plan__employee_id", "cycle": "plan__cycle_id"}


class DevelopmentRecommendationViewSet(PerformanceViewSet):
    queryset = DevelopmentRecommendation.objects.select_related("employee", "cycle").all()
    serializer_class = DevelopmentRecommendationSerializer
    relation = "employee"
    search_fields = ["title", "description", "employee__first_name", "employee__last_name"]
    field_filters = {
        "cycle": "cycle_id",
        "employee": "employee_id",
        "department": "employee__department_id",
        "branch": "employee__branch_id",
        "position": "employee__position_id",
        "manager": "employee__manager_id",
        "status": "status",
    }

    @action(detail=True, methods=["post"])
    def review(self, request, pk=None):
        if not allowed(request, "performance.manage"):
            raise PermissionDenied("Performance management permission is required to review development recommendations.")
        recommendation = self.get_object()
        new_status = request.data.get("status")
        comment = request.data.get("comment")
        if new_status not in {
            DevelopmentRecommendation.Status.UNDER_REVIEW,
            DevelopmentRecommendation.Status.APPROVED,
            DevelopmentRecommendation.Status.DEFERRED,
            DevelopmentRecommendation.Status.CANCELLED,
        }:
            raise ValidationError({"status": "Choose a supported development recommendation review status."})
        if not isinstance(comment, str) or not comment.strip():
            raise ValidationError({"comment": "A review comment is required."})
        if recommendation.status in {
            DevelopmentRecommendation.Status.DEFERRED,
            DevelopmentRecommendation.Status.CANCELLED,
        }:
            raise ValidationError({"status": "A deferred or cancelled recommendation is terminal."})
        recommendation.status = new_status
        recommendation.review_comment = comment.strip()
        recommendation.save(update_fields=["status", "review_comment", "updated_at"])
        record_audit_event(
            request=request,
            action="development_recommendation_review",
            entity_type="performance.DevelopmentRecommendation",
            object_id=recommendation.pk,
            metadata={"status": new_status},
        )
        return Response(self.get_serializer(recommendation).data)

    @action(detail=False, methods=["get"], url_path="training-feed")
    def training_feed(self, request):
        self.check_permission(request)
        employee_ids = list(self.get_queryset().values_list("employee_id", flat=True).distinct())
        rows = training_recommendation_payloads(
            organization=request.organization,
            employee_ids=employee_ids,
        )
        return Response({"count": len(rows), "results": rows, "enrollment_created": False})


class PerformanceEvidencePolicyViewSet(PerformanceViewSet):
    queryset = PerformanceEvidencePolicy.objects.all()
    serializer_class = PerformanceEvidencePolicySerializer

    def get_queryset(self):
        self.check_permission(self.request)
        policy, _created = PerformanceEvidencePolicy.objects.get_or_create(
            organization=self.request.organization,
        )
        return self.queryset.filter(pk=policy.pk)


class PerformanceReminderPolicyViewSet(PerformanceViewSet):
    queryset = PerformanceReminderPolicy.objects.all()
    serializer_class = PerformanceReminderPolicySerializer

    def get_queryset(self):
        self.check_permission(self.request)
        policy, _created = PerformanceReminderPolicy.objects.get_or_create(
            organization=self.request.organization,
        )
        return self.queryset.filter(pk=policy.pk)


class PerformanceNotificationViewSet(PerformanceViewSet):
    queryset = PerformanceNotification.objects.all()
    serializer_class = PerformanceNotificationSerializer
    http_method_names = ["get", "post", "head", "options"]
    search_fields = ["category", "message"]

    def get_queryset(self):
        self.check_permission(self.request)
        return self.queryset.filter(organization=self.request.organization, user=self.request.user)

    def create(self, request, *args, **kwargs):
        raise PermissionDenied("Notifications are generated by performance workflows.")

    @action(detail=True, methods=["post"])
    def read(self, request, pk=None):
        notification = self.get_object()
        notification.read_at = timezone.now()
        notification.save(update_fields=["read_at", "updated_at"])
        return Response(self.get_serializer(notification).data)


class PerformanceDashboardView(PerformanceAccess, APIView):
    permission_classes = [IsAuthenticated, IsOrganizationMember]

    def scoped_employee_queryset(self, request):
        employees = self.scope_employees(
            request, Employee.objects.filter(organization=request.organization)
        )
        for parameter, field in (
            ("department", "department_id"),
            ("branch", "branch_id"),
            ("position", "position_id"),
            ("employee", "pk"),
            ("manager", "manager_id"),
        ):
            value = request.query_params.get(parameter)
            if value:
                try:
                    value = str(UUID(value))
                except (ValueError, TypeError, AttributeError):
                    raise ValidationError({parameter: "Provide a valid record UUID."})
                employees = employees.filter(**{field: value})
        return employees

    def filtered_assessments(self, request, employee_ids):
        assessments = Assessment.objects.filter(
            organization=request.organization,
            employee_id__in=employee_ids,
        )
        cycle_id = request.query_params.get("cycle")
        if cycle_id:
            try:
                cycle_id = str(UUID(cycle_id))
            except (ValueError, TypeError, AttributeError):
                raise ValidationError({"cycle": "Provide a valid cycle UUID."})
            assessments = assessments.filter(cycle_id=cycle_id)
        status_value = request.query_params.get("status")
        valid_statuses = {value for value, _label in Assessment.Status.choices}
        if status_value and status_value not in valid_statuses:
            raise ValidationError({"status": "Choose a valid assessment status."})
        if status_value:
            assessments = assessments.filter(status=status_value)
        return assessments

    def get(self, request):
        self.check_permission(request)
        employees = self.scoped_employee_queryset(request)
        employee_ids = employees.values("pk")
        assessments = self.filtered_assessments(request, employee_ids).select_related(
            "employee", "employee__department", "cycle"
        )
        objective_scope = Q(employee_id__in=employee_ids) | Q(assigned_manager__user=request.user)
        manager = caller_employee(request)
        if not allowed(request, "performance.manage", "performance.read.all") and manager:
            managed_departments = Department.objects.filter(
                organization=request.organization, manager=manager
            ).values("pk")
            objective_scope |= Q(department_id__in=managed_departments)
        objectives = Objective.objects.filter(
            organization=request.organization,
        ).filter(objective_scope).distinct()
        kpis = KPI.objects.filter(
            organization=request.organization, objective_id__in=objectives.values("pk")
        )
        overdue = assessments.exclude(status=Assessment.Status.COMPLETED).filter(
            cycle__review_deadline__lt=timezone.localdate()
        )
        completed = assessments.filter(status=Assessment.Status.COMPLETED)
        department_summary = list(
            completed.values("employee__department__name")
            .annotate(
                reviews=Count("pk"),
                average_rating=Avg("overall_rating"),
            )
            .order_by("employee__department__name")
        )
        performance_trends = list(
            completed.values("cycle_id", "cycle__name", "cycle__starts_on")
            .annotate(
                reviews=Count("pk"),
                average_rating=Avg("overall_rating"),
            )
            .order_by("cycle__starts_on", "cycle__name")
        )
        kpi_trends = list(
            kpis.filter(achievement__isnull=False)
            .values("objective__cycle_id", "objective__cycle__name", "objective__cycle__starts_on")
            .annotate(
                average_achievement=Avg("achievement"),
                measured=Count("pk"),
            )
            .order_by("objective__cycle__starts_on", "objective__cycle__name")
        )
        objective_statuses = objectives.values("status").annotate(count=Count("pk"))
        objective_counts = {row["status"]: row["count"] for row in objective_statuses}
        objective_total = sum(objective_counts.values())
        review_statuses = assessments.values("status").annotate(count=Count("pk"))
        review_counts = {row["status"]: row["count"] for row in review_statuses}
        review_total = sum(review_counts.values())
        rating_distribution = list(
            completed.exclude(overall_rating__isnull=True)
            .values("overall_rating")
            .annotate(reviews=Count("pk"))
            .order_by("overall_rating")
        )
        expected_mapping = CompetencyMapping.objects.filter(
            organization=request.organization,
            competency_id=OuterRef("competency_id"),
        ).filter(
            Q(position_id=OuterRef("assessment__employee__position_id")) | Q(position__isnull=True),
            Q(department_id=OuterRef("assessment__employee__department_id")) | Q(department__isnull=True),
            Q(job_grade_id=OuterRef("assessment__employee__position__grade_id")) | Q(job_grade__isnull=True),
        ).order_by(
            "-position_id", "-department_id", "-job_grade_id",
        ).values("expected_rating")[:1]
        competency_rows = CompetencyAssessment.objects.filter(
            organization=request.organization,
            assessment_id__in=completed.values("pk"),
        ).annotate(
            expected_rating_for_employee=Subquery(
                expected_mapping,
                output_field=DecimalField(max_digits=5, decimal_places=2),
            ),
        ).values("competency__id", "competency__name").annotate(
            assessed=Count("pk"),
            average_rating=Avg("rating"),
            expected_rating=Avg("expected_rating_for_employee"),
        ).order_by("competency__name")
        competency_gaps = []
        for row in competency_rows:
            row["gap"] = (
                max(Decimal("0"), row["expected_rating"] - row["average_rating"])
                if row["expected_rating"] is not None else None
            )
            competency_gaps.append(row)
        pips = PerformanceImprovementPlan.objects.filter(
            organization=request.organization, employee_id__in=employee_ids,
        )
        pip_outcomes = list(
            pips.values("status").annotate(count=Count("pk")).order_by("status")
        )
        return Response({
            "active_cycles": PerformanceCycle.objects.filter(
                organization=request.organization, status=PerformanceCycle.Status.ACTIVE
            ).count(),
            "cycles": PerformanceCycle.objects.filter(organization=request.organization).count(),
            "assessments": assessments.count(),
            "awaiting_self_assessment": assessments.filter(status=Assessment.Status.DRAFT).count(),
            "pending_manager_reviews": assessments.filter(status=Assessment.Status.SELF_SUBMITTED).count(),
            "pending_reviews": assessments.filter(status=Assessment.Status.SELF_SUBMITTED).count(),
            "completed_reviews": completed.count(),
            "overdue_reviews": overdue.count(),
            "average_performance_score": completed.aggregate(value=Avg("overall_rating"))["value"] or 0,
            "objectives": objectives.count(),
            "outstanding_objectives": objectives.exclude(
                status__in=[Objective.Status.COMPLETED, Objective.Status.CANCELLED]
            ).count(),
            "average_progress": objectives.aggregate(value=Avg("progress"))["value"] or 0,
            "active_improvement_plans": pips.filter(
                status__in=[
                    PerformanceImprovementPlan.Status.ACTIVE,
                    PerformanceImprovementPlan.Status.UNDER_REVIEW,
                    PerformanceImprovementPlan.Status.EXTENDED,
                ]
            ).count(),
            "department_performance": department_summary,
            "performance_trends": performance_trends,
            "kpi_achievement_trends": kpi_trends,
            "objective_completion": {
                "completed": objective_counts.get(Objective.Status.COMPLETED, 0),
                "total": objective_total,
                "rate": (
                    objective_counts.get(Objective.Status.COMPLETED, 0) * 100 / objective_total
                    if objective_total else None
                ),
            },
            "review_completion": {
                "completed": review_counts.get(Assessment.Status.COMPLETED, 0),
                "total": review_total,
                "rate": (
                    review_counts.get(Assessment.Status.COMPLETED, 0) * 100 / review_total
                    if review_total else None
                ),
            },
            "competency_gaps": competency_gaps,
            "pip_outcomes": pip_outcomes,
            "rating_distribution": rating_distribution,
        })


class PerformanceReportView(PerformanceDashboardView):
    def get(self, request):
        self.check_permission(request)
        employees = self.scoped_employee_queryset(request)
        employee_ids = employees.values("pk")
        rows = self.filtered_assessments(request, employee_ids).select_related(
            "employee", "employee__department", "employee__position", "employee__branch",
            "employee__manager", "cycle",
        )
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = 'attachment; filename="performance-report.csv"'
        writer = csv.writer(response)
        writer.writerow([
            "employee_number", "employee", "department", "branch", "position",
            "manager", "cycle", "assessment_status", "self_rating",
            "manager_rating", "overall_rating",
        ])
        for row in rows:
            writer.writerow([
                row.employee.employee_number,
                str(row.employee),
                row.employee.department.name if row.employee.department_id else "",
                row.employee.branch.name if row.employee.branch_id else "",
                row.employee.position.title if row.employee.position_id else "",
                str(row.employee.manager) if row.employee.manager_id else "",
                row.cycle.name,
                row.status,
                row.self_rating if row.self_rating is not None else "",
                row.manager_rating if row.manager_rating is not None else "",
                row.overall_rating if row.overall_rating is not None else "",
            ])
        record_audit_event(request=request, action="export", entity_type="performance.Report")
        return response
