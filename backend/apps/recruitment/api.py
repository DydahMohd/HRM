import calendar
import csv
import io
import re
from datetime import date, timedelta
from uuid import UUID

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Count, Exists, OuterRef, Q
from django.http import FileResponse, HttpResponse
from django.db.models.functions import TruncMonth
from django.utils import timezone
from rest_framework import filters, status
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework.viewsets import ModelViewSet, ReadOnlyModelViewSet

from apps.accounts.models import Membership
from apps.audit.services import record_audit_event
from apps.core.permissions import IsOrganizationMember, has_organization_permission
from apps.core.uploads import validate_private_upload
from apps.departments.models import Department
from apps.employees.models import (
    Employee,
    EmployeeContact,
    EmployeeHistory,
    EmploymentContract,
)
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
from apps.recruitment.serializers import (
    ApplicationSerializer,
    CandidateScreeningSerializer,
    CandidateSerializer,
    InterviewAssessmentSerializer,
    InterviewSerializer,
    JobOfferSerializer,
    JobRequisitionSerializer,
    OnboardingSerializer,
    OnboardingDocumentSerializer,
    OnboardingTaskSerializer,
    OnboardingTemplateSerializer,
    OnboardingTemplateTaskSerializer,
    ProbationReviewSerializer,
    PublicApplicationSerializer,
    PublicOfferResponseSerializer,
    PublicVacancySerializer,
    RecruitmentNotificationSerializer,
    RecruitmentCriterionSerializer,
    RecruitmentWorkflowStepSerializer,
    VacancySerializer,
)


class RecruitmentPagination(PageNumberPagination):
    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100


def has_permission(request, *codes):
    return any(has_organization_permission(request.membership, code) for code in codes)


def require_permission(request, *codes):
    if not has_permission(request, *codes):
        raise PermissionDenied("You do not have permission to perform this recruitment operation.")


class RecruitmentAccess(BasePermission):
    def has_permission(self, request, view):
        action_name = getattr(view, "action", "")
        required = getattr(view, "permission_for_action", {}).get(action_name)
        if required is None:
            if request.method in {"GET", "HEAD"} and action_name in {"list", "retrieve"}:
                required = "recruitment.read"
            else:
                required = "recruitment.manage"
        if isinstance(required, tuple):
            return has_permission(request, *required)
        return has_permission(request, required)


class RecruitmentViewSet(ModelViewSet):
    permission_classes = [IsAuthenticated, IsOrganizationMember, RecruitmentAccess]
    pagination_class = RecruitmentPagination
    http_method_names = ["get", "post", "put", "patch", "head", "options"]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    permission_for_action = {}

    def get_queryset(self):
        return self.queryset.filter(organization_id=self.request.organization.pk)


def notify_recruitment_roles(organization, category, message, target_url, role_codes=None):
    memberships = Membership.objects.filter(
        organization=organization,
        status=Membership.Status.ACTIVE,
        roles__code__in=role_codes or ["hr_administrator", "hr_officer", "recruitment_officer"],
    ).distinct()
    RecruitmentNotification.objects.bulk_create([
        RecruitmentNotification(
            organization=organization,
            user_id=membership.user_id,
            category=category,
            message=message,
            target_url=target_url,
        )
        for membership in memberships
    ], ignore_conflicts=True)


def set_application_status(application, new_status, *, actor, action_name, note=""):
    application.status = new_status
    application.save(update_fields=["status", "updated_at"])
    ApplicationEvent.objects.create(
        organization=application.organization,
        application=application,
        status=new_status,
        action=action_name,
        note=note,
        actor=actor,
    )


def create_approval_stages(organization, workflow, **parent_filter):
    steps = list(RecruitmentWorkflowStep.objects.filter(
        organization=organization, workflow=workflow
    ).order_by("sequence"))
    if not steps:
        defaults = (
            ["department_manager", "hr_administrator"]
            if workflow == RecruitmentWorkflowStep.Workflow.REQUISITION
            else ["finance_manager", "authorized_approver"]
        )
        steps = [
            RecruitmentWorkflowStep(
                organization=organization, workflow=workflow,
                sequence=index, role_code=role,
            )
            for index, role in enumerate(defaults, start=1)
        ]
    approval_model = RecruitmentApproval
    for step in steps:
        approval_model.objects.get_or_create(
            organization=organization,
            sequence=step.sequence,
            defaults={"role_code": step.role_code, **parent_filter},
            **parent_filter,
        )


def approve_next_stage(request, parent, parent_field):
    pending = parent.approvals.filter(status=RecruitmentApproval.Status.PENDING).order_by("sequence").first()
    if pending is None:
        raise ValidationError({"status": "There is no pending approval stage."})
    if getattr(parent, "requested_by_id", getattr(parent, "created_by_id", None)) == request.user.pk:
        raise PermissionDenied("The requester cannot approve their own submission.")
    if not request.membership.roles.filter(code=pending.role_code).exists() and not has_permission(
        request, "recruitment.approve.all", "recruitment.manage"
    ):
        raise PermissionDenied("You are not authorized for this approval stage.")
    pending.status = RecruitmentApproval.Status.APPROVED
    pending.actor = request.user
    pending.comments = str(request.data.get("comments", ""))[:4000]
    pending.acted_at = timezone.now()
    pending.save(update_fields=["status", "actor", "comments", "acted_at", "updated_at"])
    if not parent.approvals.filter(status=RecruitmentApproval.Status.PENDING).exists():
        parent.status = (
            JobRequisition.Status.APPROVED
            if isinstance(parent, JobRequisition)
            else JobOffer.Status.APPROVED
        )
        parent.save(update_fields=["status", "updated_at"])
    record_audit_event(
        request=request,
        action=f"recruitment.{parent_field}_approved",
        entity_type=parent_field,
        object_id=parent.pk,
        metadata={"sequence": pending.sequence},
    )


