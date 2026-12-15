from datetime import timedelta
from uuid import uuid4

from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import mixins, serializers, status
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import ModelViewSet, ReadOnlyModelViewSet

from apps.attendance.models import AttendanceCorrectionRequest, AttendanceRecord, EmployeeShiftAssignment, Holiday
from apps.attendance.services import derived_nonattendance_status, organization_today
from apps.audit.services import record_audit_event
from apps.core.permissions import IsOrganizationMember, has_organization_permission
from apps.departments.models import Branch, Department
from apps.employees.models import Employee, EmployeeAddress, EmployeeContact, EmployeeDocument, EmployeeEmergencyContact
from apps.leaves.models import LeaveApprovalEvent, LeaveBalanceEntry, LeaveRequest, LeaveNotification, LeaveType
from apps.leaves.services import accrue_employee_leave, balance_rows
from apps.payroll.models import PayrollPayment, PayrollRun
from apps.performance.models import Assessment, DevelopmentRecommendation, KPI, Objective, PerformanceImprovementPlan, PerformanceNotification
from apps.recruitment.models import RecruitmentNotification
from apps.training.models import TrainingCertificate, TrainingCourse, TrainingEnrollment, TrainingNotification
from apps.ess.models import AnnouncementAcknowledgement, ESSRequestEvent, GeneralHRRequest, HRAnnouncement, HRDocumentRequest, ProfileChangeRequest


class ESSPermission(BasePermission):
    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated or not IsOrganizationMember().has_permission(request, view): return False
        return has_organization_permission(request.membership, "ess.access") or has_organization_permission(request.membership, "ess.manage")


def current_employee(request):
    if not request.user.is_active:
        raise NotFound("Employee profile not found.")
    employee = Employee.objects.filter(organization=request.organization, user=request.user).first()
    if employee is None:
        raise NotFound("No employee profile is linked to this account.")
    if employee.status in {Employee.Status.SUSPENDED, Employee.Status.TERMINATED, Employee.Status.RESIGNED, Employee.Status.RETIRED, Employee.Status.INACTIVE}:
        raise PermissionDenied("Self-service access is unavailable for this employment status.")
    return employee


def can_manage(request):
    return has_organization_permission(request.membership, "ess.manage") or has_organization_permission(request.membership, "employee.manage")


def request_number(prefix, pk=None):
    token = str(pk).replace("-", "")[:8].upper() if pk else uuid4().hex[:8].upper()
    return f"{prefix}-{timezone.now():%Y%m%d}-{token}"


