from io import BytesIO
from datetime import date, timedelta
from pathlib import PurePath
from uuid import UUID

from django.db import transaction
from django.core.files.base import ContentFile
from django.db.models import Q
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from PIL import Image, ImageOps
from rest_framework import filters, serializers, status
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.pagination import PageNumberPagination
from rest_framework.viewsets import ModelViewSet, ReadOnlyModelViewSet

from apps.audit.services import record_audit_event
from apps.core.permissions import IsOrganizationMember, has_organization_permission
from apps.core.uploads import validate_private_upload as _validated_upload
from apps.employees.models import (
    ContractExpiryNotification,
    Employee,
    EmployeeDocument,
    EmployeeHistory,
    EmploymentContract,
)
from apps.employees.permissions import EmployeeAccessPermission
from apps.employees.serializers import (
    ContractExpiryNotificationSerializer,
    EmployeeDetailSerializer,
    EmployeeDocumentSerializer,
    EmployeeHistorySerializer,
    EmployeeListSerializer,
    EmployeeWriteSerializer,
    EmploymentContractSerializer,
)


IMAGE_MIME_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}


class EmployeePagination(PageNumberPagination):
    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100


def _sanitize_profile_image(upload):
    extension = PurePath(upload.name.replace("\\", "/")).suffix.lower()
    upload.seek(0)
    with Image.open(upload) as source:
        image = ImageOps.exif_transpose(source)
        if extension in {".jpg", ".jpeg"} and image.mode not in {"RGB", "L"}:
            image = image.convert("RGB")
        output = BytesIO()
        image.save(output, format={"jpg": "JPEG", "jpeg": "JPEG", "png": "PNG", "webp": "WEBP"}[extension[1:]])
    return ContentFile(output.getvalue(), name=f"profile{extension}")


def _employee_changes(before, after):
    changes = {}
    for field in (
        "department_id",
        "position_id",
        "manager_id",
        "branch_id",
        "work_location_record_id",
        "employment_type",
        "work_location",
        "salary",
        "salary_currency",
    ):
        previous = before[field]
        current = getattr(after, field)
        if previous != current:
            changes[field.removesuffix("_id")] = {"from": str(previous) if previous is not None else None,
                                                  "to": str(current) if current is not None else None}
    return changes


def _contract_queryset_for_employee(employee):
    return EmploymentContract.objects.filter(
        organization_id=employee.organization_id,
        employee_id=employee.pk,
    ).select_related("employee")