def reject_pending_stage(request, parent, parent_field):
    pending = parent.approvals.filter(status=RecruitmentApproval.Status.PENDING).order_by("sequence").first()
    if pending is None:
        raise ValidationError({"status": "There is no pending approval stage."})
    if getattr(parent, "requested_by_id", getattr(parent, "created_by_id", None)) == request.user.pk:
        raise PermissionDenied("The requester cannot reject their own submission.")
    pending.status = RecruitmentApproval.Status.REJECTED
    pending.actor = request.user
    pending.comments = str(request.data.get("comments", ""))[:4000]
    pending.acted_at = timezone.now()
    pending.save(update_fields=["status", "actor", "comments", "acted_at", "updated_at"])
    parent.status = (
        JobRequisition.Status.REJECTED
        if isinstance(parent, JobRequisition)
        else JobOffer.Status.REJECTED
    )
    parent.save(update_fields=["status", "updated_at"])
    record_audit_event(
        request=request,
        action=f"recruitment.{parent_field}_rejected",
        entity_type=parent_field,
        object_id=parent.pk,
        metadata={"sequence": pending.sequence},
    )


class RecruitmentWorkflowStepViewSet(RecruitmentViewSet):
    queryset = RecruitmentWorkflowStep.objects.all()
    serializer_class = RecruitmentWorkflowStepSerializer
    permission_for_action = {"list": "recruitment.manage", "retrieve": "recruitment.manage"}
    ordering_fields = ["workflow", "sequence"]

    def perform_create(self, serializer):
        serializer.save(organization=self.request.organization)


class JobRequisitionViewSet(RecruitmentViewSet):
    queryset = JobRequisition.objects.select_related(
        "department", "position", "job_grade", "reporting_manager", "requested_by"
    ).prefetch_related("approvals")
    serializer_class = JobRequisitionSerializer
    search_fields = ["title", "department__name", "position__title", "justification"]
    ordering_fields = ["title", "status", "created_at", "requested_start_date"]
    permission_for_action = {
        "create": ("recruitment.requisition.create", "recruitment.manage"),
        "submit": ("recruitment.requisition.create", "recruitment.manage"),
        "approve": ("recruitment.approve", "recruitment.manage"),
        "reject": ("recruitment.approve", "recruitment.manage"),
    }

    def get_queryset(self):
        queryset = super().get_queryset()
        if not has_permission(self.request, "recruitment.manage"):
            employee = Employee.objects.filter(
                organization_id=self.request.organization.pk,
                user_id=self.request.user.pk,
            ).first()
            if employee is None or employee.department_id is None:
                return queryset.none()
            queryset = queryset.filter(department_id=employee.department_id)
        status_value = self.request.query_params.get("status")
        if status_value:
            queryset = queryset.filter(status=status_value)
        return queryset

    def perform_create(self, serializer):
        requisition = serializer.save(
            organization=self.request.organization,
            requested_by=self.request.user,
            status=JobRequisition.Status.DRAFT,
        )
        record_audit_event(
            request=self.request, action="recruitment.requisition_created",
            entity_type="job_requisition", object_id=requisition.pk,
        )

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def submit(self, request, pk=None):
        requisition = self.get_object()
        if requisition.status not in {JobRequisition.Status.DRAFT, JobRequisition.Status.REJECTED}:
            raise ValidationError({"status": "Only draft or rejected requisitions may be submitted."})
        requisition.approvals.all().delete()
        requisition.status = JobRequisition.Status.AWAITING_APPROVAL
        requisition.submitted_at = timezone.now()
        requisition.save(update_fields=["status", "submitted_at", "updated_at"])
        create_approval_stages(
            request.organization, RecruitmentWorkflowStep.Workflow.REQUISITION,
            requisition=requisition,
        )
        notify_recruitment_roles(
            request.organization, "requisition_approval",
            f"Job requisition '{requisition.title}' needs approval.",
            "/recruitment/requisitions",
            [step.role_code for step in requisition.approvals.all()],
        )
        record_audit_event(
            request=request, action="recruitment.requisition_submitted",
            entity_type="job_requisition", object_id=requisition.pk,
        )
        return Response(self.get_serializer(requisition).data)

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def approve(self, request, pk=None):
        requisition = self.get_object()
        if requisition.status != JobRequisition.Status.AWAITING_APPROVAL:
            raise ValidationError({"status": "Only pending requisitions can be approved."})
        approve_next_stage(request, requisition, "job_requisition")
        return Response(self.get_serializer(requisition).data)

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def reject(self, request, pk=None):
        requisition = self.get_object()
        if requisition.status != JobRequisition.Status.AWAITING_APPROVAL:
            raise ValidationError({"status": "Only pending requisitions can be rejected."})
        reject_pending_stage(request, requisition, "job_requisition")
        return Response(self.get_serializer(requisition).data)


class VacancyViewSet(RecruitmentViewSet):
    queryset = Vacancy.objects.select_related("department", "position", "work_location_record").annotate(
        application_count=Count("applications", distinct=True)
    ).order_by("title", "pk")
    serializer_class = VacancySerializer
    search_fields = ["title", "job_description", "department__name", "position__title"]
    ordering_fields = ["title", "status", "application_deadline", "published_at"]
    permission_for_action = {
        "list": "recruitment.manage",
        "retrieve": "recruitment.manage",
    }

    def get_queryset(self):
        queryset = super().get_queryset()
        status_value = self.request.query_params.get("status")
        if status_value:
            if status_value not in {choice for choice, _label in Vacancy.Status.choices}:
                raise ValidationError({"status": "Choose a valid vacancy status."})
            queryset = queryset.filter(status=status_value)
        department = self.request.query_params.get("department")
        if department:
            queryset = queryset.filter(department_id=department)
        return queryset

    def perform_create(self, serializer):
        vacancy = serializer.save(
            organization=self.request.organization,
            created_by=self.request.user,
            status=Vacancy.Status.DRAFT,
        )
        record_audit_event(
            request=self.request, action="recruitment.vacancy_created",
            entity_type="vacancy", object_id=vacancy.pk,
        )

    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        vacancy = self.get_object()
        if vacancy.status not in {Vacancy.Status.DRAFT, Vacancy.Status.CLOSED}:
            raise ValidationError({"status": "Only draft or closed vacancies may be published."})
        if vacancy.requisition_id and vacancy.requisition.status != JobRequisition.Status.APPROVED:
            raise ValidationError({"requisition": "Approve the linked requisition before publishing."})
        if vacancy.application_deadline and vacancy.application_deadline < timezone.localdate():
            raise ValidationError({"application_deadline": "An expired vacancy cannot be published."})
        vacancy.status = Vacancy.Status.PUBLISHED
        vacancy.published_at = timezone.now()
        vacancy.save(update_fields=["status", "published_at", "updated_at"])
        record_audit_event(
            request=request, action="recruitment.vacancy_published",
            entity_type="vacancy", object_id=vacancy.pk,
        )
        return Response(self.get_serializer(vacancy).data)

    @action(detail=True, methods=["post"])
    def close(self, request, pk=None):
        vacancy = self.get_object()
        if vacancy.status != Vacancy.Status.PUBLISHED:
            raise ValidationError({"status": "Only published vacancies may be closed."})
        vacancy.status = Vacancy.Status.CLOSED
        vacancy.save(update_fields=["status", "updated_at"])
        return Response(self.get_serializer(vacancy).data)

    @action(detail=True, methods=["post"])
    def archive(self, request, pk=None):
        vacancy = self.get_object()
        vacancy.status = Vacancy.Status.ARCHIVED
        vacancy.save(update_fields=["status", "updated_at"])
        return Response(self.get_serializer(vacancy).data)