class ESSDashboardView(APIView):
    permission_classes = [ESSPermission]

    def get(self, request):
        employee = current_employee(request)
        today = organization_today(request.organization)
        can_read_overtime = any(has_organization_permission(request.membership, code) for code in ("attendance.manage", "attendance.read.all", "payroll.read.all"))
        attendance = AttendanceRecord.objects.filter(organization=request.organization, employee=employee)
        leave = LeaveRequest.objects.filter(organization=request.organization, employee=employee)
        active_leave_types = LeaveType.objects.filter(organization=request.organization, status="active")
        for leave_type in active_leave_types:
            accrue_employee_leave(request.organization, employee, leave_type, today)
        balances = [{"leave_type": row["leave_type"].name, **{key: str(value) for key, value in row.items() if key not in {"employee", "leave_type"}}} for row in balance_rows(employee, today)]
        payroll = PayrollRun.objects.filter(organization=request.organization, employee=employee, status__in=["approved", "locked"]).select_related("period").order_by("-period__year", "-period__month")
        assessment = Assessment.objects.filter(organization=request.organization, employee=employee, status=Assessment.Status.COMPLETED).order_by("-reviewed_at").first()
        objectives = Objective.objects.filter(organization=request.organization, employee=employee).exclude(status=Objective.Status.CANCELLED)
        training = TrainingEnrollment.objects.filter(organization=request.organization, employee=employee).exclude(status__in=["rejected", "cancelled"])
        corrections = AttendanceCorrectionRequest.objects.filter(organization=request.organization, employee=employee)
        profile_requests = ProfileChangeRequest.objects.filter(organization=request.organization, employee=employee)
        document_requests = HRDocumentRequest.objects.filter(organization=request.organization, employee=employee)
        requests = list(profile_requests.values("request_number", "status", "submitted_at")[:5]) + list(document_requests.values("request_number", "status", "submitted_at")[:5])
        requests.sort(key=lambda item: item["submitted_at"], reverse=True)
        courses = list(training.select_related("course").values("id", "status", "progress", "due_date", "course__title")[:5])
        return Response({
            "employee": {"id": str(employee.pk), "name": str(employee), "employee_number": employee.employee_number,
                "department": employee.department.name if employee.department_id else None,
                "position": employee.position.title if employee.position_id else None,
                "manager": str(employee.manager) if employee.manager_id else None,
                "status": employee.status, "hire_date": employee.hire_date},
            "attendance": {"today": (lambda row: ({key: value for key, value in row.items() if can_read_overtime or key != "overtime_minutes"} if row else {"status": derived_nonattendance_status(employee, today), "is_derived": True}))(attendance.filter(attendance_date=today).values("status", "clock_in_at", "clock_out_at", "net_working_minutes", "overtime_minutes").first()), "recent_days": attendance.filter(attendance_date__gte=today - timedelta(days=30)).count()},
            "leave": {"pending": leave.filter(status__in=["pending", "clarification"]).count(), "balances": balances, "recent": list(leave.values("id", "status", "start_date", "end_date", "total_days", "leave_type__name")[:5])},
            "latest_payroll": (lambda row: {"period": f"{row.period.year}-{row.period.month:02d}", "status": row.status, "net_salary": str(row.net_salary)} if row else None)(payroll.first()),
            "latest_performance": {"cycle": assessment.cycle.name, "status": assessment.status, "rating": str(assessment.overall_rating) if assessment.overall_rating is not None else None} if assessment else None,
            "objectives": list(objectives.values("id", "title", "progress", "status", "due_date")[:5]),
            "training": courses,
            "pending_tasks": profile_requests.filter(status__in=["submitted", "under_review"]).count() + document_requests.filter(status__in=["submitted", "under_review", "approved"]).count() + corrections.filter(status="pending").count(),
            "requests": requests,
            "notifications": self._notifications(request),
            "work_anniversaries": list(Employee.objects.filter(organization=request.organization, status=Employee.Status.ACTIVE, hire_date__month=today.month, hire_date__day__gte=today.day).exclude(pk=employee.pk).values("employee_number", "hire_date", "department__name")[:10]),
        })

    @staticmethod
    def _notifications(request):
        rows = []
        sources = [
            (LeaveNotification.objects.filter(organization=request.organization, recipient=request.user), "leave"),
            (PerformanceNotification.objects.filter(organization=request.organization, user=request.user), "performance"),
            (RecruitmentNotification.objects.filter(organization=request.organization, user=request.user), "recruitment"),
            (TrainingNotification.objects.filter(organization=request.organization, recipient=request.user), "training"),
        ]
        for queryset, source in sources:
            rows.extend({"id": str(row.pk), "source": source, "message": row.message, "created_at": row.created_at, "read": bool(row.read_at), "target_url": getattr(row, "target_url", "")} for row in queryset[:8])
        return sorted(rows, key=lambda row: row["created_at"], reverse=True)[:8]


