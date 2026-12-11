from datetime import date, timedelta
from decimal import Decimal
from pathlib import PurePath
from uuid import UUID, uuid4

from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import filters, status
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import ModelViewSet, ReadOnlyModelViewSet

from apps.accounts.models import Membership
from apps.attendance.models import AttendanceRecord
from apps.attendance.services import organization_today
from apps.audit.services import record_audit_event
from apps.core.permissions import IsOrganizationMember, has_organization_permission
from apps.core.uploads import validate_private_upload
from apps.employees.models import Employee
from apps.leaves.models import (
    LeaveApproval,
    LeaveApprovalEvent,
    LeaveBalanceEntry,
    LeaveNotification,
    LeavePolicy,
    LeaveRequest,
    LeaveType,
    LeaveWorkflowStep,
)
from apps.leaves.serializers import (
    LeaveActionSerializer,
    LeaveAdjustmentSerializer,
    LeaveApprovalSerializer,
    LeaveBalanceEntrySerializer,
    LeaveCalendarQuerySerializer,
    LeaveDelegationSerializer,
    LeaveNotificationSerializer,
    LeavePolicySerializer,
    LeaveRequestCreateSerializer,
    LeaveRequestSerializer,
    LeaveTypeSerializer,
    LeaveWorkflowStepSerializer,
)
from apps.leaves.services import (
    accrue_employee_leave,
    balance_rows,
    calculate_leave_days,
    create_approval_tasks,
    create_leave_notification,
    delegate_leave_approval,
    ensure_balance_available,
    find_overlapping_request,
    get_leave_policy,
    has_full_day_approved_leave,
    leave_year_end,
    leave_year_start,
    respond_to_clarification,
    review_leave_request,
    workflow_recipients,
    workflow_steps_for,
)


READ_PERMISSIONS = ("leave.read.all", "leave.read.team", "leave.read.self")


def has_permission(request, *codes):
    return any(has_organization_permission(request.membership, code) for code in codes)


def require_permission(request, *codes):
    if not has_permission(request, *codes):
        raise PermissionDenied("You do not have permission to access this leave operation.")


def employee_scope(request):
    employees = Employee.objects.filter(organization_id=request.organization.pk).select_related(
        "department", "branch", "manager", "user"
    )
    if has_organization_permission(request.membership, "leave.read.all"):
        return employees
    result = employees.none()
    if has_organization_permission(request.membership, "leave.read.self"):
        result = result | employees.filter(user_id=request.user.pk)
    if has_organization_permission(request.membership, "leave.read.team"):
        result = result | employees.filter(manager__user_id=request.user.pk)
    return result.distinct()


def get_self_employee(request, *, lock=False):
    queryset = Employee.objects.filter(
        organization_id=request.organization.pk,
        user_id=request.user.pk,
    )
    if lock:
        queryset = queryset.select_for_update()
    count = queryset.count()
    if count == 0:
        raise NotFound("No employee profile is linked to this account.")
    if count > 1:
        raise ValidationError({"employee": "More than one employee profile is linked to this account."})
    return queryset.select_related("manager", "user", "department", "branch").get()


class LeavePagination(PageNumberPagination):
    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100


class LeaveReadPermission(BasePermission):
    def has_permission(self, request, view):
        return has_permission(request, *READ_PERMISSIONS)


class LeaveSetupPermission(BasePermission):
    def has_permission(self, request, view):
        if request.method in {"GET", "HEAD"}:
            return has_permission(request, "leave.read.all", "leave.manage", "leave.apply")
        return has_organization_permission(request.membership, "leave.manage")


class LeaveWorkflowPermission(BasePermission):
    def has_permission(self, request, view):
        return has_organization_permission(request.membership, "leave.workflow.manage")


class LeaveRequestPermission(BasePermission):
    def has_permission(self, request, view):
        action_name = getattr(view, "action", "")
        if action_name in {"list", "retrieve"}:
            return has_permission(request, *READ_PERMISSIONS)
        if action_name == "create":
            return has_organization_permission(request.membership, "leave.apply")
        if action_name in {"approve", "reject", "request_clarification", "delegate"}:
            return has_permission(request, "leave.approve.team", "leave.approve.all")
        if action_name in {"respond", "cancel", "document"}:
            return has_permission(request, *READ_PERMISSIONS) or has_organization_permission(
                request.membership, "leave.apply"
            )
        return False