class CandidateViewSet(RecruitmentViewSet):
    queryset = Candidate.objects.annotate(application_count=Count("applications", distinct=True))
    serializer_class = CandidateSerializer
    permission_for_action = {action: "recruitment.manage" for action in [
        "list", "retrieve", "create", "update", "partial_update", "destroy"
    ]}
    search_fields = ["full_name", "email", "phone", "nationality"]
    ordering_fields = ["full_name", "created_at"]
    http_method_names = ["get", "patch", "head", "options"]

    def get_queryset(self):
        return super().get_queryset().filter(organization_id=self.request.organization.pk)

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def anonymize(self, request, pk=None):
        candidate = self.get_object()
        if candidate.employee_id:
            raise ValidationError({"candidate": "A candidate linked to an employee record cannot be anonymized here."})
        terminal = {
            Application.Status.REJECTED,
            Application.Status.WITHDRAWN,
            Application.Status.OFFER_REJECTED,
        }
        if candidate.applications.exclude(status__in=terminal).exists():
            raise ValidationError({"candidate": "Resolve all active applications before anonymizing this candidate."})
        for application in candidate.applications.all():
            if application.resume:
                application.resume.delete(save=False)
            if application.cover_letter:
                application.cover_letter.delete(save=False)
            application.resume = ""
            application.cover_letter = ""
            application.cover_letter_text = ""
            application.save(update_fields=["resume", "cover_letter", "cover_letter_text", "updated_at"])
        candidate.full_name = "Candidate removed"
        candidate.email = f"removed-{candidate.pk.hex}@anonymized.invalid"
        candidate.phone = ""
        candidate.address = ""
        candidate.nationality = ""
        candidate.education = []
        candidate.professional_qualifications = []
        candidate.work_experience = []
        candidate.skills = []
        candidate.save(update_fields=[
            "full_name", "email", "phone", "address", "nationality",
            "education", "professional_qualifications", "work_experience",
            "skills", "updated_at",
        ])
        record_audit_event(
            request=request, action="recruitment.candidate_anonymized",
            entity_type="candidate", object_id=candidate.pk,
        )
        return Response({"anonymized": True})


class ApplicationViewSet(ReadOnlyModelViewSet):
    queryset = Application.objects.select_related(
        "candidate", "vacancy", "vacancy__department"
    ).prefetch_related("history")
    serializer_class = ApplicationSerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember, RecruitmentAccess]
    pagination_class = RecruitmentPagination
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["candidate__full_name", "candidate__email", "vacancy__title"]
    ordering_fields = ["applied_at", "status"]
    permission_for_action = {
        "list": "recruitment.manage",
        "retrieve": "recruitment.manage",
        "resume": "recruitment.manage",
        "transition": "recruitment.manage",
    }

    def get_queryset(self):
        queryset = self.queryset.filter(organization_id=self.request.organization.pk)
        status_value = self.request.query_params.get("status")
        if status_value in {choice for choice, _label in Application.Status.choices}:
            queryset = queryset.filter(status=status_value)
        vacancy = self.request.query_params.get("vacancy")
        if vacancy:
            queryset = queryset.filter(vacancy_id=vacancy)
        department = self.request.query_params.get("department")
        if department:
            queryset = queryset.filter(vacancy__department_id=department)
        return queryset

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def transition(self, request, pk=None):
        application = self.get_object()
        value = request.data.get("status")
        transitions = {
            Application.Status.SUBMITTED: {
                Application.Status.UNDER_REVIEW, Application.Status.WITHDRAWN,
            },
            Application.Status.UNDER_REVIEW: {
                Application.Status.SHORTLISTED, Application.Status.REJECTED,
                Application.Status.WITHDRAWN,
            },
            Application.Status.SHORTLISTED: {
                Application.Status.INTERVIEW_SCHEDULED, Application.Status.SELECTED,
                Application.Status.REJECTED, Application.Status.WITHDRAWN,
            },
            Application.Status.INTERVIEW_SCHEDULED: {
                Application.Status.INTERVIEWED, Application.Status.REJECTED,
                Application.Status.WITHDRAWN,
            },
            Application.Status.INTERVIEWED: {
                Application.Status.SELECTED, Application.Status.REJECTED,
                Application.Status.WITHDRAWN,
            },
            Application.Status.SELECTED: {Application.Status.REJECTED},
        }
        if value not in transitions.get(application.status, set()):
            raise ValidationError({"status": "This application cannot move to the requested status from its current stage."})
        note = str(request.data.get("note", ""))[:4000]
        set_application_status(
            application, value, actor=request.user, action_name="status_changed", note=note
        )
        record_audit_event(
            request=request, action="recruitment.application_status_changed",
            entity_type="application", object_id=application.pk,
            metadata={"status": value},
        )
        return Response(self.get_serializer(application).data)

    @action(detail=True, methods=["get"], url_path="resume")
    def resume(self, request, pk=None):
        application = self.get_object()
        if not application.resume:
            raise NotFound("Candidate document not found.")
        record_audit_event(
            request=request, action="recruitment.candidate_document_downloaded",
            entity_type="application", object_id=application.pk,
            metadata={"document": "resume"},
        )
        response = FileResponse(
            application.resume.open("rb"),
            as_attachment=True,
            filename=application.resume.name.rsplit("/", 1)[-1],
            content_type="application/pdf",
        )
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response