class ESSProfileView(APIView):
    permission_classes = [ESSPermission]

    def get(self, request):
        employee = current_employee(request)
        return Response({
            "id": str(employee.pk), "employee_number": employee.employee_number,
            "first_name": employee.first_name, "middle_name": employee.middle_name, "last_name": employee.last_name,
            "preferred_name": employee.preferred_name, "date_of_birth": employee.date_of_birth,
            "gender": employee.gender, "nationality": employee.nationality, "marital_status": employee.marital_status,
            "hire_date": employee.hire_date,
            "employment_type": employee.employment_type, "status": employee.status,
            "department": employee.department.name if employee.department_id else None,
            "position": employee.position.title if employee.position_id else None,
            "manager": str(employee.manager) if employee.manager_id else None,
            "contacts": list(EmployeeContact.objects.filter(organization=request.organization, employee=employee).values("id", "kind", "value", "is_primary")),
            "addresses": list(EmployeeAddress.objects.filter(organization=request.organization, employee=employee).values("id", "kind", "line_1", "line_2", "city", "region", "postal_code", "country_code", "is_primary")),
            "emergency_contacts": list(EmployeeEmergencyContact.objects.filter(organization=request.organization, employee=employee).values("id", "name", "relationship", "phone", "email", "priority")),
            "contracts": list(employee.employment_contracts.values("id", "contract_type", "status", "start_date", "end_date")),
            "documents": [{"id": str(doc.pk), "name": doc.name, "type": doc.document_type, "download": f"/api/v1/employees/{employee.pk}/documents/{doc.pk}/download/"} for doc in EmployeeDocument.objects.filter(organization=request.organization, employee=employee) if doc.file],
        })


class ProfileChangeRequestSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProfileChangeRequest
        fields = ["id", "request_number", "status", "proposed_changes", "previous_values", "reviewer_comment", "submitted_at", "reviewed_at"]
        read_only_fields = ["id", "request_number", "status", "previous_values", "reviewer_comment", "submitted_at", "reviewed_at"]

    def validate_proposed_changes(self, value):
        permitted = {"preferred_name", "first_name", "middle_name", "last_name", "date_of_birth", "nationality", "gender", "marital_status"}
        if not isinstance(value, dict) or not value or set(value) - permitted:
            raise serializers.ValidationError("Submit non-empty changes using permitted profile fields only.")
        limits = {"first_name": 100, "middle_name": 100, "last_name": 100, "nationality": 80, "preferred_name": 100}
        for name, maximum in limits.items():
            if name in value and (not isinstance(value[name], str) or len(value[name]) > maximum):
                raise serializers.ValidationError({name: f"Enter text up to {maximum} characters."})
        if "date_of_birth" in value and value["date_of_birth"]:
            from datetime import date
            try:
                birthday = date.fromisoformat(value["date_of_birth"])
                if birthday > timezone.localdate(): raise ValueError("future")
            except (TypeError, ValueError) as exc: raise serializers.ValidationError({"date_of_birth": "Provide a valid ISO date."}) from exc
        if "gender" in value and value["gender"] not in {choice[0] for choice in Employee.Gender.choices}:
            raise serializers.ValidationError({"gender": "Choose a supported gender option."})
        if "marital_status" in value and value["marital_status"] not in {choice[0] for choice in Employee.MaritalStatus.choices}:
            raise serializers.ValidationError({"marital_status": "Choose a supported marital status."})
        return value


