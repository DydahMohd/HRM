from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models import Sum
from django.core.management import call_command
from django.test import TestCase

from apps.attendance.models import AttendancePolicy, AttendanceRecord, Holiday
from apps.attendance.services import organization_today
from apps.core.test_utils import authenticated_client, create_employee, create_member, create_organization
from apps.departments.models import Branch, Department
from apps.employees.models import Employee
from apps.leaves.models import (
    LeaveApproval,
    LeaveApprovalDelegation,
    LeaveApprovalEvent,
    LeaveBalanceEntry,
    LeaveNotification,
    LeavePolicy,
    LeaveRequest,
    LeaveType,
    LeaveWorkflowStep,
)
from apps.leaves.services import (
    accrue_employee_leave,
    balance_summary,
    calculate_leave_days,
    leave_year_start,
    run_leave_notifications,
)
from apps.accounts.models import MembershipRole
from apps.permissions.models import Role


class LeaveManagementTests(TestCase):
    def setUp(self):
        cache.clear()
        self.organization = create_organization()
        self.other_organization = create_organization("Other Org", "other-org")
        self.hr_user, self.hr_membership = create_member(
            self.organization,
            "leave-hr@example.test",
            "hr_administrator",
        )
        self.employee_user, self.employee_membership = create_member(
            self.organization,
            "leave-employee@example.test",
            "employee",
        )
        self.manager_user, self.manager_membership = create_member(
            self.organization,
            "leave-manager@example.test",
            "department_manager",
        )
        self.foreign_hr, _membership = create_member(
            self.other_organization,
            "leave-foreign-hr@example.test",
            "hr_administrator",
        )
        self.manager = create_employee(
            self.organization,
            "M-001",
            user=self.manager_user,
            hire_date=date(2020, 1, 1),
        )
        self.employee = create_employee(
            self.organization,
            "L-001",
            user=self.employee_user,
            manager=self.manager,
            hire_date=date(2020, 1, 1),
        )
        self.other_employee = create_employee(
            self.other_organization,
            "FOREIGN-1",
            hire_date=date(2020, 1, 1),
        )
        self.hr_client = authenticated_client(self.hr_user, self.organization)
        self.employee_client = authenticated_client(self.employee_user, self.organization)
        self.manager_client = authenticated_client(self.manager_user, self.organization)
        self.foreign_client = authenticated_client(self.foreign_hr, self.other_organization)
        self.leave_type = LeaveType.objects.create(
            organization=self.organization,
            name="Annual Leave",
            code="annual",
            is_paid=True,
            annual_entitlement=Decimal("12"),
            accrual_method=LeaveType.AccrualMethod.ANNUAL,
            allow_half_day=True,
            carry_forward_enabled=True,
            carry_forward_limit=Decimal("5"),
        )
        self.policy = LeavePolicy.objects.create(organization=self.organization)
        AttendancePolicy.objects.create(
            organization=self.organization,
            working_days=[0, 1, 2, 3, 4],
        )
        self.workflow_step = LeaveWorkflowStep.objects.create(
            organization=self.organization,
            sequence=1,
            approver_type=LeaveWorkflowStep.ApproverType.MANAGER,
        )

    def next_workday(self, offset=1):
        current = organization_today(self.organization)
        target = current + timedelta(days=offset)
        while target.weekday() > 4:
            target += timedelta(days=1)
        return target

    def create_request(self, start_date=None, end_date=None, **extra):
        start = start_date or self.next_workday()
        end = end_date or start
        response = self.employee_client.post(
            "/api/v1/leave/requests/",
            {
                "leave_type": str(self.leave_type.pk),
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
                "reason": "Planned personal leave",
                "half_day": False,
                "half_day_period": "",
                **extra,
            },
            format="multipart",
        )
        return response

    def test_application_creates_pending_workflow_and_notifications(self):
        start = self.next_workday()
        end = start + timedelta(days=1)
        response = self.create_request(start, end)

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["total_days"], "2.000")
        self.assertEqual(response.data["status"], LeaveRequest.Status.PENDING)
        approval = LeaveApproval.objects.get(leave_request_id=response.data["id"])
        self.assertEqual(approval.assigned_to_id, self.manager_user.pk)
        self.assertEqual(approval.status, LeaveApproval.Status.PENDING)
        self.assertTrue(
            LeaveNotification.objects.filter(
                recipient=self.employee_user,
                kind=LeaveNotification.Kind.APPLICATION_SUBMITTED,
            ).exists()
        )
        self.assertTrue(
            LeaveNotification.objects.filter(
                recipient=self.manager_user,
                kind=LeaveNotification.Kind.APPROVAL_REQUESTED,
            ).exists()
        )

    def test_leave_days_exclude_weekends_and_recurring_holidays_and_support_half_days(self):
        friday = self.next_workday()
        while friday.weekday() != 4:
            friday += timedelta(days=1)
        following_monday = friday + timedelta(days=3)
        Holiday.objects.create(
            organization=self.organization,
            name="Recurring Day",
            date=date(2020, following_monday.month, following_monday.day),
            recurs_annually=True,
        )
        calculation = calculate_leave_days(
            self.employee,
            self.leave_type,
            friday,
            following_monday + timedelta(days=1),
        )
        self.assertEqual(calculation["total_days"], Decimal("2.0000"))
        self.assertEqual(
            calculation["leave_dates"],
            [friday.isoformat(), (following_monday + timedelta(days=1)).isoformat()],
        )

        half_day = calculate_leave_days(
            self.employee,
            self.leave_type,
            friday,
            friday,
            half_day=True,
        )
        self.assertEqual(half_day["total_days"], Decimal("0.5000"))

    def test_balance_validation_and_overlapping_request_protection(self):
        self.leave_type.annual_entitlement = Decimal("1")
        self.leave_type.save()
        start = self.next_workday()
        first = self.create_request(start, start)
        self.assertEqual(first.status_code, 201, first.data)
        overlapping = self.create_request(start, start)
        self.assertEqual(overlapping.status_code, 400)
        too_long = self.create_request(start + timedelta(days=1), start + timedelta(days=2))
        self.assertEqual(too_long.status_code, 400)
        self.assertIn("leave_type", too_long.data)

    def test_half_day_application_consumes_half_of_a_workday(self):
        half_type = LeaveType.objects.create(
            organization=self.organization,
            name="Half-day leave",
            code="half-day",
            annual_entitlement=Decimal("12"),
            allow_half_day=True,
        )
        start = self.next_workday()
        response = self.create_request(
            start,
            start,
            leave_type=str(half_type.pk),
            half_day=True,
            half_day_period="afternoon",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["total_days"], "0.500")
        self.assertTrue(response.data["half_day"])
        self.assertEqual(response.data["half_day_period"], "afternoon")

    def test_balance_adjustment_is_audited_and_ledger_scoped_to_employee(self):
        response = self.hr_client.post(
            "/api/v1/leave/balances/adjustments/",
            {
                "employee": str(self.employee.pk),
                "leave_type": str(self.leave_type.pk),
                "effective_date": organization_today(self.organization).isoformat(),
                "amount": "2",
                "reason": "Approved adjustment",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["actor_name"], f"{self.hr_user.first_name} {self.hr_user.last_name}".strip())
        ledger = self.employee_client.get("/api/v1/leave/ledger/")
        self.assertEqual(ledger.status_code, 200, ledger.data)
        self.assertEqual(ledger.data["count"], 1)
        self.assertEqual(ledger.data["results"][0]["reason"], "Approved adjustment")
        self.assertEqual(ledger.data["results"][0]["actor_name"], response.data["actor_name"])

    def test_manager_approval_updates_ledger_and_attendance_status(self):
        today = organization_today(self.organization)
        application = self.create_request(today, today)
        self.assertEqual(application.status_code, 201, application.data)
        pending_attendance = self.employee_client.get("/api/v1/attendance/today/")
        self.assertEqual(pending_attendance.status_code, 200)
        self.assertNotEqual(pending_attendance.data["status"], "on_leave")
        approved = self.manager_client.post(
            f"/api/v1/leave/requests/{application.data['id']}/approve/",
            {"comments": "Approved by manager"},
            format="json",
        )
        self.assertEqual(approved.status_code, 200, approved.data)
        self.assertEqual(approved.data["status"], LeaveRequest.Status.APPROVED)
        self.assertTrue(
            LeaveBalanceEntry.objects.filter(
                employee=self.employee,
                leave_type=self.leave_type,
                entry_type=LeaveBalanceEntry.EntryType.USAGE,
                amount=Decimal("-1.0000"),
            ).exists()
        )
        attendance_status = self.employee_client.get("/api/v1/attendance/today/")
        self.assertEqual(attendance_status.status_code, 200)
        self.assertEqual(attendance_status.data["status"], "on_leave")
        blocked_clock = self.employee_client.post("/api/v1/attendance/clock-in/", {}, format="json")
        self.assertEqual(blocked_clock.status_code, 400)

    def test_calendar_and_report_filters_support_department_and_branch(self):
        department = Department.objects.create(
            organization=self.organization,
            name="Operations",
            code="operations",
        )
        branch = Branch.objects.create(
            organization=self.organization,
            name="Dar Office",
            code="dar-office",
        )
        self.employee.department = department
        self.employee.branch = branch
        self.employee.save(update_fields=["department", "branch", "updated_at"])
        today = organization_today(self.organization)
        application = self.create_request(today, today)
        self.assertEqual(application.status_code, 201, application.data)
        approved = self.manager_client.post(
            f"/api/v1/leave/requests/{application.data['id']}/approve/",
            {"comments": "Approved"},
            format="json",
        )
        self.assertEqual(approved.status_code, 200, approved.data)

        calendar = self.manager_client.get(
            f"/api/v1/leave/calendar/?start={today.isoformat()}&end={today.isoformat()}&branch={branch.pk}"
        )
        self.assertEqual(calendar.status_code, 200, calendar.data)
        self.assertEqual([row["employee_id"] for row in calendar.data["results"]], [str(self.employee.pk)])
        other_branch = Branch.objects.create(
            organization=self.organization,
            name="Mwanza Office",
            code="mwanza-office",
        )
        filtered_out = self.manager_client.get(
            f"/api/v1/leave/calendar/?start={today.isoformat()}&end={today.isoformat()}&branch={other_branch.pk}"
        )
        self.assertEqual(filtered_out.status_code, 200, filtered_out.data)
        self.assertEqual(filtered_out.data["results"], [])
        report = self.manager_client.get(
            f"/api/v1/leave/reports/?department={department.pk}&branch={branch.pk}"
        )
        self.assertEqual(report.status_code, 200, report.data)
        self.assertEqual(report.data["count"], 1)

    def test_dashboard_metrics_are_limited_to_the_current_leave_year(self):
        today = organization_today(self.organization)
        application = self.create_request(today, today)
        approved = self.manager_client.post(
            f"/api/v1/leave/requests/{application.data['id']}/approve/",
            {"comments": "Approved"},
            format="json",
        )
        self.assertEqual(approved.status_code, 200, approved.data)
        policy = self.policy
        following_year_date = leave_year_end(leave_year_start(today, policy), policy) + timedelta(days=2)
        LeaveRequest.objects.create(
            organization=self.organization,
            employee=self.employee,
            leave_type=self.leave_type,
            start_date=following_year_date,
            end_date=following_year_date,
            total_days=Decimal("1"),
            leave_dates=[following_year_date.isoformat()],
            leave_year_days={},
            reason="Future year application",
            status=LeaveRequest.Status.REJECTED,
        )

        dashboard = self.hr_client.get("/api/v1/leave/dashboard/")
        self.assertEqual(dashboard.status_code, 200, dashboard.data)
        self.assertEqual(dashboard.data["metrics"]["employees_currently_on_leave"], 1)
        self.assertEqual(dashboard.data["metrics"]["approved_applications"], 1)
        self.assertEqual(dashboard.data["metrics"]["rejected_applications"], 0)

    def test_approval_rejects_conflicting_existing_attendance(self):
        today = organization_today(self.organization)
        AttendanceRecord.objects.create(
            organization=self.organization,
            employee=self.employee,
            attendance_date=today,
            clock_in_at=timezone_now(),
        )
        application = self.create_request(today, today)
        self.assertEqual(application.status_code, 201, application.data)
        result = self.manager_client.post(
            f"/api/v1/leave/requests/{application.data['id']}/approve/",
            {"comments": "Review"},
            format="json",
        )
        self.assertEqual(result.status_code, 400)
        self.assertEqual(
            LeaveRequest.objects.get(pk=application.data["id"]).status,
            LeaveRequest.Status.PENDING,
        )

    def test_multi_level_clarification_and_rejection_keep_history(self):
        LeaveWorkflowStep.objects.create(
            organization=self.organization,
            sequence=2,
            approver_type=LeaveWorkflowStep.ApproverType.ROLE,
            approver_role_code="hr_administrator",
        )
        application = self.create_request()
        self.assertEqual(application.status_code, 201, application.data)
        request_id = application.data["id"]

        clarification = self.manager_client.post(
            f"/api/v1/leave/requests/{request_id}/request-clarification/",
            {"comments": "Please attach more information."},
            format="json",
        )
        self.assertEqual(clarification.status_code, 200, clarification.data)
        self.assertEqual(clarification.data["status"], LeaveRequest.Status.CLARIFICATION)
        response = self.employee_client.post(
            f"/api/v1/leave/requests/{request_id}/respond/",
            {"comments": "Here is the additional information."},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["status"], LeaveRequest.Status.PENDING)

        manager_approval = self.manager_client.post(
            f"/api/v1/leave/requests/{request_id}/approve/",
            {"comments": "Manager approval"},
            format="json",
        )
        self.assertEqual(manager_approval.status_code, 200, manager_approval.data)
        self.assertEqual(manager_approval.data["status"], LeaveRequest.Status.PENDING)
        waiting_step = LeaveApproval.objects.get(leave_request_id=request_id, sequence=2)
        self.assertEqual(waiting_step.status, LeaveApproval.Status.PENDING)
        hr_approval = self.hr_client.post(
            f"/api/v1/leave/requests/{request_id}/reject/",
            {"comments": "Rejected by final approver"},
            format="json",
        )
        self.assertEqual(hr_approval.status_code, 200, hr_approval.data)
        self.assertEqual(hr_approval.data["status"], LeaveRequest.Status.REJECTED)
        self.assertEqual(
            LeaveApprovalEvent.objects.filter(approval__leave_request_id=request_id).count(),
            4,
        )

    def test_authorized_approver_can_delegate_and_only_delegate_can_review(self):
        delegate_user, _membership = create_member(
            self.organization,
            "leave-delegate@example.test",
            "department_manager",
        )
        delegate_client = authenticated_client(delegate_user, self.organization)
        application = self.create_request()
        self.assertEqual(application.status_code, 201, application.data)
        request_id = application.data["id"]

        candidates = self.manager_client.get("/api/v1/leave/approver-delegates/")
        self.assertEqual(candidates.status_code, 200, candidates.data)
        self.assertIn(str(delegate_user.pk), {item["id"] for item in candidates.data["results"]})
        delegated = self.manager_client.post(
            f"/api/v1/leave/requests/{request_id}/delegate/",
            {"delegate_to": str(delegate_user.pk), "reason": "Out of office"},
            format="json",
        )
        self.assertEqual(delegated.status_code, 200, delegated.data)
        self.assertEqual(
            delegated.data["approvals"][0]["delegations"][0]["delegate_to_name"],
            f"{delegate_user.first_name} {delegate_user.last_name}".strip(),
        )
        self.assertTrue(
            LeaveApprovalDelegation.objects.filter(
                approval__leave_request_id=request_id,
                delegated_by=self.manager_user,
                previous_assignee=self.manager_user,
                delegate_to=delegate_user,
                reason="Out of office",
            ).exists()
        )
        self.assertEqual(
            LeaveApprovalEvent.objects.filter(
                approval__leave_request_id=request_id,
                action=LeaveApprovalEvent.Action.DELEGATED,
            ).count(),
            1,
        )
        original_approver = self.manager_client.post(
            f"/api/v1/leave/requests/{request_id}/approve/",
            {"comments": "Should no longer own this step"},
            format="json",
        )
        self.assertEqual(original_approver.status_code, 403)
        delegated_approver = delegate_client.post(
            f"/api/v1/leave/requests/{request_id}/approve/",
            {"comments": "Delegated approval"},
            format="json",
        )
        self.assertEqual(delegated_approver.status_code, 200, delegated_approver.data)
        self.assertEqual(delegated_approver.data["status"], LeaveRequest.Status.APPROVED)

    def test_balance_accrual_is_idempotent_and_carry_forward_is_capped(self):
        today = organization_today(self.organization)
        previous_year = leave_year_start(today, self.policy).replace(year=leave_year_start(today, self.policy).year - 1)
        LeaveBalanceEntry.objects.create(
            organization=self.organization,
            employee=self.employee,
            leave_type=self.leave_type,
            leave_year_start=previous_year,
            effective_date=previous_year,
            entry_type=LeaveBalanceEntry.EntryType.ALLOCATION,
            amount=Decimal("10"),
            source_key=f"allocation:{previous_year.isoformat()}",
        )
        first_run = accrue_employee_leave(self.organization, self.employee, self.leave_type, today)
        second_run = accrue_employee_leave(self.organization, self.employee, self.leave_type, today)
        self.assertGreater(first_run, 0)
        self.assertEqual(second_run, 0)
        summary = balance_summary(
            self.employee,
            self.leave_type,
            leave_year_start(today, self.policy),
        )
        self.assertEqual(summary["carried_forward"], Decimal("5.0000"))
        self.assertEqual(summary["accrued"], Decimal("12.0000"))

    def test_monthly_and_pro_rata_accrual_methods(self):
        today = organization_today(self.organization)
        monthly = LeaveType.objects.create(
            organization=self.organization,
            name="Monthly accrual",
            code="monthly",
            annual_entitlement=Decimal("12"),
            accrual_method=LeaveType.AccrualMethod.MONTHLY,
        )
        prorata = LeaveType.objects.create(
            organization=self.organization,
            name="Pro rata",
            code="pro-rata",
            annual_entitlement=Decimal("12"),
            accrual_method=LeaveType.AccrualMethod.PRO_RATA,
        )
        monthly_count = accrue_employee_leave(self.organization, self.employee, monthly, today)
        monthly_amount = LeaveBalanceEntry.objects.filter(
            employee=self.employee,
            leave_type=monthly,
        ).aggregate(total=Sum("amount"))["total"]
        pro_count = accrue_employee_leave(self.organization, self.employee, prorata, today)
        pro_amount = LeaveBalanceEntry.objects.filter(
            employee=self.employee,
            leave_type=prorata,
        ).aggregate(total=Sum("amount"))["total"]
        self.assertGreater(monthly_count, 0)
        self.assertGreater(pro_count, 0)
        self.assertGreater(monthly_amount, Decimal("0"))
        self.assertGreater(pro_amount, Decimal("0"))
        self.assertLessEqual(monthly_amount, Decimal("12.0000"))
        self.assertLessEqual(pro_amount, Decimal("12.0000"))
        self.assertEqual(accrue_employee_leave(self.organization, self.employee, monthly, today), 0)
        self.assertEqual(accrue_employee_leave(self.organization, self.employee, prorata, today), 0)

    def test_monthly_accrual_covers_partial_final_month_for_departing_employee(self):
        today = organization_today(self.organization)
        departing = create_employee(
            self.organization,
            "L-002",
            hire_date=date(2020, 1, 1),
        )
        departing.status = Employee.Status.TERMINATED
        departing.terminated_at = today
        departing.save(update_fields=["status", "terminated_at", "updated_at"])
        monthly = LeaveType.objects.create(
            organization=self.organization,
            name="Monthly termination",
            code="monthly-termination",
            annual_entitlement=Decimal("12"),
            accrual_method=LeaveType.AccrualMethod.MONTHLY,
        )

        created = accrue_employee_leave(self.organization, departing, monthly, today)
        amount = LeaveBalanceEntry.objects.filter(
            employee=departing,
            leave_type=monthly,
        ).aggregate(total=Sum("amount"))["total"]
        expected = Decimal(today.month - 1) + (
            Decimal(today.day) / Decimal(monthrange(today.year, today.month)[1])
        )
        self.assertGreater(created, 0)
        self.assertAlmostEqual(float(amount), float(expected), places=3)

    def test_scheduled_leave_job_uses_organization_date_and_is_idempotent(self):
        monthly = LeaveType.objects.create(
            organization=self.organization,
            name="Scheduled monthly",
            code="scheduled-monthly",
            annual_entitlement=Decimal("12"),
            accrual_method=LeaveType.AccrualMethod.MONTHLY,
        )
        as_of = date(2025, 11, 15)
        first_output = StringIO()
        second_output = StringIO()
        with patch("apps.attendance.services.organization_today", return_value=as_of):
            call_command(
                "process_leave_jobs",
                organization=str(self.organization.pk),
                stdout=first_output,
            )
            call_command(
                "process_leave_jobs",
                organization=str(self.organization.pk),
                stdout=second_output,
            )
        self.assertIn("leave balance accrual entr", first_output.getvalue())
        self.assertIn("Created 0 leave balance accrual entr", second_output.getvalue())
        self.assertTrue(
            LeaveBalanceEntry.objects.filter(
                employee=self.employee,
                leave_type=monthly,
                source_key="monthly:2025-10",
            ).exists()
        )
        self.assertFalse(
            LeaveBalanceEntry.objects.filter(
                employee=self.employee,
                leave_type=monthly,
                source_key="monthly:2025-11",
            ).exists()
        )

    def test_role_scope_tenant_isolation_and_self_approval_prevention(self):
        foreign_type = LeaveType.objects.create(
            organization=self.other_organization,
            name="Foreign leave",
            code="foreign",
            annual_entitlement=Decimal("10"),
        )
        foreign_request = LeaveRequest.objects.create(
            organization=self.other_organization,
            employee=self.other_employee,
            leave_type=foreign_type,
            start_date=self.next_workday(),
            end_date=self.next_workday(),
            total_days=Decimal("1"),
            leave_dates=[self.next_workday().isoformat()],
            leave_year_days={},
            reason="Foreign application",
        )
        own_request = self.create_request()
        self.assertEqual(own_request.status_code, 201, own_request.data)
        own_detail = self.employee_client.get(f"/api/v1/leave/requests/{own_request.data['id']}/")
        self.assertEqual(own_detail.status_code, 200)
        foreign_detail = self.hr_client.get(f"/api/v1/leave/requests/{foreign_request.pk}/")
        self.assertEqual(foreign_detail.status_code, 404)
        employee_types = self.employee_client.post("/api/v1/leave/types/", {}, format="json")
        self.assertEqual(employee_types.status_code, 403)

        hr_role = Role.objects.get(code="hr_administrator")
        MembershipRole.objects.create(
            organization=self.organization,
            membership=self.employee_membership,
            role=hr_role,
        )
        self_approval = self.employee_client.post(
            f"/api/v1/leave/requests/{own_request.data['id']}/approve/",
            {"comments": "Attempted self approval"},
            format="json",
        )
        self.assertEqual(self_approval.status_code, 403)
        self.assertEqual(
            LeaveRequest.objects.get(pk=own_request.data["id"]).status,
            LeaveRequest.Status.PENDING,
        )

    def test_unpaid_leave_does_not_require_a_balance(self):
        unpaid = LeaveType.objects.create(
            organization=self.organization,
            name="Unpaid leave",
            code="unpaid",
            is_paid=False,
            annual_entitlement=Decimal("0"),
            accrual_method=LeaveType.AccrualMethod.CUSTOM,
        )
        response = self.employee_client.post(
            "/api/v1/leave/requests/",
            {
                "leave_type": str(unpaid.pk),
                "start_date": self.next_workday().isoformat(),
                "end_date": self.next_workday().isoformat(),
                "reason": "Unpaid personal leave",
                "half_day": False,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)

    def test_required_supporting_document_and_private_file_validation(self):
        documented = LeaveType.objects.create(
            organization=self.organization,
            name="Documented leave",
            code="documented",
            annual_entitlement=Decimal("12"),
            requires_document=True,
        )
        body = {
            "leave_type": str(documented.pk),
            "start_date": self.next_workday().isoformat(),
            "end_date": self.next_workday().isoformat(),
            "reason": "Supporting document required",
        }
        missing = self.employee_client.post("/api/v1/leave/requests/", body, format="multipart")
        self.assertEqual(missing.status_code, 400)
        self.assertIn("supporting_document", missing.data)

        invalid_file = SimpleUploadedFile(
            "supporting.txt",
            b"not a permitted document",
            content_type="text/plain",
        )
        invalid = self.employee_client.post(
            "/api/v1/leave/requests/",
            {**body, "supporting_document": invalid_file},
            format="multipart",
        )
        self.assertEqual(invalid.status_code, 400)
        self.assertIn("file", str(invalid.data).lower())

    def test_low_balance_and_upcoming_notifications_are_idempotent(self):
        today = organization_today(self.organization)
        self.policy.low_balance_threshold = Decimal("20")
        self.policy.upcoming_notice_days = 7
        self.policy.save()
        start = self.next_workday()
        application = self.create_request(start, start)
        self.assertEqual(application.status_code, 201, application.data)
        approved = self.manager_client.post(
            f"/api/v1/leave/requests/{application.data['id']}/approve/",
            {"comments": "Approved"},
            format="json",
        )
        self.assertEqual(approved.status_code, 200, approved.data)
        first = run_leave_notifications(as_of=today, organization=self.organization)
        second = run_leave_notifications(as_of=today, organization=self.organization)
        self.assertGreater(first, 0)
        self.assertEqual(second, 0)
        self.assertTrue(
            LeaveNotification.objects.filter(
                recipient=self.employee_user,
                kind=LeaveNotification.Kind.UPCOMING,
            ).exists()
        )
        self.assertTrue(
            LeaveNotification.objects.filter(
                recipient=self.employee_user,
                kind=LeaveNotification.Kind.LOW_BALANCE,
            ).exists()
        )


def timezone_now():
    from django.utils import timezone

    return timezone.now()
