from datetime import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.http import HttpResponse
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit.services import record_audit_event
from apps.accounts.models import Membership
from apps.core.permissions import IsOrganizationMember, has_organization_permission
from apps.organizations.models import OrganizationSettings
from apps.reports.models import ReportSchedule, ReportScheduleRun, SavedReport
from apps.reports.scheduler import next_occurrence
from apps.reports.services import (REPORT_CATEGORIES, build_export_report, build_report, dashboard_report, export_csv, export_xlsx,
    has_report_permission, parse_filters, require_category, run_custom_report, validate_custom_configuration)


def _filters(request):
    return parse_filters(request)


class ReportBase(APIView):
    permission_classes = [IsAuthenticated, IsOrganizationMember]


class ReportCategoriesView(ReportBase):
    def get(self, request):
        return Response([{"key": key, "label": label} for key, label in REPORT_CATEGORIES.items() if has_report_permission(request.membership, key)])


class ReportDashboardView(ReportBase):
    def get(self, request):
        if not has_organization_permission(request.membership, "reports.view_dashboard"):
            raise PermissionDenied("You do not have permission to view analytics.")
        return Response(dashboard_report(request, _filters(request)))


class ReportCategoryView(ReportBase):
    def get(self, request, category):
        return Response(build_report(request, category, _filters(request)))