class ESSRequestViewSet(ModelViewSet):
    permission_classes = [ESSPermission]
    serializer_class = ProfileChangeRequestSerializer
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        if can_manage(self.request):
            return ProfileChangeRequest.objects.filter(organization=self.request.organization, status__in=["submitted", "under_review"])
        return ProfileChangeRequest.objects.filter(organization=self.request.organization, employee=current_employee(self.request))

    def perform_create(self, serializer):
        employee = current_employee(self.request)
        item = serializer.save(organization=self.request.organization, employee=employee, status="draft", request_number=request_number("ESS", None))
        record_audit_event(request=self.request, action="ess.profile_change_draft", entity_type="ess_profile_change", object_id=item.pk)

    def perform_update(self, serializer):
        item = serializer.instance
        if item.status != "draft" or item.employee.user_id != self.request.user.pk:
            raise PermissionDenied("Only your draft request may be edited.")
        serializer.save()

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def submit(self, request, pk=None):
        item = self.get_object()
        if item.employee.user_id != request.user.pk or item.status != "draft":
            raise ValidationError({"status": "Only your draft request can be submitted."})
        item.previous_values = {}
        for key, value in item.proposed_changes.items():
            if key in {"first_name", "middle_name", "last_name", "preferred_name", "date_of_birth", "nationality"}:
                previous = getattr(item.employee, key)
                item.previous_values[key] = previous.isoformat() if hasattr(previous, "isoformat") and previous else previous
        item.status = "submitted"
        item.submitted_at = timezone.now()
        item.save(update_fields=["status", "submitted_at", "previous_values", "updated_at"])
        ESSRequestEvent.objects.create(organization=request.organization, request_type="profile_change", request_id=item.pk, actor=request.user, action="submitted")
        record_audit_event(request=request, action="ess.profile_change_submitted", entity_type="ess_profile_change", object_id=item.pk)
        return Response(self.get_serializer(item).data)

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def review(self, request, pk=None):
        if not can_manage(request):
            raise PermissionDenied("HR review permission is required.")
        item = self.get_object()
        decision = request.data.get("decision")
        comment = str(request.data.get("comment", "")).strip()
        if item.status not in {"submitted", "under_review"} or decision not in {"under_review", "approved", "rejected"}:
            raise ValidationError({"decision": "Choose under_review, approved, or rejected for a pending request."})
        if decision in {"approved", "rejected"} and not comment:
            raise ValidationError({"comment": "A decision comment is required."})
        if decision == "approved":
            changed_fields = []
            for field, value in item.proposed_changes.items():
                if field == "date_of_birth" and value:
                    from datetime import date
                    try: value = date.fromisoformat(value)
                    except (TypeError, ValueError) as exc: raise ValidationError({field: "Provide a valid ISO date."}) from exc
                setattr(item.employee, field, value)
                changed_fields.append(field)
            if changed_fields:
                item.employee.save(update_fields=[*changed_fields, "updated_at"])
        item.status, item.reviewer, item.reviewer_comment, item.reviewed_at = decision, request.user, comment, timezone.now()
        item.save(update_fields=["status", "reviewer", "reviewer_comment", "reviewed_at", "updated_at"])
        ESSRequestEvent.objects.create(organization=request.organization, request_type="profile_change", request_id=item.pk, actor=request.user, action=decision, comment=comment)
        record_audit_event(request=request, action=f"ess.profile_change_{decision}", entity_type="ess_profile_change", object_id=item.pk)
        return Response(self.get_serializer(item).data)


class HRDocumentRequestSerializer(serializers.ModelSerializer):
    available_documents = serializers.SerializerMethodField()
    class Meta:
        model = HRDocumentRequest
        fields = ["id", "request_number", "document_type", "details", "status", "reviewer_comment", "submitted_at", "reviewed_at", "issued_document", "available_documents"]
        read_only_fields = ["id", "request_number", "status", "reviewer_comment", "submitted_at", "reviewed_at", "issued_document"]
    def get_available_documents(self, obj):
        request = self.context.get("request")
        if not request or not can_manage(request): return []
        return list(EmployeeDocument.objects.filter(organization=obj.organization, employee=obj.employee, file__gt="").values("id", "name"))