class CandidateScreeningViewSet(RecruitmentViewSet):
    queryset = CandidateScreening.objects.select_related("application", "actor")
    serializer_class = CandidateScreeningSerializer
    permission_for_action = {"list": "recruitment.manage", "retrieve": "recruitment.manage"}
    filter_backends = []

    def get_queryset(self):
        queryset = super().get_queryset()
        application = self.request.query_params.get("application")
        if application:
            queryset = queryset.filter(application_id=application)
        return queryset

    def perform_create(self, serializer):
        screening = serializer.save(
            organization=self.request.organization,
            actor=self.request.user,
        )
        record_audit_event(
            request=self.request, action="recruitment.candidate_screened",
            entity_type="candidate_screening", object_id=screening.pk,
            metadata={"decision": screening.decision},
        )


class InterviewViewSet(RecruitmentViewSet):
    queryset = Interview.objects.select_related("application", "application__candidate", "application__vacancy").prefetch_related(
        "panel_members__user"
    )
    serializer_class = InterviewSerializer
    search_fields = ["application__candidate__full_name", "application__vacancy__title", "stage"]
    ordering_fields = ["scheduled_at", "status"]
    permission_for_action = {
        "list": "recruitment.manage",
        "retrieve": "recruitment.manage",
        "complete": "recruitment.manage",
    }

    def get_queryset(self):
        queryset = super().get_queryset()
        status_value = self.request.query_params.get("status")
        if status_value in {choice for choice, _label in Interview.Status.choices}:
            queryset = queryset.filter(status=status_value)
        return queryset

    def perform_create(self, serializer):
        interview = serializer.save(organization=self.request.organization)
        if interview.application.status in {
            Application.Status.SUBMITTED, Application.Status.UNDER_REVIEW,
            Application.Status.SHORTLISTED,
        }:
            set_application_status(
                interview.application, Application.Status.INTERVIEW_SCHEDULED,
                actor=self.request.user, action_name="interview_scheduled",
            )
        record_audit_event(
            request=self.request, action="recruitment.interview_scheduled",
            entity_type="interview", object_id=interview.pk,
        )

    @action(detail=True, methods=["post"])
    def complete(self, request, pk=None):
        interview = self.get_object()
        interview.status = Interview.Status.COMPLETED
        interview.save(update_fields=["status", "updated_at"])
        if interview.application.status == Application.Status.INTERVIEW_SCHEDULED:
            set_application_status(
                interview.application, Application.Status.INTERVIEWED,
                actor=request.user, action_name="interview_completed",
            )
        record_audit_event(
            request=request, action="recruitment.interview_completed",
            entity_type="interview", object_id=interview.pk,
        )
        return Response(self.get_serializer(interview).data)


class InterviewAssessmentViewSet(RecruitmentViewSet):
    queryset = InterviewAssessment.objects.select_related("interview", "assessor")
    serializer_class = InterviewAssessmentSerializer
    permission_for_action = {"list": "recruitment.manage", "retrieve": "recruitment.manage"}
    permission_for_action = {"list": "recruitment.manage", "retrieve": "recruitment.manage"}
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        queryset = super().get_queryset()
        interview = self.request.query_params.get("interview")
        if interview:
            queryset = queryset.filter(interview_id=interview)
        return queryset

    def perform_create(self, serializer):
        interview = serializer.validated_data["interview"]
        if not InterviewPanelMember.objects.filter(
            organization=self.request.organization,
            interview=interview,
            user=self.request.user,
        ).exists() and not has_permission(self.request, "recruitment.manage"):
            raise PermissionDenied("Only assigned panel members may submit an interview assessment.")
        assessment = serializer.save(
            organization=self.request.organization,
            assessor=self.request.user,
        )
        record_audit_event(
            request=self.request, action="recruitment.interview_assessed",
            entity_type="interview_assessment", object_id=assessment.pk,
        )