class LeaveTypeViewSet(ModelViewSet):
    serializer_class = LeaveTypeSerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember, LeaveSetupPermission]
    pagination_class = LeavePagination
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["name", "code", "description"]
    ordering_fields = ["name", "code", "status", "annual_entitlement"]
    ordering = ["name"]
    http_method_names = ["get", "post", "put", "patch", "head", "options"]

    def get_queryset(self):
        queryset = LeaveType.objects.filter(organization_id=self.request.organization.pk)
        status_value = self.request.query_params.get("status")
        if status_value:
            queryset = queryset.filter(status=status_value)
        return queryset

    def perform_create(self, serializer):
        leave_type = serializer.save(organization=self.request.organization)
        record_audit_event(
            request=self.request,
            action="leave.type_created",
            entity_type="leave_type",
            object_id=leave_type.pk,
            metadata={"code": leave_type.code},
        )

    def perform_update(self, serializer):
        fields = sorted(serializer.validated_data.keys())
        leave_type = serializer.save()
        record_audit_event(
            request=self.request,
            action="leave.type_updated",
            entity_type="leave_type",
            object_id=leave_type.pk,
            metadata={"fields": fields},
        )


class LeavePolicyView(APIView):
    permission_classes = [IsAuthenticated, IsOrganizationMember]

    def get(self, request):
        require_permission(request, "leave.read.all", "leave.manage")
        policy, _created = LeavePolicy.objects.get_or_create(organization=request.organization)
        return Response(LeavePolicySerializer(policy).data)

    def patch(self, request):
        require_permission(request, "leave.manage")
        policy, _created = LeavePolicy.objects.get_or_create(organization=request.organization)
        serializer = LeavePolicySerializer(policy, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        updated = serializer.save()
        record_audit_event(
            request=request,
            action="leave.policy_updated",
            entity_type="leave_policy",
            object_id=updated.pk,
            metadata={"fields": sorted(serializer.validated_data.keys())},
        )
        return Response(LeavePolicySerializer(updated).data)


class LeaveWorkflowStepViewSet(ModelViewSet):
    serializer_class = LeaveWorkflowStepSerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember, LeaveWorkflowPermission]
    pagination_class = LeavePagination
    http_method_names = ["get", "post", "put", "patch", "head", "options"]

    def get_queryset(self):
        queryset = LeaveWorkflowStep.objects.filter(
            organization_id=self.request.organization.pk
        ).select_related("leave_type", "approver_employee")
        leave_type = self.request.query_params.get("leave_type")
        if leave_type:
            try:
                UUID(leave_type)
            except ValueError as exc:
                raise ValidationError({"leave_type": "Provide a valid leave type UUID."}) from exc
            queryset = queryset.filter(Q(leave_type_id=leave_type) | Q(leave_type__isnull=True))
        return queryset

    def perform_create(self, serializer):
        item = serializer.save(organization=self.request.organization)
        record_audit_event(
            request=self.request,
            action="leave.workflow_step_created",
            entity_type="leave_workflow_step",
            object_id=item.pk,
            metadata={"sequence": item.sequence, "approver_type": item.approver_type},
        )

    def perform_update(self, serializer):
        fields = sorted(serializer.validated_data.keys())
        item = serializer.save()
        record_audit_event(
            request=self.request,
            action="leave.workflow_step_updated",
            entity_type="leave_workflow_step",
            object_id=item.pk,
            metadata={"fields": fields},
        )