class HRDocumentRequestViewSet(ModelViewSet):
    serializer_class = HRDocumentRequestSerializer
    permission_classes = [ESSPermission]
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        if can_manage(self.request): return HRDocumentRequest.objects.filter(organization=self.request.organization)
        return HRDocumentRequest.objects.filter(organization=self.request.organization, employee=current_employee(self.request))

    def perform_create(self, serializer):
        employee = current_employee(self.request)
        item = serializer.save(organization=self.request.organization, employee=employee, request_number=request_number("DOC", None))
        ESSRequestEvent.objects.create(organization=self.request.organization, request_type="document", request_id=item.pk, actor=self.request.user, action="submitted")
        record_audit_event(request=self.request, action="ess.document_request_submitted", entity_type="ess_document_request", object_id=item.pk, metadata={"type": item.document_type})

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def review(self, request, pk=None):
        if not can_manage(request):
            raise PermissionDenied("HR review permission is required.")
        item = self.get_object()
        decision, comment = request.data.get("decision"), str(request.data.get("comment", "")).strip()
        if item.status not in {"submitted", "under_review", "approved"} or decision not in {"under_review", "approved", "rejected", "issued"}:
            raise ValidationError({"decision": "Invalid document request transition."})
        if decision == "issued":
            if item.status != "approved":
                raise ValidationError({"status": "Approve the request before issuing a document."})
            document_id = request.data.get("issued_document")
            issued_document = EmployeeDocument.objects.filter(pk=document_id, organization=request.organization, employee=item.employee).first()
            if issued_document is None or not issued_document.file:
                raise ValidationError({"issued_document": "Select an existing private document for this employee."})
            item.issued_document = issued_document
        if decision in {"approved", "rejected", "issued"} and not comment:
            raise ValidationError({"comment": "An HR comment is required."})
        item.status, item.reviewer, item.reviewer_comment, item.reviewed_at = decision, request.user, comment, timezone.now()
        item.save(update_fields=["status", "reviewer", "reviewer_comment", "reviewed_at", "issued_document", "updated_at"])
        ESSRequestEvent.objects.create(organization=request.organization, request_type="document", request_id=item.pk, actor=request.user, action=decision, comment=comment)
        record_audit_event(request=request, action=f"ess.document_request_{decision}", entity_type="ess_document_request", object_id=item.pk)
        return Response(self.get_serializer(item).data)


class GeneralRequestSerializer(serializers.ModelSerializer):
    class Meta:
        model = GeneralHRRequest
        fields = ["id", "request_number", "subject", "description", "category", "status", "reviewer_comment", "submitted_at"]
        read_only_fields = ["id", "request_number", "status", "reviewer_comment", "submitted_at"]


class GeneralRequestViewSet(ModelViewSet):
    serializer_class = GeneralRequestSerializer
    permission_classes = [ESSPermission]
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        if can_manage(self.request): return GeneralHRRequest.objects.filter(organization=self.request.organization)
        return GeneralHRRequest.objects.filter(organization=self.request.organization, employee=current_employee(self.request))

    def perform_create(self, serializer):
        employee = current_employee(self.request)
        item = serializer.save(organization=self.request.organization, employee=employee, request_number=request_number("HR", None))
        ESSRequestEvent.objects.create(organization=self.request.organization, request_type="general", request_id=item.pk, actor=self.request.user, action="submitted")
        record_audit_event(request=self.request, action="ess.general_request_submitted", entity_type="ess_general_request", object_id=item.pk)

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def review(self, request, pk=None):
        if not can_manage(request): raise PermissionDenied("HR review permission is required.")
        item = self.get_object()
        decision, comment = request.data.get("decision"), str(request.data.get("comment", "")).strip()
        if item.status not in {"submitted", "under_review"} or decision not in {"under_review", "approved", "rejected", "closed"}:
            raise ValidationError({"decision": "Invalid request transition."})
        if decision in {"approved", "rejected", "closed"} and not comment:
            raise ValidationError({"comment": "A review comment is required."})
        item.status, item.reviewer, item.reviewer_comment, item.reviewed_at = decision, request.user, comment, timezone.now()
        item.save(update_fields=["status", "reviewer", "reviewer_comment", "reviewed_at", "updated_at"])
        ESSRequestEvent.objects.create(organization=request.organization, request_type="general", request_id=item.pk, actor=request.user, action=decision, comment=comment)
        record_audit_event(request=request, action=f"ess.general_request_{decision}", entity_type="ess_general_request", object_id=item.pk)
        return Response(self.get_serializer(item).data)