class JobOfferViewSet(RecruitmentViewSet):
    queryset = JobOffer.objects.select_related(
        "application", "application__candidate", "application__vacancy",
        "position", "department", "employee",
    ).prefetch_related("approvals")
    serializer_class = JobOfferSerializer
    search_fields = ["application__candidate__full_name", "application__candidate__email", "position__title"]
    ordering_fields = ["created_at", "start_date", "status"]
    permission_for_action = {
        "list": "recruitment.manage",
        "retrieve": "recruitment.manage",
        "create": "recruitment.salary.manage",
        "submit": "recruitment.manage",
        "approve": ("recruitment.approve", "recruitment.manage"),
        "reject": ("recruitment.approve", "recruitment.manage"),
        "issue": "recruitment.salary.manage",
        "convert": "recruitment.manage",
    }

    def perform_create(self, serializer):
        offer = serializer.save(
            organization=self.request.organization,
            created_by=self.request.user,
            status=JobOffer.Status.DRAFT,
        )
        set_application_status(
            offer.application, Application.Status.SELECTED,
            actor=self.request.user, action_name="offer_prepared",
        )
        record_audit_event(
            request=self.request, action="recruitment.offer_created",
            entity_type="job_offer", object_id=offer.pk,
        )

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def submit(self, request, pk=None):
        offer = self.get_object()
        if offer.status not in {JobOffer.Status.DRAFT, JobOffer.Status.REJECTED}:
            raise ValidationError({"status": "Only draft or rejected offers may be submitted."})
        offer.approvals.all().delete()
        offer.status = JobOffer.Status.AWAITING_APPROVAL
        offer.save(update_fields=["status", "updated_at"])
        create_approval_stages(request.organization, RecruitmentWorkflowStep.Workflow.OFFER, offer=offer)
        return Response(self.get_serializer(offer).data)

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def approve(self, request, pk=None):
        offer = self.get_object()
        if offer.status != JobOffer.Status.AWAITING_APPROVAL:
            raise ValidationError({"status": "Only pending offers can be approved."})
        approve_next_stage(request, offer, "job_offer")
        return Response(self.get_serializer(offer).data)

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def reject(self, request, pk=None):
        offer = self.get_object()
        if offer.status != JobOffer.Status.AWAITING_APPROVAL:
            raise ValidationError({"status": "Only pending offers can be rejected."})
        reject_pending_stage(request, offer, "job_offer")
        return Response(self.get_serializer(offer).data)

    @action(detail=True, methods=["post"])
    def issue(self, request, pk=None):
        offer = self.get_object()
        if offer.status != JobOffer.Status.APPROVED:
            raise ValidationError({"status": "Only approved offers may be issued."})
        if offer.expires_at < timezone.localdate():
            raise ValidationError({"expires_at": "An offer cannot be issued after its expiry date."})
        offer.status = JobOffer.Status.ISSUED
        offer.save(update_fields=["status", "updated_at"])
        set_application_status(
            offer.application, Application.Status.OFFER_ISSUED,
            actor=request.user, action_name="offer_issued",
        )
        record_audit_event(
            request=request, action="recruitment.offer_issued",
            entity_type="job_offer", object_id=offer.pk,
        )
        return Response({
            "id": str(offer.pk),
            "status": offer.status,
            "acceptance_token": str(offer.acceptance_token),
        })

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def convert(self, request, pk=None):
        offer = self.get_object()
        if offer.employee_id:
            return Response({"employee_id": str(offer.employee_id), "already_converted": True})
        if offer.status != JobOffer.Status.ACCEPTED:
            raise ValidationError({"status": "Only accepted offers may be converted to employees."})
        onboarding = getattr(offer, "onboarding", None)
        if onboarding is None or onboarding.status != Onboarding.Status.COMPLETED:
            raise ValidationError({"onboarding": "Complete the required onboarding tasks before conversion."})
        candidate = offer.application.candidate
        if candidate.employee_id:
            raise ValidationError({"candidate": "This candidate is already linked to an employee."})
        name_parts = candidate.full_name.split()
        employee = Employee.objects.create(
            organization=request.organization,
            employee_number=f"EMP-{timezone.localdate().year}-{UUID(str(candidate.pk)).hex[:8].upper()}",
            first_name=name_parts[0],
            middle_name=" ".join(name_parts[1:-1]),
            last_name=name_parts[-1],
            nationality=candidate.nationality,
            hire_date=offer.start_date,
            employment_type=offer.employment_type,
            salary=offer.proposed_salary,
            salary_currency=request.organization.currency,
            department=offer.department,
            position=offer.position,
            manager=offer.reporting_manager,
            status=Employee.Status.ACTIVE,
        )
        contract_type = {
            Employee.EmploymentType.FULL_TIME: EmploymentContract.ContractType.PERMANENT,
            Employee.EmploymentType.PART_TIME: EmploymentContract.ContractType.PERMANENT,
            Employee.EmploymentType.FIXED_TERM: EmploymentContract.ContractType.FIXED_TERM,
            Employee.EmploymentType.TEMPORARY: EmploymentContract.ContractType.TEMPORARY,
            Employee.EmploymentType.CONTRACTOR: EmploymentContract.ContractType.CONTRACTOR,
            Employee.EmploymentType.INTERN: EmploymentContract.ContractType.INTERNSHIP,
        }[offer.employment_type]
        contract_end = contract_end_date(offer.start_date, offer.contract_duration)
        EmploymentContract.objects.create(
            organization=request.organization,
            employee=employee,
            contract_type=contract_type,
            status=EmploymentContract.Status.ACTIVE,
            start_date=offer.start_date,
            end_date=contract_end,
        )
        if candidate.email:
            EmployeeContact.objects.create(
                organization=request.organization,
                employee=employee,
                kind=EmployeeContact.Kind.PERSONAL_EMAIL,
                value=candidate.email,
                is_primary=True,
            )
        EmployeeHistory.objects.create(
            organization=request.organization,
            employee=employee,
            event_type=EmployeeHistory.EventType.EMPLOYMENT_CHANGE,
            effective_date=offer.start_date,
            reason="Hired through recruitment workflow",
            changes={
                "source_application": str(offer.application_id),
                "source_offer": str(offer.pk),
                "department": str(offer.department_id),
                "position": str(offer.position_id),
            },
            actor=request.user,
        )
        candidate.employee = employee
        candidate.save(update_fields=["employee", "updated_at"])
        offer.employee = employee
        offer.save(update_fields=["employee", "updated_at"])
        onboarding.status = Onboarding.Status.COMPLETED
        onboarding.completed_at = timezone.now()
        onboarding.save(update_fields=["status", "completed_at", "updated_at"])
        set_application_status(
            offer.application, Application.Status.HIRED,
            actor=request.user, action_name="candidate_hired",
        )
        record_audit_event(
            request=request, action="recruitment.candidate_converted",
            entity_type="employee", object_id=employee.pk,
            metadata={"application": str(offer.application_id), "offer": str(offer.pk)},
        )
        return Response({"employee_id": str(employee.pk), "employee_number": employee.employee_number}, status=201)


def contract_end_date(start_date, duration):
    match = re.fullmatch(r"\s*(\d{1,3})\s*(months?|years?)\s*", duration.lower())
    if not match:
        return None
    amount = int(match.group(1))
    months = amount * (12 if match.group(2).startswith("year") else 1)
    month_index = start_date.month - 1 + months
    year = start_date.year + month_index // 12
    month = month_index % 12 + 1
    return date(year, month, min(start_date.day, calendar.monthrange(year, month)[1]))


class OnboardingTemplateViewSet(RecruitmentViewSet):
    queryset = OnboardingTemplate.objects.prefetch_related("tasks")
    serializer_class = OnboardingTemplateSerializer
    ordering_fields = ["name", "created_at"]
    permission_for_action = {"list": "recruitment.manage", "retrieve": "recruitment.manage"}

    def perform_create(self, serializer):
        serializer.save(organization=self.request.organization)


class OnboardingTemplateTaskViewSet(RecruitmentViewSet):
    queryset = OnboardingTemplateTask.objects.select_related("template")
    serializer_class = OnboardingTemplateTaskSerializer
    filter_backends = []
    permission_for_action = {"list": "recruitment.manage", "retrieve": "recruitment.manage"}

    def get_queryset(self):
        queryset = super().get_queryset()
        template = self.request.query_params.get("template")
        if template:
            queryset = queryset.filter(template_id=template)
        return queryset

    def perform_create(self, serializer):
        serializer.save(organization=self.request.organization)


class OnboardingViewSet(ReadOnlyModelViewSet):
    queryset = Onboarding.objects.select_related(
        "offer", "offer__application", "offer__application__candidate",
        "offer__application__vacancy", "offer__employee", "template",
    ).prefetch_related("tasks", "documents")
    serializer_class = OnboardingSerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember, RecruitmentAccess]
    pagination_class = RecruitmentPagination
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["offer__application__candidate__full_name", "offer__application__vacancy__title"]
    ordering_fields = ["started_at", "status"]
    permission_for_action = {
        "list": "recruitment.manage",
        "retrieve": "recruitment.manage",
    }