class LeaveRequestViewSet(ModelViewSet):
    serializer_class = LeaveRequestSerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember, LeaveRequestPermission]
    pagination_class = LeavePagination
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    http_method_names = ["get", "post", "head", "options"]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = [
        "employee__employee_number",
        "employee__first_name",
        "employee__last_name",
        "leave_type__name",
        "reason",
    ]
    ordering_fields = ["start_date", "end_date", "submitted_at", "status", "total_days"]
    ordering = ["-submitted_at"]

    def get_serializer_class(self):
        if self.action == "create":
            return LeaveRequestCreateSerializer
        return LeaveRequestSerializer

    def get_queryset(self):
        if self.action in {"approve", "reject", "request_clarification", "delegate"} and has_organization_permission(
            self.request.membership,
            "leave.approve.all",
        ):
            employees = Employee.objects.filter(organization_id=self.request.organization.pk)
        else:
            employees = employee_scope(self.request)
            if self.action in {"approve", "reject", "request_clarification", "delegate"}:
                role_codes = self.request.membership.roles.values_list("code", flat=True)
                approver_employee_ids = LeaveApproval.objects.filter(
                    organization_id=self.request.organization.pk,
                    status=LeaveApproval.Status.PENDING,
                ).filter(
                    Q(assigned_to_id=self.request.user.pk)
                    | Q(
                        assigned_to__isnull=True,
                        approver_type=LeaveWorkflowStep.ApproverType.MANAGER,
                        leave_request__employee__manager__user_id=self.request.user.pk,
                    )
                    | Q(
                        assigned_to__isnull=True,
                        approver_type=LeaveWorkflowStep.ApproverType.ROLE,
                        approver_role_code__in=role_codes,
                    )
                ).values_list("leave_request__employee_id", flat=True)
                employees = Employee.objects.filter(
                    organization_id=self.request.organization.pk
                ).filter(Q(pk__in=employees.values("pk")) | Q(pk__in=approver_employee_ids))
        queryset = LeaveRequest.objects.filter(
            organization_id=self.request.organization.pk,
            employee__in=employees,
        ).select_related(
            "employee",
            "employee__department",
            "employee__branch",
            "employee__manager",
            "employee__user",
            "leave_type",
        ).prefetch_related(
            "approvals__events__actor",
            "approvals__assigned_to",
            "approvals__delegations__delegated_by",
            "approvals__delegations__previous_assignee",
            "approvals__delegations__delegate_to",
        )
        status_value = self.request.query_params.get("status")
        if status_value:
            valid = {value for value, _label in LeaveRequest.Status.choices}
            if status_value not in valid:
                raise ValidationError({"status": "Choose a valid leave request status."})
            queryset = queryset.filter(status=status_value)
        filters_map = (
            ("employee", "employee_id"),
            ("department", "employee__department_id"),
            ("branch", "employee__branch_id"),
            ("leave_type", "leave_type_id"),
        )
        for parameter, field in filters_map:
            value = self.request.query_params.get(parameter)
            if value:
                try:
                    UUID(value)
                except ValueError as exc:
                    raise ValidationError({parameter: "Provide a valid UUID."}) from exc
                queryset = queryset.filter(**{field: value})
        date_from = self.request.query_params.get("from")
        date_to = self.request.query_params.get("to")
        parsed_from = self._date_filter(date_from, "from")
        parsed_to = self._date_filter(date_to, "to")
        if parsed_from and parsed_to and parsed_from > parsed_to:
            raise ValidationError({"to": "The end date must be on or after the start date."})
        if parsed_from:
            queryset = queryset.filter(end_date__gte=parsed_from)
        if parsed_to:
            queryset = queryset.filter(start_date__lte=parsed_to)
        return queryset.distinct()

    @staticmethod
    def _date_filter(value, field):
        if not value:
            return None
        try:
            return date.fromisoformat(value)
        except ValueError as exc:
            raise ValidationError({field: "Use a valid YYYY-MM-DD date."}) from exc

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        employee = get_self_employee(request, lock=True)
        serializer = LeaveRequestCreateSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        leave_type = values["leave_type"]
        if leave_type.status != LeaveType.Status.ACTIVE:
            raise ValidationError({"leave_type": "This leave type is inactive."})
        calculation = calculate_leave_days(
            employee,
            leave_type,
            values["start_date"],
            values["end_date"],
            half_day=values["half_day"],
        )
        if find_overlapping_request(employee, calculation["leave_dates"]):
            raise ValidationError({"start_date": "This request overlaps another pending or approved leave request."})
        accrue_employee_leave(
            request.organization,
            employee,
            leave_type,
            organization_today(request.organization),
        )
        if leave_type.is_paid:
            ensure_balance_available(employee, leave_type, calculation["leave_year_days"])
        workflow_steps = workflow_steps_for(request.organization, leave_type)
        if not workflow_steps:
            raise ValidationError({"workflow": "Configure an active approval workflow before submitting leave."})
        for step in workflow_steps:
            if not workflow_recipients(
                request.organization,
                employee,
                step.approver_type,
                step.approver_role_code,
                step.approver_employee,
            ):
                raise ValidationError(
                    {"workflow": f"No active approver is configured for workflow step {step.sequence}."}
                )
        document = values.get("supporting_document")
        if document:
            validate_private_upload(document)
        leave_request = LeaveRequest.objects.create(
            organization=request.organization,
            employee=employee,
            leave_type=leave_type,
            start_date=values["start_date"],
            end_date=values["end_date"],
            total_days=calculation["total_days"],
            leave_dates=calculation["leave_dates"],
            leave_year_days=calculation["leave_year_days"],
            half_day=values["half_day"],
            half_day_period=values.get("half_day_period", "") if values["half_day"] else "",
            reason=values["reason"],
        )
        if document:
            leave_request.supporting_document = document
            leave_request.save(update_fields=["supporting_document", "updated_at"])
        create_approval_tasks(leave_request, request)
        if employee.user_id:
            create_leave_notification(
                request.organization,
                employee.user_id,
                LeaveNotification.Kind.APPLICATION_SUBMITTED,
                "Your leave application was submitted.",
                f"request:{leave_request.pk}:submitted",
                leave_request,
            )
        return Response(
            LeaveRequestSerializer(leave_request, context=self.get_serializer_context()).data,
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        return self._review(request, pk, LeaveApprovalEvent.Action.APPROVED)

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        return self._review(request, pk, LeaveApprovalEvent.Action.REJECTED)

    @action(detail=True, methods=["post"], url_path="request-clarification")
    def request_clarification(self, request, pk=None):
        return self._review(request, pk, LeaveApprovalEvent.Action.CLARIFICATION)

    @action(detail=True, methods=["post"])
    def delegate(self, request, pk=None):
        leave_request = self.get_object()
        serializer = LeaveDelegationSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        updated = delegate_leave_approval(
            request,
            leave_request,
            serializer.validated_data["delegate_to"],
            serializer.validated_data["reason"],
        )
        return Response(LeaveRequestSerializer(updated, context=self.get_serializer_context()).data)

    def _review(self, request, pk, action_name):
        leave_request = self.get_object()
        serializer = LeaveActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = review_leave_request(request, leave_request, action_name, serializer.validated_data["comments"])
        return Response(LeaveRequestSerializer(updated, context=self.get_serializer_context()).data)

    @action(detail=True, methods=["post"])
    def respond(self, request, pk=None):
        leave_request = self.get_object()
        serializer = LeaveActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = respond_to_clarification(
            request,
            leave_request,
            serializer.validated_data["comments"],
        )
        return Response(LeaveRequestSerializer(updated, context=self.get_serializer_context()).data)

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def cancel(self, request, pk=None):
        leave_request = self.get_object()
        if leave_request.employee.user_id != request.user.pk:
            raise PermissionDenied("Employees can only cancel their own leave requests.")
        if leave_request.status not in {LeaveRequest.Status.PENDING, LeaveRequest.Status.CLARIFICATION}:
            raise ValidationError({"status": "Only pending requests can be cancelled."})
        leave_request = LeaveRequest.objects.select_for_update().get(pk=leave_request.pk)
        leave_request.status = LeaveRequest.Status.CANCELLED
        leave_request.save(update_fields=["status", "updated_at"])
        leave_request.approvals.filter(
            status__in=[LeaveApproval.Status.PENDING, LeaveApproval.Status.WAITING]
        ).update(status=LeaveApproval.Status.CANCELLED)
        record_audit_event(
            request=request,
            action="leave.request_cancelled",
            entity_type="leave_request",
            object_id=leave_request.pk,
        )
        return Response(LeaveRequestSerializer(leave_request, context=self.get_serializer_context()).data)

    @action(detail=True, methods=["get"])
    def document(self, request, pk=None):
        leave_request = self.get_object()
        if not leave_request.supporting_document:
            raise NotFound("This leave request has no supporting document.")
        file_name = PurePath(leave_request.supporting_document.name).name
        response = FileResponse(
            leave_request.supporting_document.open("rb"),
            as_attachment=True,
            filename=file_name,
        )
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response


class LeaveApprovalInboxView(APIView):
    permission_classes = [IsAuthenticated, IsOrganizationMember]
    pagination_class = LeavePagination

    def get(self, request):
        require_permission(request, "leave.approve.team", "leave.approve.all")
        approvals = LeaveApproval.objects.filter(
            organization_id=request.organization.pk,
            status=LeaveApproval.Status.PENDING,
            leave_request__status=LeaveRequest.Status.PENDING,
        ).select_related(
            "leave_request__employee",
            "leave_request__leave_type",
            "assigned_to",
        ).prefetch_related(
            "leave_request__approvals__events__actor",
            "leave_request__approvals__delegations__delegated_by",
            "leave_request__approvals__delegations__previous_assignee",
            "leave_request__approvals__delegations__delegate_to",
        )
        if not has_organization_permission(request.membership, "leave.approve.all"):
            role_codes = request.membership.roles.values_list("code", flat=True)
            approvals = approvals.filter(
                Q(assigned_to_id=request.user.pk)
                | Q(
                    assigned_to__isnull=True,
                    approver_type=LeaveWorkflowStep.ApproverType.MANAGER,
                    leave_request__employee__manager__user_id=request.user.pk,
                )
                | Q(
                    assigned_to__isnull=True,
                    approver_type=LeaveWorkflowStep.ApproverType.ROLE,
                    approver_role_code__in=role_codes,
                )
            )
        paginator = LeavePagination()
        page = paginator.paginate_queryset(approvals.order_by("leave_request__submitted_at"), request, view=self)
        results = [
            {
                "approval": LeaveApprovalSerializer(item).data,
                "request": LeaveRequestSerializer(
                    item.leave_request,
                    context={"request": request},
                ).data,
            }
            for item in page
        ]
        return paginator.get_paginated_response(results)


class LeaveApproverDelegatesView(APIView):
    permission_classes = [IsAuthenticated, IsOrganizationMember]
    pagination_class = LeavePagination

    def get(self, request):
        require_permission(request, "leave.approve.team", "leave.approve.all")
        memberships = (
            Membership.objects.filter(
                organization_id=request.organization.pk,
                status=Membership.Status.ACTIVE,
                roles__permissions__code__in=["leave.approve.team", "leave.approve.all"],
            )
            .exclude(user_id=request.user.pk)
            .select_related("user")
            .distinct()
            .order_by("user__first_name", "user__last_name", "user__email")
        )
        paginator = LeavePagination()
        page = paginator.paginate_queryset(memberships, request, view=self)
        return paginator.get_paginated_response(
            [
                {
                    "id": str(item.user_id),
                    "name": f"{item.user.first_name} {item.user.last_name}".strip(),
                    "email": item.user.email,
                }
                for item in page
            ]
        )


class LeaveBalanceView(APIView):
    permission_classes = [IsAuthenticated, IsOrganizationMember, LeaveReadPermission]
    pagination_class = LeavePagination

    def get(self, request):
        employees = employee_scope(request).order_by("last_name", "first_name")
        raw_employee = request.query_params.get("employee")
        if raw_employee:
            try:
                UUID(raw_employee)
            except ValueError as exc:
                raise ValidationError({"employee": "Provide a valid UUID."}) from exc
            employees = employees.filter(pk=raw_employee)
        target_date = organization_today(request.organization)
        leave_type_id = request.query_params.get("leave_type")
        if leave_type_id:
            try:
                UUID(leave_type_id)
            except ValueError as exc:
                raise ValidationError({"leave_type": "Provide a valid UUID."}) from exc
        results = []
        leave_types = list(
            LeaveType.objects.filter(
                organization_id=request.organization.pk,
                status=LeaveType.Status.ACTIVE,
            )
        )
        for employee in employees:
            for leave_type in leave_types:
                accrue_employee_leave(request.organization, employee, leave_type, target_date)
            for row in balance_rows(employee, target_date):
                if leave_type_id and str(row["leave_type"].pk) != leave_type_id:
                    continue
                results.append(
                    {
                        "employee": str(employee.pk),
                        "employee_name": f"{employee.first_name} {employee.last_name}".strip(),
                        "leave_type": str(row["leave_type"].pk),
                        "leave_type_name": row["leave_type"].name,
                        **{
                            key: str(value) if isinstance(value, Decimal) else value.isoformat() if isinstance(value, date) else value
                            for key, value in row.items()
                            if key not in {"employee", "leave_type"}
                        },
                    }
                )
        paginator = LeavePagination()
        page = paginator.paginate_queryset(results, request, view=self)
        return paginator.get_paginated_response(page)


class LeaveBalanceEntryViewSet(ReadOnlyModelViewSet):
    serializer_class = LeaveBalanceEntrySerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember, LeaveReadPermission]
    pagination_class = LeavePagination
    filter_backends = [filters.OrderingFilter]
    ordering_fields = ["effective_date", "created_at", "amount", "entry_type"]
    ordering = ["-effective_date", "-created_at"]

    def get_queryset(self):
        queryset = LeaveBalanceEntry.objects.filter(
            organization_id=self.request.organization.pk,
            employee__in=employee_scope(self.request),
        ).select_related("employee", "leave_type", "actor")
        employee_id = self.request.query_params.get("employee")
        leave_type_id = self.request.query_params.get("leave_type")
        for value, name, field in (
            (employee_id, "employee", "employee_id"),
            (leave_type_id, "leave_type", "leave_type_id"),
        ):
            if value:
                try:
                    UUID(value)
                except ValueError as exc:
                    raise ValidationError({name: "Provide a valid UUID."}) from exc
                queryset = queryset.filter(**{field: value})
        return queryset


