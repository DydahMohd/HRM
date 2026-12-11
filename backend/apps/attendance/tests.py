from datetime import date, datetime, time, timedelta, timezone as datetime_timezone
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.core.cache import cache
from django.test import TestCase

from apps.attendance.models import (
    AttendanceCorrectionRequest,
    AttendancePolicy,
    AttendanceRecord,
    AttendanceRevision,
    Holiday,
    Shift,
)
from apps.attendance.services import organization_today, recalculate_attendance
from apps.core.test_utils import authenticated_client, create_member, create_organization
from apps.employees.models import Employee
from apps.organizations.models import OrganizationSettings


class AttendanceApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.organization = create_organization()
        self.other_organization = create_organization("Other Org", "other-org")
        self.hr_user, _membership = create_member(
            self.organization,
            "attendance-hr@example.test",
            "hr_administrator",
        )
        self.employee_user, _membership = create_member(
            self.organization,
            "attendance-employee@example.test",
            "employee",
        )
        self.employee = Employee.objects.create(
            organization=self.organization,
            user=self.employee_user,
            employee_number="AT-100",
            first_name="Jordan",
            last_name="Taylor",
            hire_date=date(2020, 1, 1),
        )
        self.hr_client = authenticated_client(self.hr_user, self.organization)
        self.employee_client = authenticated_client(self.employee_user, self.organization)
        self.foreign_hr, _membership = create_member(
            self.other_organization,
            "other-attendance-hr@example.test",
            "hr_administrator",
        )
        self.foreign_client = authenticated_client(self.foreign_hr, self.other_organization)
        self.policy = AttendancePolicy.objects.create(
            organization=self.organization,
            official_start_time=time(9, 0),
            official_end_time=time(17, 0),
            working_days=[0, 1, 2, 3, 4],
            grace_period_minutes=5,
            minimum_working_minutes=240,
            overtime_threshold_minutes=480,
        )

    def test_clock_actions_prevent_duplicates_and_calculate_break_late_and_overtime(self):
        current = [datetime(2026, 1, 5, 9, 15, tzinfo=datetime_timezone.utc)]
        with patch("apps.attendance.api.timezone.now", side_effect=lambda: current[0]):
            clock_in = self.employee_client.post("/api/v1/attendance/clock-in/", {}, format="json")
            duplicate = self.employee_client.post("/api/v1/attendance/clock-in/", {}, format="json")
            self.assertEqual(clock_in.status_code, 201, clock_in.data)
            self.assertEqual(duplicate.status_code, 400)
            self.assertEqual(clock_in.data["late_minutes"], 10)

            current[0] = datetime(2026, 1, 5, 12, 0, tzinfo=datetime_timezone.utc)
            break_start = self.employee_client.post("/api/v1/attendance/break-start/", {}, format="json")
            duplicate_break = self.employee_client.post("/api/v1/attendance/break-start/", {}, format="json")
            blocked_clock_out = self.employee_client.post("/api/v1/attendance/clock-out/", {}, format="json")
            self.assertEqual(break_start.status_code, 200, break_start.data)
            self.assertEqual(duplicate_break.status_code, 400)
            self.assertEqual(blocked_clock_out.status_code, 400)

            current[0] = datetime(2026, 1, 5, 12, 30, tzinfo=datetime_timezone.utc)
            break_end = self.employee_client.post("/api/v1/attendance/break-end/", {}, format="json")
            self.assertEqual(break_end.status_code, 200, break_end.data)

            current[0] = datetime(2026, 1, 5, 18, 0, tzinfo=datetime_timezone.utc)
            clock_out = self.employee_client.post("/api/v1/attendance/clock-out/", {}, format="json")
            duplicate_clock_out = self.employee_client.post("/api/v1/attendance/clock-out/", {}, format="json")

        self.assertEqual(clock_out.status_code, 200, clock_out.data)
        self.assertEqual(clock_out.data["status"], AttendanceRecord.Status.LATE)
        self.assertEqual(clock_out.data["break_duration_minutes"], 30)
        self.assertEqual(clock_out.data["net_working_minutes"], 495)
        self.assertEqual(clock_out.data["overtime_minutes"], 15)
        self.assertEqual(duplicate_clock_out.status_code, 400)
        self.assertEqual(AttendanceRecord.objects.count(), 1)

    def test_clock_out_after_midnight_uses_open_overnight_attendance(self):
        shift = Shift.objects.create(
            organization=self.organization,
            name="Night",
            code="night",
            kind=Shift.Kind.NIGHT,
            start_time=time(22, 0),
            end_time=time(6, 0),
            break_duration_minutes=0,
            grace_period_minutes=0,
            working_days=[0, 1, 2, 3, 4, 5, 6],
        )
        self.policy.default_shift = shift
        self.policy.save()
        current = [datetime(2026, 1, 5, 22, 0, tzinfo=datetime_timezone.utc)]
        with patch("apps.attendance.api.timezone.now", side_effect=lambda: current[0]):
            clock_in = self.employee_client.post("/api/v1/attendance/clock-in/", {}, format="json")
            current[0] = datetime(2026, 1, 6, 6, 0, tzinfo=datetime_timezone.utc)
            clock_out = self.employee_client.post("/api/v1/attendance/clock-out/", {}, format="json")

        self.assertEqual(clock_in.status_code, 201, clock_in.data)
        self.assertEqual(clock_out.status_code, 200, clock_out.data)
        self.assertEqual(clock_out.data["attendance_date"], "2026-01-05")
        self.assertEqual(clock_out.data["net_working_minutes"], 480)
        self.assertEqual(clock_out.data["status"], AttendanceRecord.Status.PRESENT)

    def test_clock_actions_reject_non_advancing_server_timestamps(self):
        current = [datetime(2026, 1, 5, 9, 0, tzinfo=datetime_timezone.utc)]
        with patch("apps.attendance.api.timezone.now", side_effect=lambda: current[0]):
            clock_in = self.employee_client.post("/api/v1/attendance/clock-in/", {}, format="json")
            clock_out = self.employee_client.post("/api/v1/attendance/clock-out/", {}, format="json")
        self.assertEqual(clock_in.status_code, 201, clock_in.data)
        self.assertEqual(clock_out.status_code, 400)
        self.assertIsNone(AttendanceRecord.objects.get().clock_out_at)

    def test_organization_timezone_controls_attendance_date_and_dst_duration(self):
        settings = OrganizationSettings.objects.get(organization=self.organization)
        settings.timezone = "America/Los_Angeles"
        settings.save()
        instant = datetime(2026, 1, 5, 7, 30, tzinfo=datetime_timezone.utc)
        self.assertEqual(organization_today(self.organization, instant), date(2026, 1, 4))

        settings.timezone = "America/New_York"
        settings.save()
        shift = Shift.objects.create(
            organization=self.organization,
            name="Spring transition",
            code="spring-transition",
            start_time=time(0, 0),
            end_time=time(8, 0),
            break_duration_minutes=0,
            grace_period_minutes=0,
            working_days=[6],
        )
        self.policy.default_shift = shift
        self.policy.working_days = [6]
        self.policy.save()
        record = AttendanceRecord.objects.create(
            organization=self.organization,
            employee=self.employee,
            shift=shift,
            attendance_date=date(2026, 3, 8),
            clock_in_at=datetime(2026, 3, 8, 5, 0, tzinfo=datetime_timezone.utc),
            clock_out_at=datetime(2026, 3, 8, 12, 0, tzinfo=datetime_timezone.utc),
        )
        recalculate_attendance(record, final=True)
        record.save()
        self.assertEqual(record.net_working_minutes, 420)
        self.assertEqual(record.early_departure_minutes, 0)

    def test_early_departure_and_half_day_are_calculated(self):
        record = AttendanceRecord.objects.create(
            organization=self.organization,
            employee=self.employee,
            attendance_date=date(2026, 1, 5),
            clock_in_at=datetime(2026, 1, 5, 9, 0, tzinfo=datetime_timezone.utc),
            clock_out_at=datetime(2026, 1, 5, 11, 0, tzinfo=datetime_timezone.utc),
        )
        recalculate_attendance(record, final=True)
        record.save()
        self.assertEqual(record.early_departure_minutes, 360)
        self.assertEqual(record.status, AttendanceRecord.Status.HALF_DAY)

    def test_shift_assignment_policy_and_holiday_admin_workflows(self):
        shift_response = self.hr_client.post(
            "/api/v1/attendance/shifts/",
            {
                "name": "Standard",
                "code": "standard",
                "kind": "day",
                "start_time": "09:00:00",
                "end_time": "17:00:00",
                "break_duration_minutes": 60,
                "grace_period_minutes": 5,
                "working_days": [0, 1, 2, 3, 4],
                "status": "active",
            },
            format="json",
        )
        self.assertEqual(shift_response.status_code, 201, shift_response.data)
        policy_response = self.hr_client.patch(
            "/api/v1/attendance/policy/",
            {"default_shift": shift_response.data["id"], "overtime_threshold_minutes": 450},
            format="json",
        )
        self.assertEqual(policy_response.status_code, 200, policy_response.data)

        assignment_response = self.hr_client.post(
            "/api/v1/attendance/shift-assignments/",
            {
                "employee": str(self.employee.pk),
                "shift": shift_response.data["id"],
                "effective_from": "2026-01-01",
            },
            format="json",
        )
        self.assertEqual(assignment_response.status_code, 201, assignment_response.data)
        overlapping = self.hr_client.post(
            "/api/v1/attendance/shift-assignments/",
            {
                "employee": str(self.employee.pk),
                "shift": shift_response.data["id"],
                "effective_from": "2026-02-01",
            },
            format="json",
        )
        self.assertEqual(overlapping.status_code, 400)

        holiday = self.hr_client.post(
            "/api/v1/attendance/holidays/",
            {
                "name": "Founders Day",
                "date": date.today().isoformat(),
                "recurs_annually": True,
            },
            format="json",
        )
        self.assertEqual(holiday.status_code, 201, holiday.data)
        self.assertEqual(holiday.data["name"], "Founders Day")

    def test_attendance_correction_approval_creates_revision_and_audit(self):
        local_today = organization_today(self.organization)
        attendance_date = local_today - timedelta(days=1)
        start = datetime.combine(attendance_date, time(9, 0), tzinfo=ZoneInfo("UTC"))
        end = start + timedelta(hours=8)
        request_response = self.employee_client.post(
            "/api/v1/attendance/corrections/",
            {
                "attendance_date": attendance_date.isoformat(),
                "requested_clock_in_at": start.isoformat(),
                "requested_clock_out_at": end.isoformat(),
                "reason": "Forgot to clock in",
            },
            format="json",
        )
        self.assertEqual(request_response.status_code, 201, request_response.data)
        correction_id = request_response.data["id"]
        duplicate_request = self.employee_client.post(
            "/api/v1/attendance/corrections/",
            {
                "attendance_date": attendance_date.isoformat(),
                "requested_clock_in_at": start.isoformat(),
                "requested_clock_out_at": end.isoformat(),
                "reason": "Second request for the same day",
            },
            format="json",
        )
        self.assertEqual(duplicate_request.status_code, 400)

        approved = self.hr_client.post(
            f"/api/v1/attendance/corrections/{correction_id}/approve/",
            {"review_reason": "Verified with supervisor"},
            format="json",
        )
        self.assertEqual(approved.status_code, 200, approved.data)
        self.assertEqual(approved.data["status"], AttendanceCorrectionRequest.Status.APPROVED)
        revision = AttendanceRevision.objects.get(correction_request_id=correction_id)
        self.assertIsNone(revision.previous_clock_in_at)
        self.assertEqual(revision.actor_id, self.hr_user.pk)
        self.assertEqual(revision.reason, "Verified with supervisor")
        self.assertTrue(
            self.hr_client.get("/api/v1/audit-logs/").data["count"] > 0
        )

    def test_correction_rejection_and_timezone_validation(self):
        local_today = organization_today(self.organization)
        attendance_date = local_today - timedelta(days=2)
        clock_in = datetime.combine(attendance_date, time(9, 0), tzinfo=ZoneInfo("UTC"))
        request_response = self.employee_client.post(
            "/api/v1/attendance/corrections/",
            {
                "attendance_date": attendance_date.isoformat(),
                "requested_clock_in_at": clock_in.replace(tzinfo=None).isoformat(),
                "reason": "Missing clock-in",
            },
            format="json",
        )
        self.assertEqual(request_response.status_code, 400)

        request_response = self.employee_client.post(
            "/api/v1/attendance/corrections/",
            {
                "attendance_date": attendance_date.isoformat(),
                "requested_clock_in_at": clock_in.isoformat(),
                "reason": "Missing clock-in",
            },
            format="json",
        )
        self.assertEqual(request_response.status_code, 201, request_response.data)
        rejected = self.hr_client.post(
            f"/api/v1/attendance/corrections/{request_response.data['id']}/reject/",
            {"review_reason": "Insufficient evidence"},
            format="json",
        )
        self.assertEqual(rejected.status_code, 200, rejected.data)
        self.assertEqual(rejected.data["status"], AttendanceCorrectionRequest.Status.REJECTED)
        self.assertEqual(AttendanceRecord.objects.count(), 0)

    def test_daily_status_reports_holidays_weekends_and_role_scoping(self):
        holiday_date = date(2026, 1, 5)
        Holiday.objects.create(
            organization=self.organization,
            name="Company Day",
            date=holiday_date,
        )
        holiday_status = self.hr_client.get(
            f"/api/v1/attendance/daily-status/?date={holiday_date.isoformat()}"
        )
        self.assertEqual(holiday_status.status_code, 200)
        self.assertEqual(holiday_status.data["results"][0]["status"], AttendanceRecord.Status.HOLIDAY)
        self.assertTrue(holiday_status.data["results"][0]["is_derived"])
        weekend_status = self.hr_client.get("/api/v1/attendance/daily-status/?date=2026-01-04")
        self.assertEqual(weekend_status.status_code, 200)
        self.assertEqual(weekend_status.data["results"][0]["status"], AttendanceRecord.Status.WEEKEND)

        no_shift_permission = self.employee_client.post(
            "/api/v1/attendance/shifts/",
            {},
            format="json",
        )
        own_history = self.employee_client.get(
            f"/api/v1/attendance/daily-status/?date={holiday_date.isoformat()}"
        )
        self.assertEqual(no_shift_permission.status_code, 403)
        self.assertEqual(own_history.status_code, 200)
        self.assertEqual(len(own_history.data["results"]), 1)

        foreign_record = AttendanceRecord.objects.create(
            organization=self.other_organization,
            employee=Employee.objects.create(
                organization=self.other_organization,
                employee_number="AT-FOREIGN",
                first_name="Foreign",
                last_name="Employee",
                hire_date=date(2020, 1, 1),
            ),
            attendance_date=holiday_date,
        )
        foreign_detail = self.hr_client.get(f"/api/v1/attendance/records/{foreign_record.pk}/")
        self.assertEqual(foreign_detail.status_code, 404)

        coworker = Employee.objects.create(
            organization=self.organization,
            employee_number="AT-101",
            first_name="Casey",
            last_name="Morgan",
            hire_date=date(2020, 1, 1),
        )
        coworker_record = AttendanceRecord.objects.create(
            organization=self.organization,
            employee=coworker,
            attendance_date=holiday_date,
        )
        self_detail = self.employee_client.get(f"/api/v1/attendance/records/{coworker_record.pk}/")
        self.assertEqual(self_detail.status_code, 404)

    def test_attendance_report_date_and_employee_filters(self):
        attendance_date = date(2026, 1, 5)
        record = AttendanceRecord.objects.create(
            organization=self.organization,
            employee=self.employee,
            attendance_date=attendance_date,
            clock_in_at=datetime(2026, 1, 5, 9, 0, tzinfo=datetime_timezone.utc),
        )
        response = self.hr_client.get(
            f"/api/v1/attendance/reports/?from={attendance_date.isoformat()}&to={attendance_date.isoformat()}&employee={self.employee.pk}"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["id"], str(record.pk))

    def test_dashboard_aggregates_real_attendance_and_expected_workdays(self):
        today = organization_today(self.organization)
        self.policy.official_start_time = time(0, 0)
        self.policy.official_end_time = time(23, 59)
        self.policy.grace_period_minutes = 0
        self.policy.working_days = [today.weekday()]
        self.policy.save()
        AttendanceRecord.objects.create(
            organization=self.organization,
            employee=self.employee,
            attendance_date=today,
            clock_in_at=datetime.combine(today, time(9, 0), tzinfo=datetime_timezone.utc),
        )
        response = self.hr_client.get("/api/v1/attendance/dashboard/?period=week")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["metrics"]["total_employees"], 1)
        self.assertEqual(response.data["metrics"]["present_today"], 1)
        self.assertEqual(response.data["metrics"]["attendance_percentage"], 100)
        self.assertEqual(sum(point["clocked_in"] for point in response.data["trend"]), 1)

    def test_invalid_organization_timezone_returns_an_explicit_error(self):
        settings = OrganizationSettings.objects.get(organization=self.organization)
        settings.timezone = "Not/A_Timezone"
        settings.save()
        response = self.employee_client.get("/api/v1/attendance/today/")
        self.assertEqual(response.status_code, 400)
        self.assertIn("timezone", response.data)
