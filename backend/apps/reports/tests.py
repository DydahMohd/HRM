from datetime import date, timedelta

from django.test import TestCase
from django.utils import timezone

from apps.core.test_utils import authenticated_client, create_member, create_organization
from apps.audit.models import AuditLog
from apps.employees.models import Employee
from apps.reports.services import csv_safe, export_csv, export_xlsx
from apps.reports.models import ReportSchedule, ReportScheduleRun
from apps.reports.scheduler import process_due_schedules


class ReportsApiTests(TestCase):
    def setUp(self):
        self.organization = create_organization("Analytics Org", "analytics-org")
        self.hr_user, self.hr_membership = create_member(self.organization, "analytics-hr@example.test", "hr_administrator")
        self.employee_user, _ = create_member(self.organization, "analytics-employee@example.test", "employee")
        self.other, self.other_membership = create_member(create_organization("Other Analytics", "other-analytics"), "other-hr@example.test", "hr_administrator")
        self.hr_client = authenticated_client(self.hr_user, self.organization)
        self.employee_client = authenticated_client(self.employee_user, self.organization)
        Employee.objects.create(organization=self.organization, user=self.employee_user, employee_number="RPT-1", first_name="Taylor", last_name="Jordan", hire_date=date(2024, 1, 2))

    def test_dashboard_and_report_are_available_to_authorized_hr(self):
        response = self.hr_client.get("/api/v1/reports/dashboard/")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIn("workforce", response.data["reports"])
        category = self.hr_client.get("/api/v1/reports/employees/")
        self.assertEqual(category.status_code, 200, category.data)
        self.assertEqual(category.data["results"][0]["employee_number"], "RPT-1")

    def test_employee_cannot_view_organization_reports_or_export(self):
        self.assertEqual(self.employee_client.get("/api/v1/reports/dashboard/").status_code, 403)
        self.assertEqual(self.employee_client.get("/api/v1/reports/payroll/").status_code, 403)
        self.assertEqual(self.employee_client.get("/api/v1/reports/workforce/export/").status_code, 403)

    def test_filters_reject_foreign_organization_ids(self):
        foreign_employee = Employee.objects.create(organization=self.other_membership.organization, user=self.other, employee_number="OTHER-1", first_name="Other", last_name="Person", hire_date=date(2024, 1, 2))
        response = self.hr_client.get(f"/api/v1/reports/employees/?employee={foreign_employee.pk}")
        self.assertEqual(response.status_code, 400)

    def test_exports_are_formula_safe_and_xlsx_is_a_workbook(self):
        self.assertEqual(csv_safe("  =1+1"), "'  =1+1")
        self.assertIn(b"'  =1+1", export_csv([{"value": "  =1+1"}]))
        self.assertTrue(export_xlsx([{"value": "=1+1"}]).startswith(b"PK"))

    def test_employee_export_includes_report_and_filter_metadata_and_audit(self):
        response = self.hr_client.get("/api/v1/reports/employees/export/?format=csv")
        self.assertEqual(response.resolver_match.url_name, "report-export", response.content)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn(b"Employee reports", response.content)
        self.assertIn(b"Period:", response.content)
        self.assertEqual(AuditLog.objects.filter(action="reports.export").count(), 1)

    def test_scheduled_report_rejects_recipient_without_category_access(self):
        response = self.hr_client.post("/api/v1/reports/schedules/", {"name": "Payroll", "category": "payroll", "frequency": "weekly", "recipients": [str(self.employee_user.pk)]}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_due_schedule_generates_one_retrievable_in_app_result(self):
        due = timezone.now() - timedelta(minutes=1)
        schedule = ReportSchedule.objects.create(organization=self.organization, created_by=self.hr_user, name="Workforce weekly", category="workforce", frequency="weekly", output_format="csv", run_at=due.time(), next_run_at=due)
        self.assertEqual(process_due_schedules(now=timezone.now()), 1)
        self.assertEqual(process_due_schedules(now=timezone.now()), 0)
        run = ReportScheduleRun.objects.get(schedule=schedule)
        self.assertEqual(run.result_data["status"], "succeeded")
        self.assertEqual(run.row_count, 1)

    def test_report_schedule_can_be_created_for_same_org_authorized_recipients(self):
        response = self.hr_client.post("/api/v1/reports/schedules/", {"name": "Attendance weekly", "category": "attendance", "frequency": "weekly", "recipients": [str(self.hr_user.pk)]}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        schedule = ReportSchedule.objects.get(pk=response.data["id"])
        self.assertEqual(list(schedule.recipients.values_list("id", flat=True)), [self.hr_user.pk])