class LeaveBalanceAdjustmentView(APIView):
    permission_classes = [IsAuthenticated, IsOrganizationMember]

    @transaction.atomic
    def post(self, request):
        require_permission(request, "leave.balance.adjust")
        serializer = LeaveAdjustmentSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        employee = Employee.objects.select_for_update().get(
            pk=values["employee"].pk,
            organization_id=request.organization.pk,
        )
        policy = get_leave_policy(request.organization)
        year_start = leave_year_start(values["effective_date"], policy)
        entry = LeaveBalanceEntry.objects.create(
            organization=request.organization,
            employee=employee,
            leave_type=values["leave_type"],
            leave_year_start=year_start,
            effective_date=values["effective_date"],
            entry_type=LeaveBalanceEntry.EntryType.ADJUSTMENT,
            amount=values["amount"],
            source_key=f"adjustment:{uuid4()}",
            reason=values["reason"],
            actor=request.user,
        )
        record_audit_event(
            request=request,
            action="leave.balance_adjusted",
            entity_type="leave_balance_entry",
            object_id=entry.pk,
            metadata={
                "employee_id": str(employee.pk),
                "leave_type_id": str(values["leave_type"].pk),
                "amount": str(values["amount"]),
                "effective_date": values["effective_date"].isoformat(),
            },
        )
        return Response(LeaveBalanceEntrySerializer(entry).data, status=status.HTTP_201_CREATED)