class AnnouncementSerializer(serializers.ModelSerializer):
    acknowledged = serializers.SerializerMethodField()
    class Meta:
        model = HRAnnouncement
        fields = ["id", "title", "body", "status", "publish_at", "expires_at", "requires_acknowledgement", "departments", "branches", "target_employee_statuses", "acknowledged", "created_at"]
        read_only_fields = ["id", "created_at", "acknowledged", "status"]
    def validate(self, attrs):
        publish_at = attrs.get("publish_at", getattr(self.instance, "publish_at", None))
        expires_at = attrs.get("expires_at", getattr(self.instance, "expires_at", None))
        if publish_at and expires_at and expires_at <= publish_at:
            raise serializers.ValidationError({"expires_at": "Expiry must follow publication."})
        statuses = attrs.get("target_employee_statuses", getattr(self.instance, "target_employee_statuses", []))
        if not isinstance(statuses, list) or any(value not in Employee.Status.values for value in statuses):
            raise serializers.ValidationError({"target_employee_statuses": "Choose valid employee statuses."})
        return attrs
    def validate_departments(self, value):
        request = self.context.get("request")
        if any(item.organization_id != request.organization.pk for item in value):
            raise serializers.ValidationError("Departments must belong to this organization.")
        return value
    def validate_branches(self, value):
        request = self.context.get("request")
        if any(item.organization_id != request.organization.pk for item in value):
            raise serializers.ValidationError("Branches must belong to this organization.")
        return value
    def get_acknowledged(self, obj):
        employee = getattr(self.context.get("request"), "ess_employee", None)
        return bool(employee and obj.acknowledgements.filter(employee=employee).exists())


class HRAnnouncementViewSet(ModelViewSet):
    serializer_class = AnnouncementSerializer
    permission_classes = [ESSPermission]
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        qs = HRAnnouncement.objects.filter(organization=self.request.organization)
        if can_manage(self.request):
            return qs
        employee = current_employee(self.request)
        now = timezone.now()
        qs = qs.filter(status="published", publish_at__lte=now).filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))
        qs = qs.filter(Q(departments__isnull=True) | Q(departments=employee.department))
        qs = qs.filter(Q(branches__isnull=True) | Q(branches=employee.branch))
        self.request.ess_employee = employee
        return qs.distinct()

    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())
        if not can_manage(request):
            queryset = [item for item in queryset if not item.target_employee_statuses or request.ess_employee.status in item.target_employee_statuses]
        page = self.paginate_queryset(queryset)
        serializer = self.get_serializer(page if page is not None else queryset, many=True)
        return self.get_paginated_response(serializer.data) if page is not None else Response(serializer.data)

    def get_object(self):
        obj = super().get_object()
        if not can_manage(self.request):
            employee = current_employee(self.request)
            if obj.target_employee_statuses and employee.status not in obj.target_employee_statuses:
                raise NotFound("Announcement not found.")
        return obj

    def perform_create(self, serializer):
        if not can_manage(self.request):
            raise PermissionDenied("HR announcement permission is required.")
        item = serializer.save(organization=self.request.organization, created_by=self.request.user, status="draft")
        record_audit_event(request=self.request, action="ess.announcement_created", entity_type="ess_announcement", object_id=item.pk)

    def perform_update(self, serializer):
        if not can_manage(self.request) or serializer.instance.status != "draft":
            raise PermissionDenied("Only HR may edit draft announcements.")
        item = serializer.save()
        record_audit_event(request=self.request, action="ess.announcement_updated", entity_type="ess_announcement", object_id=item.pk)

    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        if not can_manage(request): raise PermissionDenied("HR announcement permission is required.")
        item = self.get_object()
        if item.status != "draft": raise ValidationError({"status": "Only drafts can be published."})
        item.status = "published"
        item.publish_at = item.publish_at or timezone.now()
        item.full_clean()
        item.save(update_fields=["status", "publish_at", "updated_at"])
        record_audit_event(request=request, action="ess.announcement_published", entity_type="ess_announcement", object_id=item.pk)
        return Response(self.get_serializer(item).data)

    @action(detail=True, methods=["post"])
    def archive(self, request, pk=None):
        if not can_manage(request): raise PermissionDenied("HR announcement permission is required.")
        item = self.get_object()
        if item.status != "published": raise ValidationError({"status": "Only published announcements can be archived."})
        item.status = "archived"
        item.save(update_fields=["status", "updated_at"])
        record_audit_event(request=request, action="ess.announcement_archived", entity_type="ess_announcement", object_id=item.pk)
        return Response(self.get_serializer(item).data)

    @action(detail=True, methods=["post"])
    def acknowledge(self, request, pk=None):
        employee = current_employee(request)
        item = self.get_object()
        if item.requires_acknowledgement:
            AnnouncementAcknowledgement.objects.get_or_create(organization=request.organization, announcement=item, employee=employee)
        record_audit_event(request=request, action="ess.announcement_acknowledged", entity_type="ess_announcement", object_id=item.pk)
        return Response({"acknowledged": True})