class OnboardingTaskViewSet(RecruitmentViewSet):
    queryset = OnboardingTask.objects.select_related("onboarding")
    serializer_class = OnboardingTaskSerializer
    filter_backends = []
    permission_for_action = {"list": "recruitment.manage", "retrieve": "recruitment.manage"}

    def get_queryset(self):
        queryset = super().get_queryset()
        onboarding = self.request.query_params.get("onboarding")
        if onboarding:
            queryset = queryset.filter(onboarding_id=onboarding)
        return queryset

    def perform_update(self, serializer):
        task = serializer.instance
        if self.request.data.get("complete") is True and task.document_type and not OnboardingDocument.objects.filter(
            onboarding=task.onboarding,
            document_type=task.document_type,
        ).exists():
            raise ValidationError({
                "document": "Upload and verify the required onboarding document before completing this task."
            })
        task = serializer.save()
        if task.completed_at is None and self.request.data.get("complete") is True:
            task.completed_at = timezone.now()
            task.notes = str(self.request.data.get("notes", task.notes))[:4000]
            task.save(update_fields=["completed_at", "notes", "updated_at"])
        if task.completed_at is not None:
            onboarding = task.onboarding
            if not onboarding.tasks.filter(required=True, completed_at__isnull=True).exists():
                onboarding.status = Onboarding.Status.COMPLETED
                onboarding.completed_at = timezone.now()
                onboarding.save(update_fields=["status", "completed_at", "updated_at"])


class OnboardingDocumentViewSet(RecruitmentViewSet):
    queryset = OnboardingDocument.objects.select_related("onboarding", "uploaded_by")
    serializer_class = OnboardingDocumentSerializer
    filter_backends = []
    permission_for_action = {
        "list": "recruitment.manage",
        "retrieve": "recruitment.manage",
        "download": "recruitment.manage",
    }

    def get_queryset(self):
        queryset = super().get_queryset()
        onboarding = self.request.query_params.get("onboarding")
        if onboarding:
            queryset = queryset.filter(onboarding_id=onboarding)
        return queryset

    def perform_create(self, serializer):
        uploaded_file = serializer.validated_data["file"]
        mime_type = validate_private_upload(uploaded_file)
        document = serializer.save(
            organization=self.request.organization,
            uploaded_by=self.request.user,
            mime_type=mime_type,
        )
        record_audit_event(
            request=self.request, action="recruitment.onboarding_document_uploaded",
            entity_type="onboarding_document", object_id=document.pk,
            metadata={"document_type": document.document_type},
        )

    @action(detail=True, methods=["get"])
    def download(self, request, pk=None):
        document = self.get_object()
        if not document.file:
            raise NotFound("Onboarding document not found.")
        record_audit_event(
            request=request, action="recruitment.onboarding_document_downloaded",
            entity_type="onboarding_document", object_id=document.pk,
            metadata={"document_type": document.document_type},
        )
        response = FileResponse(
            document.file.open("rb"),
            as_attachment=True,
            filename=document.file.name.rsplit("/", 1)[-1],
            content_type=document.mime_type,
        )
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response


class RecruitmentCriterionViewSet(RecruitmentViewSet):
    queryset = RecruitmentCriterion.objects.all()
    serializer_class = RecruitmentCriterionSerializer
    filter_backends = []

    def get_queryset(self):
        queryset = super().get_queryset()
        kind = self.request.query_params.get("kind")
        if kind in {choice for choice, _label in RecruitmentCriterion.Kind.choices}:
            queryset = queryset.filter(kind=kind)
        return queryset

    def perform_create(self, serializer):
        serializer.save(organization=self.request.organization)


class ProbationReviewViewSet(RecruitmentViewSet):
    queryset = ProbationReview.objects.select_related("employee", "supervisor")
    serializer_class = ProbationReviewSerializer
    search_fields = ["employee__first_name", "employee__last_name", "employee__employee_number"]
    ordering_fields = ["start_date", "review_date", "decision"]
    permission_for_action = {
        "list": "recruitment.manage",
        "retrieve": "recruitment.manage",
    }

    def perform_create(self, serializer):
        review = serializer.save(
            organization=self.request.organization,
            actor=self.request.user,
        )
        record_audit_event(
            request=self.request, action="recruitment.probation_review_created",
            entity_type="probation_review", object_id=review.pk,
        )

    def perform_update(self, serializer):
        review = serializer.save(actor=self.request.user)
        record_audit_event(
            request=self.request, action="recruitment.probation_review_updated",
            entity_type="probation_review", object_id=review.pk,
            metadata={"decision": review.decision},
        )


class RecruitmentNotificationViewSet(ReadOnlyModelViewSet):
    queryset = RecruitmentNotification.objects.all()
    serializer_class = RecruitmentNotificationSerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember, RecruitmentAccess]
    pagination_class = RecruitmentPagination
    permission_for_action = {
        "list": "recruitment.read",
        "retrieve": "recruitment.read",
        "mark_read": "recruitment.read",
    }

    def get_queryset(self):
        return RecruitmentNotification.objects.filter(
            organization_id=self.request.organization.pk,
            user_id=self.request.user.pk,
        )

    @action(detail=True, methods=["post"])
    def mark_read(self, request, pk=None):
        notification = self.get_object()
        notification.read_at = timezone.now()
        notification.save(update_fields=["read_at", "updated_at"])
        return Response(self.get_serializer(notification).data)


class CareersView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "careers_list"

    def get(self, request, organization_slug):
        organization = Organization.objects.filter(
            slug=organization_slug, status=Organization.Status.ACTIVE
        ).first()
        if organization is None:
            raise NotFound("Careers page not found.")
        vacancies = Vacancy.objects.filter(
            organization=organization,
            status=Vacancy.Status.PUBLISHED,
        ).filter(
            Q(application_deadline__isnull=True) | Q(application_deadline__gte=timezone.localdate())
        ).select_related("department").order_by("title")
        search = request.query_params.get("search", "").strip()
        if search:
            vacancies = vacancies.filter(
                Q(title__icontains=search)
                | Q(job_description__icontains=search)
                | Q(required_skills__icontains=search)
            )
        department = request.query_params.get("department", "").strip()
        if department:
            vacancies = vacancies.filter(department__name__iexact=department)
        location = request.query_params.get("location", "").strip()
        if location:
            vacancies = vacancies.filter(work_location__icontains=location)
        return Response({
            "organization": {
                "name": organization.name,
                "logo": organization.logo,
                "website": organization.website,
                "country": organization.country,
            },
            "departments": list(vacancies.values_list("department__name", flat=True).distinct()),
            "vacancies": PublicVacancySerializer(vacancies[:100], many=True).data,
        })