class LeaveCalendarView(APIView):
    permission_classes = [IsAuthenticated, IsOrganizationMember, LeaveReadPermission]
    pagination_class = LeavePagination

    def get(self, request):
        serializer = LeaveCalendarQuerySerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        start = serializer.validated_data["start"]
        end = serializer.validated_data["end"]
        rows = LeaveRequest.objects.filter(
            organization_id=request.organization.pk,
            employee__in=employee_scope(request),
            status=LeaveRequest.Status.APPROVED,
            start_date__lte=end,
            end_date__gte=start,
        )
        for parameter, field in (
            ("department", "employee__department_id"),
            ("branch", "employee__branch_id"),
        ):
            value = request.query_params.get(parameter)
            if value:
                try:
                    UUID(value)
                except ValueError as exc:
                    raise ValidationError({parameter: "Provide a valid UUID."}) from exc
                rows = rows.filter(**{field: value})
        rows = rows.select_related(
            "employee", "employee__department", "employee__branch", "leave_type"
        ).order_by("start_date", "employee__last_name")
        policy = get_leave_policy(request.organization)
        result = []
        for item in rows:
            if not any(start.isoformat() <= day <= end.isoformat() for day in item.leave_dates):
                continue
            show_type = (
                item.employee.user_id == request.user.pk
                or bool(policy and policy.calendar_show_leave_type)
                or has_organization_permission(request.membership, "leave.read.all")
            )
            result.append(
                {
                    "id": str(item.pk),
                    "employee_id": str(item.employee_id),
                    "employee_name": f"{item.employee.first_name} {item.employee.last_name}".strip(),
                    "department": item.employee.department.name if item.employee.department_id else None,
                    "branch": item.employee.branch.name if item.employee.branch_id else None,
                    "leave_type": item.leave_type.name if show_type else None,
                    "start_date": item.start_date.isoformat(),
                    "end_date": item.end_date.isoformat(),
                    "leave_dates": [day for day in item.leave_dates if start.isoformat() <= day <= end.isoformat()],
                    "total_days": str(item.total_days),
                    "half_day": item.half_day,
                }
            )
        paginator = LeavePagination()
        page = paginator.paginate_queryset(result, request, view=self)
        return paginator.get_paginated_response(page)


