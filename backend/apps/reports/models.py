from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from apps.organizations.models import TenantBoundModel


class SavedReport(TenantBoundModel):
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="saved_hr_reports")
    name = models.CharField(max_length=140)
    category = models.CharField(max_length=24)
    configuration = models.JSONField(default=dict)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["organization", "created_by", "name"], name="reports_saved_name_unique")]
        indexes = [models.Index(fields=["organization", "created_by", "category"], name="reports_saved_owner_idx")]


class ReportSchedule(TenantBoundModel):
    class Frequency(models.TextChoices):
        DAILY = "daily", "Daily"
        WEEKLY = "weekly", "Weekly"
        MONTHLY = "monthly", "Monthly"
        QUARTERLY = "quarterly", "Quarterly"

    class Format(models.TextChoices):
        CSV = "csv", "CSV"
        XLSX = "xlsx", "Excel workbook"

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_hr_report_schedules")
    recipients = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="hr_report_subscriptions")
    name = models.CharField(max_length=140)
    category = models.CharField(max_length=24)
    filters = models.JSONField(default=dict, blank=True)
    frequency = models.CharField(max_length=12, choices=Frequency.choices)
    output_format = models.CharField(max_length=8, choices=Format.choices, default=Format.CSV)
    run_at = models.TimeField()
    next_run_at = models.DateTimeField(db_index=True)
    last_run_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["next_run_at", "name"]
        indexes = [models.Index(fields=["organization", "is_active", "next_run_at"], name="reports_schedule_due_idx")]

    def clean(self):
        super().clean()
        from apps.reports.services import REPORT_CATEGORIES
        if self.category not in REPORT_CATEGORIES:
            raise ValidationError({"category": "Choose a supported report category."})


class ReportScheduleRun(TenantBoundModel):
    schedule = models.ForeignKey(ReportSchedule, on_delete=models.CASCADE, related_name="runs")
    scheduled_for = models.DateTimeField()
    generated_at = models.DateTimeField(auto_now_add=True)
    row_count = models.PositiveIntegerField(default=0)
    result_data = models.JSONField(default=dict)

    class Meta:
        ordering = ["-scheduled_for"]
        constraints = [models.UniqueConstraint(fields=["organization", "schedule", "scheduled_for"], name="reports_schedule_run_once_unique")]
        indexes = [models.Index(fields=["organization", "schedule", "scheduled_for"], name="reports_schedule_history_idx")]
