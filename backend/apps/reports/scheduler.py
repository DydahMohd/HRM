import calendar
from datetime import timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Membership
from apps.audit.services import record_audit_event
from apps.organizations.models import OrganizationSettings
from apps.reports.models import ReportSchedule, ReportScheduleRun
from apps.reports.services import build_export_report, export_csv, export_xlsx, has_report_permission


def next_occurrence(schedule, previous):
    settings = OrganizationSettings.objects.filter(organization=schedule.organization).first()
    tz = ZoneInfo(settings.timezone if settings else "UTC")
    local = previous.astimezone(tz)
    if schedule.frequency == ReportSchedule.Frequency.DAILY:
        return (local + timedelta(days=1)).replace(hour=schedule.run_at.hour, minute=schedule.run_at.minute, second=0, microsecond=0).astimezone(ZoneInfo("UTC"))
    if schedule.frequency == ReportSchedule.Frequency.WEEKLY:
        return (local + timedelta(days=7)).replace(hour=schedule.run_at.hour, minute=schedule.run_at.minute, second=0, microsecond=0).astimezone(ZoneInfo("UTC"))
    months = 1 if schedule.frequency == ReportSchedule.Frequency.MONTHLY else 3
    month_index = local.month - 1 + months
    year = local.year + month_index // 12
    month = month_index % 12 + 1
    local = local.replace(year=year, month=month, day=min(local.day, calendar.monthrange(year, month)[1]), hour=schedule.run_at.hour, minute=schedule.run_at.minute, second=0, microsecond=0)
    return local.astimezone(ZoneInfo("UTC"))


def process_due_schedules(now=None):
    now = now or timezone.now()
    processed = 0
    due = ReportSchedule.objects.filter(is_active=True, next_run_at__lte=now).select_related("organization", "created_by").order_by("next_run_at")
    for schedule in due.iterator():
        scheduled_for = schedule.next_run_at
        membership = Membership.objects.filter(organization=schedule.organization, user=schedule.created_by, status=Membership.Status.ACTIVE).first()
        if not membership or not has_report_permission(membership, schedule.category):
            schedule.is_active = False
            schedule.save(update_fields=["is_active", "updated_at"])
            continue
        with transaction.atomic():
            run, created = ReportScheduleRun.objects.get_or_create(
                organization=schedule.organization, schedule=schedule, scheduled_for=scheduled_for,
                defaults={"result_data": {"status": "running"}},
            )
            if not created:
                continue
            request = SimpleNamespace(organization=schedule.organization, membership=membership, user=schedule.created_by, query_params=schedule.filters, META={})
            try:
                report = build_export_report(request, schedule.category)
                rows = report.get("results", [])
                if schedule.output_format == ReportSchedule.Format.XLSX:
                    payload = export_xlsx(rows, title=report["meta"]["title"], metadata=report["meta"]).hex()
                else:
                    payload = export_csv(rows, metadata=report["meta"]).decode("utf-8-sig")
                run.row_count = len(rows)
                run.result_data = {"status": "succeeded", "format": schedule.output_format, "content": payload, "meta": report.get("meta", {})}
            except Exception as exc:
                run.result_data = {"status": "failed", "message": "Report generation failed. Confirm source data and access permissions, then contact an administrator if it persists."}
            run.save(update_fields=["row_count", "result_data"])
            record_audit_event(request=request, action=f"reports.schedule.{run.result_data['status']}", entity_type="report_schedule_run", object_id=run.pk, metadata={"category": schedule.category, "format": schedule.output_format, "row_count": run.row_count})
            schedule.last_run_at = now
            schedule.next_run_at = next_occurrence(schedule, scheduled_for)
            schedule.save(update_fields=["last_run_at", "next_run_at", "updated_at"])
            processed += 1
    return processed