class ESSPayrollView(APIView):
    permission_classes = [ESSPermission]
    def get(self, request):
        employee = current_employee(request)
        runs = PayrollRun.objects.filter(organization=request.organization, employee=employee, status__in=["approved", "locked"]).select_related("period").order_by("-period__year", "-period__month")
        payments = {payment.run_id: payment for payment in PayrollPayment.objects.filter(organization=request.organization, run__employee=employee, run__status__in=["approved", "locked"])}
        return Response({"results": [{"id": str(run.pk), "year": run.period.year, "month": run.period.month, "payment_date": run.period.payment_date, "period_status": run.period.status, "run_status": run.status, "payment_status": payments[run.pk].status if run.pk in payments else "not_recorded", "net_salary": str(run.net_salary), "gross_salary": str(run.gross_salary), "paye": str(run.paye), "employee_pension": str(run.employee_pension), "employee_deductions": str(run.employee_deductions), "payslip_available": True} for run in runs[:50]]})


class ESSRequestsView(APIView):
    permission_classes = [ESSPermission]
    def get(self, request):
        employee = current_employee(request)
        profile_changes = ProfileChangeRequest.objects.filter(organization=request.organization, employee=employee)
        documents = HRDocumentRequest.objects.filter(organization=request.organization, employee=employee)
        general = GeneralHRRequest.objects.filter(organization=request.organization, employee=employee)
        event_query = ESSRequestEvent.objects.filter(organization=request.organization).filter(
            Q(request_type="profile_change", request_id__in=profile_changes.values_list("id", flat=True))
            | Q(request_type="document", request_id__in=documents.values_list("id", flat=True))
            | Q(request_type="general", request_id__in=general.values_list("id", flat=True))
        )
        return Response({"profile_changes": profile_changes.values("id", "request_number", "status", "submitted_at", "reviewer_comment"), "document_requests": documents.values("id", "request_number", "document_type", "status", "submitted_at", "reviewer_comment", "issued_document_id"), "general_requests": general.values("id", "request_number", "subject", "category", "status", "submitted_at", "reviewer_comment"), "attendance_corrections": AttendanceCorrectionRequest.objects.filter(organization=request.organization, employee=employee).values("id", "attendance_date", "status", "reason", "review_reason", "created_at"), "leave_requests": LeaveRequest.objects.filter(organization=request.organization, employee=employee).values("id", "status", "start_date", "end_date", "total_days", "leave_type__name", "submitted_at"), "decision_history": event_query.values("request_type", "request_id", "action", "comment", "actor__first_name", "actor__last_name", "created_at")})


class ESSAttendanceView(APIView):
    permission_classes = [ESSPermission]
    def get(self, request):
        employee = current_employee(request)
        can_read_overtime = any(has_organization_permission(request.membership, code) for code in ("attendance.manage", "attendance.read.all", "payroll.read.all"))
        records = AttendanceRecord.objects.filter(organization=request.organization, employee=employee).order_by("-attendance_date")[:60]
        shifts = EmployeeShiftAssignment.objects.filter(organization=request.organization, employee=employee).select_related("shift").order_by("-effective_from")[:12]
        holidays = Holiday.objects.filter(organization=request.organization, date__gte=organization_today(request.organization)).filter(Q(branches__isnull=True) | Q(branches=employee.branch)).distinct()[:20]
        return Response({"history": [{"date": row.attendance_date, "status": row.status, "clock_in": row.clock_in_at, "clock_out": row.clock_out_at, "break_minutes": row.break_duration_minutes, "working_minutes": row.net_working_minutes, **({"overtime_minutes": row.overtime_minutes} if can_read_overtime else {})} for row in records], "shifts": [{"name": row.shift.name, "effective_from": row.effective_from, "effective_to": row.effective_to} for row in shifts], "holidays": list(holidays.values("name", "date", "description"))})