class LeaveDashboardView(APIView):
    permission_classes = [IsAuthenticated, IsOrganizationMember]

    def get(self, request):
        require_permission(request, "leave.dashboard.view")
        today = organization_today(request.organization)
        policy = get_leave_policy(request.organization)
        year_start = leave_year_start(today, policy)
        requests = LeaveRequest.objects.filter(
            organization_id=request.organization.pk,
            employee__in=employee_scope(request),
        )
        current_leave = requests.filter(
            status=LeaveRequest.Status.APPROVED,
            start_date__lte=today,
            end_date__gte=today,
        )
        current_ids = [
            item.pk for item in current_leave.only("id", "leave_dates")
            if today.isoformat() in item.leave_dates
        ]
        year_requests = requests.filter(
            start_date__gte=year_start,
            start_date__lte=leave_year_end(year_start, policy),
        )
        pending_count = requests.filter(
            status__in=[LeaveRequest.Status.PENDING, LeaveRequest.Status.CLARIFICATION]
        ).count()
        approved_count = year_requests.filter(status=LeaveRequest.Status.APPROVED).count()
        rejected_count = year_requests.filter(status=LeaveRequest.Status.REJECTED).count()
        upcoming = requests.filter(
            status=LeaveRequest.Status.APPROVED,
            start_date__gt=today,
            start_date__lte=today + timedelta(days=30),
        ).select_related("employee", "leave_type").order_by("start_date")[:10]
        used = LeaveBalanceEntry.objects.filter(
            organization_id=request.organization.pk,
            employee__in=employee_scope(request),
            leave_year_start=year_start,
            entry_type=LeaveBalanceEntry.EntryType.USAGE,
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0")
        allocation = LeaveBalanceEntry.objects.filter(
            organization_id=request.organization.pk,
            employee__in=employee_scope(request),
            leave_year_start=year_start,
            entry_type__in=[
                LeaveBalanceEntry.EntryType.ALLOCATION,
                LeaveBalanceEntry.EntryType.ACCRUAL,
                LeaveBalanceEntry.EntryType.CARRY_FORWARD,
            ],
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0")
        department_rows = []
        for row in (
            current_leave.filter(pk__in=current_ids)
            .values("employee__department_id", "employee__department__name")
            .annotate(employee_count=Count("employee_id", distinct=True), leave_days=Sum("total_days"))
            .order_by("employee__department__name")
        ):
            department_rows.append(
                {
                    "department_id": str(row["employee__department_id"]) if row["employee__department_id"] else None,
                    "department": row["employee__department__name"] or "Unassigned",
                    "employees_on_leave": row["employee_count"],
                    "leave_days": str(row["leave_days"] or 0),
                }
            )
        return Response(
            {
                "as_of": timezone.now(),
                "metrics": {
                    "employees_currently_on_leave": len(set(
                        current_leave.filter(pk__in=current_ids).values_list("employee_id", flat=True)
                    )),
                    "pending_applications": pending_count,
                    "approved_applications": approved_count,
                    "rejected_applications": rejected_count,
                    "leave_utilization_percentage": (
                        round(float(-used * Decimal("100") / allocation), 1) if allocation > 0 else 0
                    ),
                    "leave_year_start": year_start.isoformat(),
                },
                "department_distribution": department_rows,
                "upcoming_leave": [
                    {
                        "id": str(item.pk),
                        "employee_id": str(item.employee_id),
                        "employee_name": f"{item.employee.first_name} {item.employee.last_name}".strip(),
                        "leave_type": item.leave_type.name,
                        "start_date": item.start_date.isoformat(),
                        "end_date": item.end_date.isoformat(),
                        "total_days": str(item.total_days),
                    }
                    for item in upcoming
                ],
            }
        )


class LeaveNotificationViewSet(ReadOnlyModelViewSet):
    serializer_class = LeaveNotificationSerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember, LeaveReadPermission]
    pagination_class = LeavePagination
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        queryset = LeaveNotification.objects.filter(
            organization_id=self.request.organization.pk,
            recipient_id=self.request.user.pk,
        )
        unread = self.request.query_params.get("unread")
        if unread == "true":
            queryset = queryset.filter(read_at__isnull=True)
        return queryset

    @action(detail=True, methods=["post"], url_path="read")
    def mark_read(self, request, pk=None):
        notification = self.get_object()
        if notification.read_at is None:
            notification.read_at = timezone.now()
            notification.save(update_fields=["read_at", "updated_at"])
        return Response(LeaveNotificationSerializer(notification).data)