class ReportExportView(ReportBase):
    def get(self, request, category):
        print("report-export-start", category, request.membership.pk)
        require_category(request, category)
        print("report-export-category-ok")
        if not has_organization_permission(request.membership, "reports.export"):
            raise PermissionDenied("You do not have permission to export reports.")
        report = build_export_report(request, category, _filters(request))
        print("report-export-built", len(report.get("results", [])))
        rows = report.get("results", [])
        fmt = request.query_params.get("format", "csv").lower()
        if fmt not in {"csv", "xlsx"}:
            raise ValidationError({"format": "Choose csv or xlsx."})
        record_audit_event(request=request, action="reports.export", entity_type="report", metadata={"category": category, "format": fmt, "row_count": len(rows), "filters": list(report["meta"].get("filters", {}))})
        if fmt == "xlsx":
            content = export_xlsx(rows, title=report["meta"]["title"], metadata=report["meta"])
            response = HttpResponse(content, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            extension = "xlsx"
        else:
            content = export_csv(rows, metadata=report["meta"])
            response = HttpResponse(content, content_type="text/csv; charset=utf-8")
            extension = "csv"
        response["Content-Disposition"] = f'attachment; filename="smarthr-{category}.{extension}"'
        return response


class CustomReportView(ReportBase):
    def post(self, request):
        return Response(run_custom_report(request, request.data), status=status.HTTP_200_OK)


class SavedReportView(ReportBase):
    def get(self, request):
        if not has_organization_permission(request.membership, "reports.create_custom"):
            raise PermissionDenied()
        items = SavedReport.objects.filter(organization=request.organization, created_by=request.user)
        return Response([{"id": str(item.pk), "name": item.name, "category": item.category, "configuration": item.configuration} for item in items])

    def post(self, request):
        config = validate_custom_configuration(request, request.data.get("configuration"))
        name = str(request.data.get("name", "")).strip()
        if not name or len(name) > 140:
            raise ValidationError({"name": "Enter a name up to 140 characters."})
        item, created = SavedReport.objects.get_or_create(organization=request.organization, created_by=request.user, name=name, defaults={"category": config["category"], "configuration": config})
        if not created:
            raise ValidationError({"name": "A saved report with this name already exists."})
        record_audit_event(request=request, action="reports.saved.create", entity_type="saved_report", object_id=item.pk)
        return Response({"id": str(item.pk), "name": item.name, "category": item.category, "configuration": item.configuration}, status=status.HTTP_201_CREATED)

    def delete(self, request):
        identifier = request.query_params.get("id")
        item = SavedReport.objects.filter(organization=request.organization, created_by=request.user, pk=identifier).first()
        if not item:
            raise NotFound()
        item.delete()
        record_audit_event(request=request, action="reports.saved.delete", entity_type="saved_report", object_id=identifier)
        return Response(status=status.HTTP_204_NO_CONTENT)


class SavedReportRunView(ReportBase):
    def post(self, request, report_id):
        item = SavedReport.objects.filter(organization=request.organization, created_by=request.user, pk=report_id).first()
        if not item:
            raise NotFound()
        return Response(run_custom_report(request, item.configuration))


class ReportScheduleView(ReportBase):
    def _allowed(self, request):
        if not has_organization_permission(request.membership, "reports.manage_schedules"):
            raise PermissionDenied("You do not have permission to manage scheduled reports.")

    def get(self, request):
        self._allowed(request)
        if not has_organization_permission(request.membership, "reports.export"):
            raise PermissionDenied("Scheduled reports require report export permission.")
        items = ReportSchedule.objects.filter(organization=request.organization, created_by=request.user).prefetch_related("recipients")
        return Response([{"id": str(item.pk), "name": item.name, "category": item.category, "frequency": item.frequency, "output_format": item.output_format, "next_run_at": item.next_run_at, "is_active": item.is_active, "recipients": list(item.recipients.values_list("id", flat=True))} for item in items])

    def post(self, request):
        self._allowed(request)
        if not has_organization_permission(request.membership, "reports.export"):
            raise PermissionDenied("Scheduled reports require report export permission.")
        category = request.data.get("category")
        require_category(request, category)
        filters = request.data.get("filters", {})
        if not isinstance(filters, dict):
            raise ValidationError({"filters": "Provide an object of supported filters."})
        # Reuse the standard filter parser for validation and tenant-bound IDs.
        from types import SimpleNamespace
        parsed = parse_filters(SimpleNamespace(query_params=filters, organization=request.organization))
        frequency = request.data.get("frequency")
        if frequency not in ReportSchedule.Frequency.values:
            raise ValidationError({"frequency": "Choose daily, weekly, monthly or quarterly."})
        output_format = request.data.get("output_format", "csv")
        if output_format not in ReportSchedule.Format.values:
            raise ValidationError({"output_format": "Choose csv or xlsx."})
        name = str(request.data.get("name", "")).strip()
        if not name or len(name) > 140:
            raise ValidationError({"name": "Enter a name up to 140 characters."})
        recipients = request.data.get("recipients", [])
        if not isinstance(recipients, list) or len(recipients) > 50:
            raise ValidationError({"recipients": "Provide up to 50 same-organization recipient user IDs."})
        memberships = Membership.objects.filter(organization=request.organization, user_id__in=recipients, status=Membership.Status.ACTIVE).select_related("user")
        if memberships.count() != len(set(map(str, recipients))):
            raise ValidationError({"recipients": "Every recipient must be an active member of this organization."})
        # Each recipient must hold the same report permission, preventing schedule-based disclosure.
        if any(not has_report_permission(membership, category) or not has_organization_permission(membership, "reports.export") for membership in memberships):
            raise ValidationError({"recipients": "Every recipient needs permission for the selected report."})
        run_at = request.data.get("run_at", "08:00")
        try:
            parsed_time = time.fromisoformat(run_at)
        except (TypeError, ValueError) as exc:
            raise ValidationError({"run_at": "Use a valid 24-hour time such as 08:00."}) from exc
        settings = OrganizationSettings.objects.filter(organization=request.organization).first()
        try:
            ZoneInfo(settings.timezone if settings else "UTC")
        except ZoneInfoNotFoundError as exc:
            raise ValidationError({"organization_timezone": "The organization's time zone must be corrected before scheduling reports."}) from exc
        now = timezone.now()
        item = ReportSchedule.objects.create(organization=request.organization, created_by=request.user, name=name, category=category, filters={key: value.isoformat() if hasattr(value, "isoformat") else value for key, value in parsed.items()}, frequency=frequency, output_format=output_format, run_at=parsed_time, next_run_at=now)
        item.next_run_at = next_occurrence(item, now)
        item.save(update_fields=["next_run_at", "updated_at"])
        item.recipients.set([membership.user for membership in memberships])
        record_audit_event(request=request, action="reports.schedule.create", entity_type="report_schedule", object_id=item.pk)
        return Response({"id": str(item.pk), "name": item.name, "next_run_at": item.next_run_at}, status=status.HTTP_201_CREATED)

    def delete(self, request):
        self._allowed(request)
        item = ReportSchedule.objects.filter(organization=request.organization, created_by=request.user, pk=request.query_params.get("id")).first()
        if not item: raise NotFound()
        item.delete()
        record_audit_event(request=request, action="reports.schedule.delete", entity_type="report_schedule", object_id=request.query_params.get("id"))
        return Response(status=status.HTTP_204_NO_CONTENT)


class ReportScheduleRunsView(ReportBase):
    def get(self, request, schedule_id):
        item = ReportSchedule.objects.filter(organization=request.organization, pk=schedule_id).first()
        if not item: raise NotFound()
        if request.user != item.created_by and not item.recipients.filter(pk=request.user.pk).exists(): raise NotFound()
        if not has_report_permission(request.membership, item.category): raise PermissionDenied()
        if not has_organization_permission(request.membership, "reports.export"): raise PermissionDenied("Report export permission is required to retrieve scheduled results.")
        return Response(list(item.runs.values("id", "scheduled_for", "generated_at", "row_count", "result_data")[:50]))