class ESSNotificationsView(APIView):
    permission_classes = [ESSPermission]
    notification_models = {
        "leave": (LeaveNotification, "recipient_id"),
        "performance": (PerformanceNotification, "user_id"),
        "recruitment": (RecruitmentNotification, "user_id"),
        "training": (TrainingNotification, "recipient_id"),
    }
    def get(self, request):
        current_employee(request)
        rows = []
        for source, (model, recipient_field) in self.notification_models.items():
            queryset = model.objects.filter(organization=request.organization, **{recipient_field: request.user.pk})
            for row in queryset[:50]:
                rows.append({"id": str(row.pk), "source": source, "message": row.message, "created_at": row.created_at, "read_at": row.read_at, "target_url": getattr(row, "target_url", "")})
        rows.sort(key=lambda item: item["created_at"], reverse=True)
        return Response({"count": len(rows), "results": rows[:50]})
    def patch(self, request):
        current_employee(request)
        source, notification_id = request.data.get("source"), request.data.get("id")
        if source not in self.notification_models or not notification_id:
            raise ValidationError({"notification": "Provide an allowed source and notification ID."})
        model, recipient_field = self.notification_models[source]
        updated = model.objects.filter(pk=notification_id, organization=request.organization, **{recipient_field: request.user.pk}, read_at__isnull=True).update(read_at=timezone.now())
        if not updated and not model.objects.filter(pk=notification_id, organization=request.organization, **{recipient_field: request.user.pk}).exists():
            raise NotFound("Notification not found.")
        record_audit_event(request=request, action="ess.notification_read", entity_type=f"{source}_notification", object_id=notification_id)
        return Response({"read": True})


class ESSTrainingView(APIView):
    permission_classes = [ESSPermission]
    def get(self, request):
        employee = current_employee(request)
        enrollments = TrainingEnrollment.objects.filter(organization=request.organization, employee=employee).select_related("course")
        available = TrainingCourse.objects.filter(organization=request.organization, status="published")
        certificates = TrainingCertificate.objects.filter(organization=request.organization, enrollment__employee=employee).select_related("enrollment__course")
        return Response({"enrollments": list(enrollments.values("id", "status", "progress", "due_date", "course__title", "course__start_date", "course__end_date")), "available": list(available.values("id", "title", "category", "delivery_method", "start_date", "end_date")), "certificates": list(certificates.values("id", "certificate_number", "issued_on", "expires_on", "enrollment__course__title"))})


class ESSPerformanceView(APIView):
    permission_classes = [ESSPermission]
    def get(self, request):
        employee = current_employee(request)
        assessments = Assessment.objects.filter(organization=request.organization, employee=employee, status=Assessment.Status.COMPLETED).select_related("cycle").order_by("-reviewed_at")
        return Response({"objectives": list(Objective.objects.filter(organization=request.organization, employee=employee).values("id", "title", "description", "progress", "status", "due_date")), "kpis": list(KPI.objects.filter(organization=request.organization, objective__employee=employee).values("id", "name", "target", "actual", "achievement")), "assessments": list(assessments.values("id", "cycle__name", "status", "overall_rating", "manager_review", "reviewed_at")), "recommendations": list(DevelopmentRecommendation.objects.filter(organization=request.organization, employee=employee).values("id", "title", "status", "priority", "recommended_subjects", "suggested_completion_date")), "improvement_plans": list(PerformanceImprovementPlan.objects.filter(organization=request.organization, employee=employee).values("id", "title", "status", "cycle__ends_on"))})