class PublicApplicationView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "public_application"
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request, organization_slug, vacancy_id):
        serializer = PublicApplicationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if data.get("website"):
            return Response({"received": True}, status=status.HTTP_202_ACCEPTED)
        organization = Organization.objects.filter(
            slug=organization_slug, status=Organization.Status.ACTIVE
        ).first()
        vacancy = Vacancy.objects.filter(
            pk=vacancy_id,
            organization=organization,
            status=Vacancy.Status.PUBLISHED,
        ).filter(
            Q(application_deadline__isnull=True) | Q(application_deadline__gte=timezone.localdate())
        ).first() if organization else None
        if vacancy is None:
            raise NotFound("This vacancy is not accepting applications.")
        resume = data["resume"]
        mime_type = validate_private_upload(resume)
        if mime_type != "application/pdf":
            raise ValidationError({"resume": "Upload a PDF CV."})
        cover_letter = data.get("cover_letter")
        if cover_letter is not None and validate_private_upload(cover_letter) != "application/pdf":
            raise ValidationError({"cover_letter": "Upload a PDF cover letter."})
        email = data["email"].strip().lower()
        try:
            with transaction.atomic():
                candidate, _created = Candidate.objects.get_or_create(
                    organization=organization,
                    email__iexact=email,
                    defaults={
                        "full_name": data["full_name"],
                        "email": email,
                        "phone": data.get("phone", "").strip(),
                        "address": data.get("address", "").strip(),
                        "nationality": data.get("nationality", "").strip(),
                    },
                )
                application = Application.objects.create(
                    organization=organization,
                    candidate=candidate,
                    vacancy=vacancy,
                    resume=resume,
                    cover_letter=cover_letter,
                    cover_letter_text=data.get("cover_letter_text", "").strip(),
                    source="careers_portal",
                    status=Application.Status.SUBMITTED,
                )
                ApplicationEvent.objects.create(
                    organization=organization,
                    application=application,
                    status=application.status,
                    action="application_submitted",
                    actor=None,
                )
        except IntegrityError as exc:
            return Response({"received": True}, status=status.HTTP_202_ACCEPTED)
        notify_recruitment_roles(
            organization, "new_application", f"New application received for {vacancy.title}.",
            "/recruitment/applications",
        )
        return Response({"received": True}, status=status.HTTP_202_ACCEPTED)


class PublicJobOfferView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "public_offer"
    parser_classes = [JSONParser]

    def get_offer(self, token):
        try:
            UUID(str(token))
        except ValueError as exc:
            raise NotFound("Offer not found.") from exc
        offer = JobOffer.objects.filter(
            acceptance_token=token,
            status=JobOffer.Status.ISSUED,
        ).select_related(
            "organization", "application__candidate", "position", "department"
        ).first()
        if offer is None or offer.expires_at < timezone.localdate():
            raise NotFound("Offer not found.")
        return offer

    def get(self, request, token):
        offer = self.get_offer(token)
        response = Response({
            "organization": offer.organization.name,
            "candidate_name": offer.application.candidate.full_name,
            "position": offer.position.title,
            "department": offer.department.name,
            "proposed_salary": str(offer.proposed_salary),
            "currency": offer.organization.currency,
            "allowances": offer.allowances,
            "employment_type": offer.employment_type,
            "contract_duration": offer.contract_duration,
            "start_date": offer.start_date,
            "expires_at": offer.expires_at,
        })
        response["Cache-Control"] = "private, no-store"
        return response

    @transaction.atomic
    def post(self, request, token):
        offer = self.get_offer(token)
        serializer = PublicOfferResponseSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        response_value = serializer.validated_data["response"]
        if response_value == "accepted":
            template = OnboardingTemplate.objects.filter(
                organization=offer.organization, is_active=True
            ).prefetch_related("tasks").order_by("name").first()
            if template is None or not template.tasks.filter(required=True).exists():
                raise ValidationError({
                    "onboarding": "The organization must configure an active onboarding template with required tasks first."
                })
            offer.status = JobOffer.Status.ACCEPTED
            offer.accepted_at = timezone.now()
            offer.save(update_fields=["status", "accepted_at", "updated_at"])
            onboarding = Onboarding.objects.create(
                organization=offer.organization, offer=offer, template=template
            )
            OnboardingTask.objects.bulk_create([
                OnboardingTask(
                    organization=offer.organization,
                    onboarding=onboarding,
                    title=template_task.title,
                    description=template_task.description,
                    document_type=template_task.document_type,
                    required=template_task.required,
                    sequence=template_task.sequence,
                )
                for template_task in template.tasks.all()
            ])
            set_application_status(
                offer.application, Application.Status.OFFER_ACCEPTED,
                actor=None, action_name="offer_accepted",
                note=serializer.validated_data.get("comments", ""),
            )
            message = f"{offer.application.candidate.full_name} accepted the offer for {offer.position.title}."
            category = "offer_accepted"
        else:
            offer.status = JobOffer.Status.REJECTED
            offer.save(update_fields=["status", "updated_at"])
            set_application_status(
                offer.application, Application.Status.OFFER_REJECTED,
                actor=None, action_name="offer_rejected",
                note=serializer.validated_data.get("comments", ""),
            )
            message = f"{offer.application.candidate.full_name} declined the offer for {offer.position.title}."
            category = "offer_rejected"
        notify_recruitment_roles(
            offer.organization, category, message, "/recruitment/onboarding"
        )
        return Response({"received": True})