class EmployeeViewSet(ModelViewSet):
    http_method_names = ["get", "post", "put", "patch", "delete", "head", "options"]
    permission_classes = [IsAuthenticated, IsOrganizationMember, EmployeeAccessPermission]
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    pagination_class = EmployeePagination
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = [
        "employee_number",
        "first_name",
        "middle_name",
        "last_name",
        "preferred_name",
        "department__name",
        "position__title",
    ]
    ordering_fields = ["first_name", "last_name", "hire_date", "created_at", "employee_number", "status"]
    ordering = ["last_name", "first_name"]

    def get_serializer_class(self):
        if self.action in {"create", "update", "partial_update"}:
            return EmployeeWriteSerializer
        if self.action == "retrieve" and has_organization_permission(
            self.request.membership,
            "employee.read.sensitive",
        ):
            return EmployeeDetailSerializer
        return EmployeeListSerializer

    def get_search_fields(self, request):
        fields = list(self.search_fields)
        if has_organization_permission(request.membership, "employee.read.contact"):
            fields.append("contacts__value")
        return fields

    def get_queryset(self):
        queryset = self._get_scoped_queryset()
        department_id = self.request.query_params.get("department")
        if department_id:
            try:
                UUID(department_id)
            except ValueError as exc:
                raise ValidationError({"department": "Provide a valid department UUID."}) from exc
            queryset = queryset.filter(department_id=department_id)

        status_value = self.request.query_params.get("employment_status")
        short_status = self.request.query_params.get("status")
        if status_value and short_status and status_value != short_status:
            raise ValidationError({"status": "Conflicting status filters were provided."})
        employee_status = status_value or short_status
        if employee_status:
            valid_statuses = {choice for choice, _label in Employee.Status.choices}
            if employee_status not in valid_statuses:
                raise ValidationError({"status": "Choose a valid employment status."})
            queryset = queryset.filter(status=employee_status)

        employment_type = self.request.query_params.get("employment_type")
        if employment_type:
            valid_types = {choice for choice, _label in Employee.EmploymentType.choices}
            if employment_type not in valid_types:
                raise ValidationError({"employment_type": "Choose a valid employment type."})
            queryset = queryset.filter(employment_type=employment_type)

        date_filters = {}
        for parameter, lookup in (("hire_date_from", "hire_date__gte"), ("hire_date_to", "hire_date__lte")):
            raw_value = self.request.query_params.get(parameter)
            if raw_value:
                try:
                    filter_date = date.fromisoformat(raw_value)
                except ValueError as exc:
                    raise ValidationError({parameter: "Use a valid YYYY-MM-DD date."}) from exc
                date_filters[parameter] = filter_date
                queryset = queryset.filter(**{lookup: filter_date})
        if (
            "hire_date_from" in date_filters
            and "hire_date_to" in date_filters
            and date_filters["hire_date_from"] > date_filters["hire_date_to"]
        ):
            raise ValidationError({"hire_date_to": "The end date must be on or after the start date."})
        return queryset.distinct()

    def _get_scoped_queryset(self):
        queryset = Employee.objects.filter(organization_id=self.request.organization.pk).select_related(
            "department",
            "position",
            "manager",
            "branch",
            "work_location_record",
        ).prefetch_related("contacts")
        if has_organization_permission(self.request.membership, "employee.read.all") or has_organization_permission(
            self.request.membership, "employee.read.basic"
        ):
            return queryset
        if has_organization_permission(self.request.membership, "employee.read.team"):
            return queryset.filter(manager__user_id=self.request.user.pk)
        if has_organization_permission(self.request.membership, "employee.read.self"):
            return queryset.filter(user_id=self.request.user.pk)
        return queryset.none()

    def get_object(self):
        queryset = self.filter_queryset(self.get_queryset())
        lookup_url_kwarg = self.lookup_url_kwarg or self.lookup_field
        obj = get_object_or_404(queryset, **{self.lookup_field: self.kwargs[lookup_url_kwarg]})
        self.check_object_permissions(self.request, obj)
        return obj

    @transaction.atomic
    def perform_create(self, serializer):
        employee = serializer.save(organization=self.request.organization)
        EmployeeHistory.objects.create(
            organization=employee.organization,
            employee=employee,
            event_type=EmployeeHistory.EventType.STATUS_CHANGE,
            effective_date=employee.hire_date,
            reason="Initial employment registration",
            changes={"from": None, "to": employee.status},
            actor=self.request.user,
        )
        initial_assignments = {
            field: {"from": None, "to": str(value)}
            for field, value in {
                "department": employee.department_id,
                "position": employee.position_id,
                "manager": employee.manager_id,
                "branch": employee.branch_id,
                "work_location_record": employee.work_location_record_id,
            }.items()
            if value is not None
        }
        if initial_assignments:
            EmployeeHistory.objects.create(
                organization=employee.organization,
                employee=employee,
                event_type=EmployeeHistory.EventType.EMPLOYMENT_CHANGE,
                effective_date=employee.hire_date,
                reason="Initial organizational assignment",
                changes=initial_assignments,
                actor=self.request.user,
            )
        record_audit_event(
            request=self.request,
            action="employee.created",
            entity_type="employee",
            object_id=employee.pk,
            metadata={"fields": sorted(serializer.validated_data.keys())},
        )

    @transaction.atomic
    def perform_update(self, serializer):
        employee = serializer.instance
        before = {
            "department_id": employee.department_id,
            "position_id": employee.position_id,
            "manager_id": employee.manager_id,
            "branch_id": employee.branch_id,
            "work_location_record_id": employee.work_location_record_id,
            "employment_type": employee.employment_type,
            "work_location": employee.work_location,
            "salary": employee.salary,
            "salary_currency": employee.salary_currency,
        }
        reason = serializer.validated_data.get("change_reason", "Employee record updated")
        changed_fields = sorted(serializer.validated_data.keys())
        updated = serializer.save()
        changes = _employee_changes(before, updated)
        if changes:
            event_fields = {
                key: value
                for key, value in changes.items()
                if key in {"department", "position"}
            }
            if event_fields:
                event_type = (
                    EmployeeHistory.EventType.DEPARTMENT_CHANGE
                    if "department" in event_fields
                    else EmployeeHistory.EventType.POSITION_CHANGE
                )
                EmployeeHistory.objects.create(
                    organization=updated.organization,
                    employee=updated,
                    event_type=event_type,
                    effective_date=date.today(),
                    reason=reason,
                    changes=event_fields,
                    actor=self.request.user,
                )
            compensation = {key: value for key, value in changes.items() if key in {"salary", "salary_currency"}}
            if compensation:
                EmployeeHistory.objects.create(
                    organization=updated.organization,
                    employee=updated,
                    event_type=EmployeeHistory.EventType.COMPENSATION_CHANGE,
                    effective_date=date.today(),
                    reason=reason,
                    changes=compensation,
                    actor=self.request.user,
                )
            other_changes = {
                key: value
                for key, value in changes.items()
                if key not in {"department", "position", "salary", "salary_currency"}
            }
            if other_changes:
                EmployeeHistory.objects.create(
                    organization=updated.organization,
                    employee=updated,
                    event_type=EmployeeHistory.EventType.EMPLOYMENT_CHANGE,
                    effective_date=date.today(),
                    reason=reason,
                    changes=other_changes,
                    actor=self.request.user,
                )
        record_audit_event(
            request=self.request,
            action="employee.updated",
            entity_type="employee",
            object_id=updated.pk,
            metadata={"fields": changed_fields},
        )

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def deactivate(self, request, pk=None):
        employee = self.get_object()
        if employee.status in {
            Employee.Status.TERMINATED,
            Employee.Status.RESIGNED,
            Employee.Status.RETIRED,
        }:
            raise ValidationError({"status": "Employees with a completed employment relationship cannot be deactivated."})
        old_status = employee.status
        employee.status = Employee.Status.INACTIVE
        employee.save(update_fields=["status", "updated_at"])
        EmployeeHistory.objects.create(
            organization=employee.organization,
            employee=employee,
            event_type=EmployeeHistory.EventType.STATUS_CHANGE,
            effective_date=date.today(),
            reason="Deactivated by an authorized administrator",
            changes={"from": old_status, "to": employee.status},
            actor=request.user,
        )
        record_audit_event(
            request=request,
            action="employee.deactivated",
            entity_type="employee",
            object_id=employee.pk,
            metadata={"status": employee.status},
        )
        return Response(EmployeeListSerializer(employee, context=self.get_serializer_context()).data)

    @action(detail=True, methods=["post"], url_path="status")
    @transaction.atomic
    def status(self, request, pk=None):
        employee = self.get_object()

        class StatusChangeSerializer(serializers.Serializer):
            status = serializers.ChoiceField(choices=Employee.Status.choices)
            effective_date = serializers.DateField()
            reason = serializers.CharField(max_length=500, allow_blank=False)

        change = StatusChangeSerializer(data=request.data)
        change.is_valid(raise_exception=True)
        values = change.validated_data
        if values["effective_date"] > date.today():
            raise ValidationError({"effective_date": "A current status change cannot be future dated."})
        previous_status = employee.status
        employee.status = values["status"]
        if employee.status in {Employee.Status.TERMINATED, Employee.Status.RESIGNED, Employee.Status.RETIRED}:
            employee.terminated_at = values["effective_date"]
        else:
            employee.terminated_at = None
        employee.save(update_fields=["status", "terminated_at", "updated_at"])
        EmployeeHistory.objects.create(
            organization=employee.organization,
            employee=employee,
            event_type=EmployeeHistory.EventType.STATUS_CHANGE,
            effective_date=values["effective_date"],
            reason=values["reason"],
            changes={"from": previous_status, "to": employee.status},
            actor=request.user,
        )
        record_audit_event(
            request=request,
            action="employee.status_changed",
            entity_type="employee",
            object_id=employee.pk,
            metadata={"from": previous_status, "to": employee.status},
        )
        return Response(EmployeeDetailSerializer(employee, context=self.get_serializer_context()).data)

    @action(
        detail=True,
        methods=["get", "post"],
        url_path="documents",
        parser_classes=[MultiPartParser, FormParser],
    )
    @transaction.atomic
    def documents(self, request, pk=None):
        employee = self.get_object()
        if request.method == "GET":
            documents = EmployeeDocument.objects.filter(
                organization_id=request.organization.pk,
                employee_id=employee.pk,
            )
            return Response(EmployeeDocumentSerializer(documents, many=True, context=self.get_serializer_context()).data)

        upload = request.FILES.get("file")
        mime_type = _validated_upload(upload)
        document_type = request.data.get("document_type")
        valid_types = {choice for choice, _label in EmployeeDocument.DocumentType.choices}
        if document_type not in valid_types:
            raise ValidationError({"document_type": "Choose a supported employee document type."})
        original_name = upload.name.replace("\\", "/").rsplit("/", 1)[-1].strip()
        name = str(request.data.get("name") or original_name)
        if not name or len(name) > 180:
            raise ValidationError({"name": "Document name must be between 1 and 180 characters."})

        contract = None
        contract_id = request.data.get("contract")
        if contract_id:
            contract = get_object_or_404(
                EmploymentContract,
                pk=contract_id,
                organization_id=request.organization.pk,
                employee_id=employee.pk,
            )
        document = EmployeeDocument.objects.create(
            organization=request.organization,
            employee=employee,
            document_type=document_type,
            name=name,
            file=upload,
            mime_type=mime_type,
            contract=contract,
            uploaded_by=request.user,
        )
        record_audit_event(
            request=request,
            action="employee.document_uploaded",
            entity_type="employee_document",
            object_id=document.pk,
            metadata={"employee_id": str(employee.pk), "document_type": document_type},
        )
        return Response(
            EmployeeDocumentSerializer(document, context=self.get_serializer_context()).data,
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["get"], url_path=r"documents/(?P<document_id>[^/.]+)/download")
    def document_download(self, request, pk=None, document_id=None):
        employee = self.get_object()
        document = get_object_or_404(
            EmployeeDocument.objects.filter(
                organization_id=request.organization.pk,
                employee_id=employee.pk,
            ),
            pk=document_id,
        )
        if not document.file:
            from rest_framework.exceptions import NotFound

            raise NotFound("This legacy document record has no stored file.")
        response = FileResponse(
            document.file.open("rb"),
            as_attachment=True,
            filename=PurePath(document.name.replace("\\", "/")).name,
            content_type=document.mime_type,
        )
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response

    @action(detail=True, methods=["delete"], url_path=r"documents/(?P<document_id>[^/.]+)")
    @transaction.atomic
    def document_delete(self, request, pk=None, document_id=None):
        employee = self.get_object()
        document = get_object_or_404(
            EmployeeDocument.objects.filter(
                organization_id=request.organization.pk,
                employee_id=employee.pk,
            ),
            pk=document_id,
        )
        stored_file = document.file
        record_audit_event(
            request=request,
            action="employee.document_deleted",
            entity_type="employee_document",
            object_id=document.pk,
            metadata={"employee_id": str(employee.pk), "document_type": document.document_type},
        )
        document.delete()
        if stored_file:
            transaction.on_commit(stored_file.delete)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(
        detail=True,
        methods=["get", "post"],
        url_path="contracts",
        parser_classes=[JSONParser],
    )
    @transaction.atomic
    def contracts(self, request, pk=None):
        employee = self.get_object()
        if request.method == "GET":
            if not has_organization_permission(request.membership, "employee.contracts.read") and not has_organization_permission(
                request.membership,
                "employee.contracts.manage",
            ):
                raise PermissionDenied("You do not have permission to view employment contracts.")
            contracts = _contract_queryset_for_employee(employee)
            return Response(
                EmploymentContractSerializer(contracts, many=True, context=self.get_serializer_context()).data
            )

        self._require_permission(request, "employee.contracts.manage")
        serializer = EmploymentContractSerializer(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        if serializer.validated_data.get("status", EmploymentContract.Status.DRAFT) == EmploymentContract.Status.ACTIVE:
            self._ensure_no_active_contract_overlap(
                employee,
                serializer.validated_data["start_date"],
                serializer.validated_data.get("end_date"),
            )
        contract = serializer.save(
            organization=request.organization,
            employee=employee,
        )
        record_audit_event(
            request=request,
            action="employee.contract_created",
            entity_type="employment_contract",
            object_id=contract.pk,
            metadata={"employee_id": str(employee.pk), "contract_type": contract.contract_type},
        )
        return Response(
            EmploymentContractSerializer(contract, context=self.get_serializer_context()).data,
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["post"], url_path=r"contracts/(?P<contract_id>[^/.]+)/renew")
    @transaction.atomic
    def renew_contract(self, request, pk=None, contract_id=None):
        employee = self.get_object()
        self._require_permission(request, "employee.contracts.manage")
        previous = get_object_or_404(_contract_queryset_for_employee(employee), pk=contract_id)
        if previous.status not in {EmploymentContract.Status.ACTIVE, EmploymentContract.Status.COMPLETED}:
            raise ValidationError({"contract": "Only active or completed contracts can be renewed."})
        serializer = EmploymentContractSerializer(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        start_date = serializer.validated_data["start_date"]
        if start_date <= previous.start_date:
            raise ValidationError({"start_date": "A renewal must start after the previous contract."})
        self._ensure_no_active_contract_overlap(employee, start_date, serializer.validated_data.get("end_date"), exclude=previous)
        if previous.status == EmploymentContract.Status.ACTIVE:
            previous.status = EmploymentContract.Status.COMPLETED
            previous.save(update_fields=["status", "updated_at"])
        renewed = serializer.save(
            organization=request.organization,
            employee=employee,
            status=EmploymentContract.Status.ACTIVE,
            renewed_from=previous,
        )
        EmployeeHistory.objects.create(
            organization=employee.organization,
            employee=employee,
            event_type=EmployeeHistory.EventType.CONTRACT_RENEWAL,
            effective_date=renewed.start_date,
            reason=str(request.data.get("reason", "Contract renewal"))[:500],
            changes={"previous_contract": str(previous.pk), "renewed_contract": str(renewed.pk)},
            actor=request.user,
        )
        record_audit_event(
            request=request,
            action="employee.contract_renewed",
            entity_type="employment_contract",
            object_id=renewed.pk,
            metadata={"employee_id": str(employee.pk), "previous_contract_id": str(previous.pk)},
        )
        return Response(EmploymentContractSerializer(renewed, context=self.get_serializer_context()).data, status=201)

    @action(detail=True, methods=["get"], url_path="history")
    def history(self, request, pk=None):
        employee = self.get_object()
        records = EmployeeHistory.objects.filter(
            organization_id=request.organization.pk,
            employee_id=employee.pk,
        ).select_related("actor")
        return Response(
            EmployeeHistorySerializer(records, many=True, context=self.get_serializer_context()).data
        )

    @action(
        detail=True,
        methods=["get", "post"],
        url_path="photo",
        parser_classes=[MultiPartParser, FormParser],
    )
    @transaction.atomic
    def photo(self, request, pk=None):
        employee = self.get_object()
        if request.method == "GET":
            if not employee.profile_photo:
                from rest_framework.exceptions import NotFound

                raise NotFound("This employee does not have a profile photo.")
            response = FileResponse(
                employee.profile_photo.open("rb"),
                content_type=IMAGE_MIME_TYPES[PurePath(employee.profile_photo.name).suffix.lower()],
            )
            response["Cache-Control"] = "private, no-store"
            response["X-Content-Type-Options"] = "nosniff"
            return response

        upload = request.FILES.get("file")
        _validated_upload(upload, image_only=True)
        old_photo = employee.profile_photo
        cleaned_photo = _sanitize_profile_image(upload)
        employee.profile_photo.save(cleaned_photo.name, cleaned_photo, save=True)
        if old_photo:
            transaction.on_commit(old_photo.delete)
        record_audit_event(
            request=request,
            action="employee.photo_uploaded",
            entity_type="employee",
            object_id=employee.pk,
        )
        return Response(EmployeeListSerializer(employee, context=self.get_serializer_context()).data)

    @action(detail=False, methods=["get"], url_path="contract-expirations")
    def contract_expirations(self, request):
        if not has_organization_permission(request.membership, "employee.contracts.read") and not has_organization_permission(
            request.membership,
            "employee.contracts.manage",
        ):
            raise PermissionDenied("You do not have permission to view contract expirations.")
        raw_days = request.query_params.get("days", "30")
        try:
            days = int(raw_days)
        except ValueError as exc:
            raise ValidationError({"days": "Provide a positive number of days."}) from exc
        if days < 1 or days > 365:
            raise ValidationError({"days": "Choose a value between 1 and 365."})
        contracts = EmploymentContract.objects.filter(
            organization_id=request.organization.pk,
            status=EmploymentContract.Status.ACTIVE,
            end_date__gte=date.today(),
            end_date__lte=date.today() + timedelta(days=days),
        ).select_related("employee").order_by("end_date")
        if has_organization_permission(request.membership, "employee.read.team"):
            contracts = contracts.filter(employee__manager__user_id=request.user.pk)
        elif has_organization_permission(request.membership, "employee.read.self"):
            contracts = contracts.filter(employee__user_id=request.user.pk)
        return Response(
            EmploymentContractSerializer(contracts, many=True, context=self.get_serializer_context()).data
        )

    @staticmethod
    def _require_permission(request, code):
        if not has_organization_permission(request.membership, code):
            raise PermissionDenied("You do not have permission to perform this operation.")

    @staticmethod
    def _ensure_no_active_contract_overlap(employee, start_date, end_date, exclude=None):
        upper_bound = end_date or date.max
        overlapping = EmploymentContract.objects.filter(
            organization_id=employee.organization_id,
            employee_id=employee.pk,
            status=EmploymentContract.Status.ACTIVE,
            start_date__lte=upper_bound,
        ).filter(Q(end_date__isnull=True) | Q(end_date__gte=start_date))
        if exclude:
            overlapping = overlapping.exclude(pk=exclude.pk)
        if overlapping.exists():
            raise ValidationError({"start_date": "This employee already has an active contract for that period."})


class ContractNotificationPermission(EmployeeAccessPermission):
    pass


class EmployeeNotificationViewSet(ReadOnlyModelViewSet):
    permission_classes = [IsAuthenticated, IsOrganizationMember, ContractNotificationPermission]
    serializer_class = ContractExpiryNotificationSerializer
    http_method_names = ["get", "post", "head", "options"]
    pagination_class = EmployeePagination

    def get_queryset(self):
        queryset = ContractExpiryNotification.objects.filter(
            organization_id=self.request.organization.pk,
        ).select_related("contract__employee")
        if has_organization_permission(self.request.membership, "employee.contracts.manage") or has_organization_permission(
            self.request.membership,
            "employee.read.all",
        ):
            return queryset
        if has_organization_permission(self.request.membership, "employee.read.team"):
            return queryset.filter(contract__employee__manager__user_id=self.request.user.pk)
        if has_organization_permission(self.request.membership, "employee.read.self"):
            return queryset.filter(contract__employee__user_id=self.request.user.pk)
        return queryset.none()

    def get_permissions(self):
        if getattr(self, "action", None) == "mark_read":
            return [IsAuthenticated(), IsOrganizationMember(), ContractNotificationPermission()]
        return super().get_permissions()

    @action(detail=True, methods=["post"], url_path="read")
    @transaction.atomic
    def mark_read(self, request, pk=None):
        notification = get_object_or_404(self.get_queryset(), pk=pk)
        notification.read_at = timezone.now()
        notification.save(update_fields=["read_at", "updated_at"])
        record_audit_event(
            request=request,
            action="employee.contract_notification_read",
            entity_type="contract_expiry_notification",
            object_id=notification.pk,
        )
        return Response(self.get_serializer(notification).data)