class RecruitmentDashboardView(APIView):
    permission_classes = [IsAuthenticated, IsOrganizationMember]

    def get(self, request):
        require_permission(request, "recruitment.read", "recruitment.manage")
        organization_id = request.organization.pk
        vacancies = Vacancy.objects.filter(organization_id=organization_id)
        applications = Application.objects.filter(organization_id=organization_id)
        interviews = Interview.objects.filter(
            organization_id=organization_id,
            status=Interview.Status.SCHEDULED,
            scheduled_at__gte=timezone.now(),
        ).select_related("application__candidate", "application__vacancy").order_by("scheduled_at")
        offers = JobOffer.objects.filter(organization_id=organization_id)
        onboardings = Onboarding.objects.filter(organization_id=organization_id)
        upcoming_starts = JobOffer.objects.filter(
            organization_id=organization_id,
            status=JobOffer.Status.ACCEPTED,
            start_date__gte=timezone.localdate(),
        ).select_related("application__candidate", "position").order_by("start_date")
        document_tasks = OnboardingTask.objects.filter(
            organization_id=organization_id,
            required=True,
        ).exclude(document_type="")
        pending_tasks = OnboardingTask.objects.filter(
            onboarding__organization_id=organization_id,
            completed_at__isnull=True,
        )
        probation = ProbationReview.objects.filter(
            organization_id=organization_id,
            decision=ProbationReview.Decision.PENDING,
        )
        if not has_permission(request, "recruitment.manage"):
            employee = Employee.objects.filter(
                organization_id=organization_id, user_id=request.user.pk
            ).first()
            department_id = employee.department_id if employee else None
            if department_id is None:
                vacancies = vacancies.none()
                applications = applications.none()
                interviews = interviews.none()
                offers = offers.none()
                onboardings = onboardings.none()
                upcoming_starts = upcoming_starts.none()
                document_tasks = document_tasks.none()
                pending_tasks = pending_tasks.none()
            else:
                vacancies = vacancies.filter(department_id=department_id)
                applications = applications.filter(vacancy__department_id=department_id)
                interviews = interviews.filter(application__vacancy__department_id=department_id)
                offers = offers.filter(department_id=department_id)
                onboardings = onboardings.filter(offer__department_id=department_id)
                upcoming_starts = upcoming_starts.filter(department_id=department_id)
                document_tasks = document_tasks.filter(onboarding__offer__department_id=department_id)
                pending_tasks = pending_tasks.filter(onboarding__offer__department_id=department_id)
            probation = probation.none()
        interviews = interviews[:8]
        upcoming_starts = upcoming_starts[:8]
        application_counts = {
            row["status"]: row["total"]
            for row in applications.values("status").annotate(total=Count("id"))
        }
        department_counts = list(
            applications.values("vacancy__department__name")
            .annotate(total=Count("id"))
            .order_by("-total")[:10]
        )
        trend_start = timezone.localdate() - timedelta(days=180)
        trends = list(
            applications.filter(applied_at__date__gte=trend_start)
            .annotate(month=TruncMonth("applied_at"))
            .values("month")
            .annotate(total=Count("id"))
            .order_by("month")
        )
        pipeline = [
            {"status": status_code, "label": label, "count": application_counts.get(status_code, 0)}
            for status_code, label in Application.Status.choices
        ]
        completed_onboardings = onboardings.filter(status=Onboarding.Status.COMPLETED).count()
        incomplete_docs = document_tasks.annotate(
            has_document=Exists(
                OnboardingDocument.objects.filter(
                    onboarding_id=OuterRef("onboarding_id"),
                    document_type=OuterRef("document_type"),
                )
            )
        ).filter(has_document=False).count()
        hired_apps = applications.filter(status=Application.Status.HIRED)
        avg_time_to_hire = None
        hire_durations = [
            (app.history.filter(status=Application.Status.HIRED).first().created_at - app.applied_at).days
            for app in hired_apps.prefetch_related("history")
            if app.history.filter(status=Application.Status.HIRED).exists()
        ]
        if hire_durations:
            avg_time_to_hire = round(sum(hire_durations) / len(hire_durations), 1)
        return Response({
            "open_vacancies": vacancies.filter(status=Vacancy.Status.PUBLISHED).count(),
            "total_applications": applications.count(),
            "candidates_under_review": applications.filter(status=Application.Status.UNDER_REVIEW).count(),
            "shortlisted_candidates": applications.filter(status=Application.Status.SHORTLISTED).count(),
            "upcoming_interviews": [
                {
                    "id": str(interview.pk),
                    "candidate": interview.application.candidate.full_name,
                    "vacancy": interview.application.vacancy.title,
                    "scheduled_at": interview.scheduled_at,
                    "stage": interview.stage,
                }
                for interview in interviews
            ],
            "recruitment_trends": [
                {"month": row["month"].strftime("%Y-%m"), "applications": row["total"]}
                for row in trends
            ],
            "pending_offers": offers.filter(status=JobOffer.Status.AWAITING_APPROVAL).count(),
            "accepted_offers": offers.filter(status=JobOffer.Status.ACCEPTED).count(),
            "completed_onboardings": completed_onboardings,
            "pending_onboarding_tasks": pending_tasks.count(),
            "incomplete_documents": incomplete_docs,
            "upcoming_starts": [
                {"candidate": item.application.candidate.full_name, "position": item.position.title, "start_date": item.start_date}
                for item in upcoming_starts
            ],
            "employees_on_probation": probation.count(),
            "pipeline": pipeline,
            "applications_by_department": [
                {"department": row["vacancy__department__name"], "count": row["total"]}
                for row in department_counts
            ],
            "average_time_to_hire_days": avg_time_to_hire,
            "recruitment_conversion_rate": round(
                100 * hired_apps.count() / applications.count(), 1
            ) if applications.exists() else 0,
        })


class RecruitmentReportView(APIView):
    permission_classes = [IsAuthenticated, IsOrganizationMember]

    def get(self, request):
        require_permission(request, "recruitment.manage")
        applications = Application.objects.filter(
            organization_id=request.organization.pk
        ).select_related("candidate", "vacancy", "vacancy__department")
        department = request.query_params.get("department")
        if department:
            applications = applications.filter(vacancy__department_id=department)
        vacancy = request.query_params.get("vacancy")
        if vacancy:
            applications = applications.filter(vacancy_id=vacancy)
        status_value = request.query_params.get("status")
        if status_value in {choice for choice, _label in Application.Status.choices}:
            applications = applications.filter(status=status_value)
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow([
            "candidate_name", "candidate_email", "vacancy", "department",
            "application_status", "applied_at", "time_to_hire_days",
        ])
        for application in applications.order_by("-applied_at"):
            hire_event = application.history.filter(status=Application.Status.HIRED).first()
            days = (hire_event.created_at - application.applied_at).days if hire_event else ""
            writer.writerow([
                application.candidate.full_name, application.candidate.email,
                application.vacancy.title, application.vacancy.department.name,
                application.status, application.applied_at.isoformat(), days,
            ])
        response = HttpResponse(output.getvalue(), content_type="text/csv")
        response["Content-Disposition"] = 'attachment; filename="recruitment-report.csv"'
        return response
