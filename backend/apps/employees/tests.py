from datetime import date, timedelta
from io import BytesIO, StringIO
import tempfile

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from PIL import Image

from apps.core.test_utils import (
    authenticated_client,
    create_department,
    create_employee,
    create_member,
    create_organization,
)
from apps.employees.models import ContractExpiryNotification, Employee, EmployeeContact, EmployeeDocument, EmployeeHistory, EmploymentContract
from apps.employees.storage import private_employee_storage
from apps.accounts.models import CustomUser, Membership, MembershipRole
from apps.permissions.models import Role


class EmployeeApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.private_uploads = tempfile.TemporaryDirectory()
        self.addCleanup(self.private_uploads.cleanup)
        self.original_storage_location = private_employee_storage._location
        private_employee_storage._location = self.private_uploads.name
        private_employee_storage.__dict__.pop("location", None)
        self.addCleanup(self._restore_private_storage)
        self.organization = create_organization()
        self.other_organization = create_organization("Other Org", "other-org")
        self.hr_user, _membership = create_member(
            self.organization,
            "hr@example.test",
            "hr_administrator",
        )
        self.other_hr, _other_membership = create_member(
            self.other_organization,
            "other-hr@example.test",
            "hr_administrator",
        )
        self.client = authenticated_client(self.hr_user, self.organization)
        self.department = create_department(self.organization)
        self.foreign_department = create_department(
            self.other_organization,
            "Restricted",
            "restricted",
        )

    def _restore_private_storage(self):
        private_employee_storage._location = self.original_storage_location
        private_employee_storage.__dict__.pop("location", None)

    def payload(self, **overrides):
        return {
            "employee_number": "E-100",
            "first_name": "Avery",
            "last_name": "Stone",
            "hire_date": date.today().isoformat(),
            "department": str(self.department.pk),
            **overrides,
        }

    def test_create_list_detail_update_and_deactivate_employee(self):
        created = self.client.post(
            "/api/v1/employees/",
            self.payload(
                contacts=[{"kind": "personal_email", "value": "avery@example.test", "is_primary": True}],
                addresses=[{
                    "line_1": "1 Main Street",
                    "city": "Example City",
                    "country_code": "us",
                }],
                emergency_contacts=[{
                    "name": "Taylor Stone",
                    "relationship": "Sibling",
                    "phone": "+15555550100",
                    "priority": 1,
                }],
            ),
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        employee_id = created.data["id"]
        self.assertEqual(created.data["employee_number"], "E-100")

        listing = self.client.get("/api/v1/employees/")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.data["count"], 1)
        self.assertEqual(listing.data["results"][0]["id"], employee_id)

        detail = self.client.get(f"/api/v1/employees/{employee_id}/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.data["contacts"][0]["value"], "avery@example.test")
        self.assertEqual(detail.data["addresses"][0]["country_code"], "US")
        self.assertEqual(detail.data["emergency_contacts"][0]["name"], "Taylor Stone")
        self.assertNotIn("storage_key", str(detail.data))

        updated = self.client.patch(
            f"/api/v1/employees/{employee_id}/",
            {"preferred_name": "Av"},
            format="json",
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.data["preferred_name"], "Av")

        deactivated = self.client.post(f"/api/v1/employees/{employee_id}/deactivate/")
        self.assertEqual(deactivated.status_code, 200)
        self.assertEqual(deactivated.data["status"], Employee.Status.INACTIVE)
        self.assertTrue(
            self.client.get("/api/v1/audit-logs/").data["count"] >= 3
        )

    def test_search_and_filters_are_tenant_scoped(self):
        first = self.client.post("/api/v1/employees/", self.payload(), format="json")
        self.assertEqual(first.status_code, 201)
        create_employee(self.other_organization, "FOREIGN-1")

        search = self.client.get("/api/v1/employees/?search=Avery")
        self.assertEqual(search.data["count"], 1)
        filtered = self.client.get(f"/api/v1/employees/?department={self.department.pk}&status=active")
        self.assertEqual(filtered.data["count"], 1)
        foreign_detail = self.client.get(
            f"/api/v1/employees/{Employee.objects.get(organization=self.other_organization).pk}/"
        )
        self.assertEqual(foreign_detail.status_code, 404)

    def test_initial_status_emergency_address_and_compensation_history(self):
        created = self.client.post(
            "/api/v1/employees/",
            self.payload(
                employee_number="E-102",
                status=Employee.Status.ON_LEAVE,
                salary="85000.00",
                salary_currency="USD",
                emergency_contacts=[{
                    "name": "Jordan Stone",
                    "relationship": "Partner",
                    "phone": "+15555550101",
                    "address": "2 Main Street",
                }],
            ),
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        employee_id = created.data["id"]
        self.assertEqual(created.data["status"], Employee.Status.ON_LEAVE)

        detail = self.client.get(f"/api/v1/employees/{employee_id}/")
        self.assertEqual(detail.data["salary"], "85000.00")
        self.assertEqual(detail.data["emergency_contacts"][0]["address"], "2 Main Street")

        updated = self.client.patch(
            f"/api/v1/employees/{employee_id}/",
            {
                "salary": "90000.00",
                "change_reason": "Annual compensation review",
            },
            format="json",
        )
        self.assertEqual(updated.status_code, 200, updated.data)
        history = self.client.get(f"/api/v1/employees/{employee_id}/history/")
        compensation = next(
            item for item in history.data
            if item["event_type"] == EmployeeHistory.EventType.COMPENSATION_CHANGE
        )
        self.assertEqual(compensation["reason"], "Annual compensation review")
        self.assertEqual(compensation["changes"]["salary"]["to"], "90000.00")

    def test_hire_date_range_requires_start_on_or_before_end(self):
        response = self.client.get(
            "/api/v1/employees/?hire_date_from=2025-02-01&hire_date_to=2025-01-01"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("hire_date_to", response.data)

    def test_cross_organization_department_and_invalid_filters_are_rejected(self):
        foreign = self.client.post(
            "/api/v1/employees/",
            self.payload(employee_number="E-101", department=str(self.foreign_department.pk)),
            format="json",
        )
        invalid_department = self.client.get("/api/v1/employees/?department=not-a-uuid")
        invalid_status = self.client.get("/api/v1/employees/?status=unknown")

        self.assertEqual(foreign.status_code, 400)
        self.assertIn("department", foreign.data)
        self.assertEqual(invalid_department.status_code, 400)
        self.assertEqual(invalid_status.status_code, 400)

    def test_finance_role_can_only_read_basic_fields(self):
        finance_user, _membership = create_member(
            self.organization,
            "finance@example.test",
            "finance_officer",
        )
        employee = create_employee(self.organization, "E-200")
        EmployeeContact.objects.create(
            organization=self.organization,
            employee=employee,
            kind=EmployeeContact.Kind.WORK_EMAIL,
            value="confidential@example.test",
            is_primary=True,
        )
        finance_client = authenticated_client(finance_user, self.organization)

        listing = finance_client.get("/api/v1/employees/")
        private_contact_search = finance_client.get(
            "/api/v1/employees/?search=confidential%40example.test"
        )
        denied = finance_client.post(
            "/api/v1/employees/",
            self.payload(employee_number="E-201"),
            format="json",
        )

        self.assertEqual(listing.status_code, 200)
        self.assertNotIn("contacts", listing.data["results"][0])
        self.assertEqual(private_contact_search.data["count"], 0)
        self.assertEqual(denied.status_code, 403)

    def test_employee_role_can_only_read_own_profile(self):
        employee_user, _membership = create_member(
            self.organization,
            "staff@example.test",
            "employee",
        )
        own = create_employee(
            self.organization,
            "E-300",
            user=employee_user,
        )
        create_employee(self.organization, "E-301")
        employee_client = authenticated_client(employee_user, self.organization)

        listing = employee_client.get("/api/v1/employees/")
        other = employee_client.get(f"/api/v1/employees/{Employee.objects.get(employee_number='E-301').pk}/")

        self.assertEqual(listing.data["count"], 1)
        self.assertEqual(listing.data["results"][0]["id"], str(own.pk))
        self.assertEqual(other.status_code, 404)

    def test_department_manager_is_limited_to_direct_reports(self):
        manager_user, _membership = create_member(
            self.organization,
            "manager@example.test",
            "department_manager",
        )
        manager = create_employee(
            self.organization,
            "E-MANAGER",
            user=manager_user,
            department=self.department,
        )
        direct_report = create_employee(
            self.organization,
            "E-REPORT",
            manager=manager,
            department=self.department,
        )
        create_employee(self.organization, "E-OTHER", department=self.department)
        manager_client = authenticated_client(manager_user, self.organization)

        listing = manager_client.get("/api/v1/employees/")
        forbidden_write = manager_client.patch(
            f"/api/v1/employees/{direct_report.pk}/",
            {"preferred_name": "Not permitted"},
            format="json",
        )

        self.assertEqual(listing.data["count"], 1)
        self.assertEqual(listing.data["results"][0]["employee_number"], "E-REPORT")
        self.assertEqual(forbidden_write.status_code, 403)

    def test_department_and_position_endpoints_are_tenant_scoped_and_role_gated(self):
        department_response = self.client.post(
            "/api/v1/departments/",
            {"name": "Product", "code": "product"},
            format="json",
        )
        self.assertEqual(department_response.status_code, 201)
        position_response = self.client.post(
            "/api/v1/positions/",
            {
                "title": "Product Manager",
                "code": "product-manager",
                "department": department_response.data["id"],
            },
            format="json",
        )
        self.assertEqual(position_response.status_code, 201)

        finance_user, _membership = create_member(
            self.organization,
            "finance-dept@example.test",
            "finance_officer",
        )
        finance_client = authenticated_client(finance_user, self.organization)
        denied = finance_client.post(
            "/api/v1/departments/",
            {"name": "Restricted", "code": "restricted"},
            format="json",
        )
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(finance_client.get("/api/v1/departments/").data["count"], 2)

    def test_employee_create_validates_required_and_related_fields(self):
        invalid = self.client.post(
            "/api/v1/employees/",
            {"employee_number": "E-400", "first_name": "", "last_name": "Invalid"},
            format="json",
        )
        invalid_contact = self.client.post(
            "/api/v1/employees/",
            self.payload(
                employee_number="E-401",
                contacts=[{"kind": "personal_email", "value": "not-an-email"}],
            ),
            format="json",
        )
        self.assertEqual(invalid.status_code, 400)
        self.assertIn("first_name", invalid.data)
        self.assertEqual(invalid_contact.status_code, 400)
        self.assertIn("contacts", invalid_contact.data)

    def test_registration_saves_personal_details_encrypted_and_hides_them_from_basic_roles(self):
        created = self.client.post(
            "/api/v1/employees/",
            self.payload(
                employee_number="E-PERSONAL",
                middle_name="Rae",
                date_of_birth="1994-04-12",
                gender="prefer_not_to_say",
                nationality="Canadian",
                marital_status="single",
                national_identification_number="CA-938475",
                employment_type="part_time",
                work_location="Toronto",
                contacts=[
                    {"kind": "work_email", "value": "avery@northstar.test", "is_primary": True},
                    {"kind": "mobile", "value": "+15555550199", "is_primary": True},
                ],
                addresses=[{
                    "line_1": "12 King Street",
                    "city": "Toronto",
                    "country_code": "CA",
                    "is_primary": True,
                }],
                emergency_contacts=[{
                    "name": "Morgan Stone",
                    "relationship": "Parent",
                    "phone": "+15555550200",
                }],
            ),
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        employee = Employee.objects.get(pk=created.data["id"])
        self.assertEqual(employee.national_identification_number, "CA-938475")
        self.assertEqual(created.data["employee_number"], "E-PERSONAL")

        from django.db import connection

        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT national_identification_number FROM employees_employee WHERE id = %s",
                [employee.pk.hex],
            )
            stored_value = cursor.fetchone()[0]
        self.assertNotIn("CA-938475", stored_value)
        self.assertTrue(stored_value.startswith("fernet$"))

        detail = self.client.get(f"/api/v1/employees/{employee.pk}/")
        self.assertEqual(detail.data["national_identification_number"], "CA-938475")
        self.assertEqual(detail.data["email"], "avery@northstar.test")
        self.assertEqual(detail.data["phone"], "+15555550199")
        self.assertEqual(detail.data["addresses"][0]["city"], "Toronto")

        finance_user, _membership = create_member(
            self.organization,
            "finance-sensitive@example.test",
            "finance_officer",
        )
        finance = authenticated_client(finance_user, self.organization)
        finance_detail = finance.get(f"/api/v1/employees/{employee.pk}/")
        self.assertEqual(finance_detail.status_code, 200)
        self.assertNotIn("national_identification_number", finance_detail.data)
        self.assertIsNone(finance_detail.data["email"])
        self.assertNotIn("addresses", finance_detail.data)

    def test_employee_update_requires_a_reason_and_records_department_history(self):
        employee = create_employee(self.organization, "E-TRANSFER", department=self.department)
        new_department = create_department(self.organization, "Engineering", "engineering")
        url = f"/api/v1/employees/{employee.pk}/"

        missing_reason = self.client.patch(url, {"department": str(new_department.pk)}, format="json")
        updated = self.client.patch(
            url,
            {
                "department": str(new_department.pk),
                "change_reason": "Transferred to the engineering team",
            },
            format="json",
        )

        self.assertEqual(missing_reason.status_code, 400)
        self.assertIn("change_reason", missing_reason.data)
        self.assertEqual(updated.status_code, 200)
        history = EmployeeHistory.objects.filter(employee=employee, event_type="department_change").get()
        self.assertEqual(history.reason, "Transferred to the engineering team")
        self.assertEqual(history.changes["department"]["from"], str(self.department.pk))
        self.assertEqual(history.changes["department"]["to"], str(new_department.pk))

    def test_status_changes_are_dated_reasoned_and_cannot_be_silently_overwritten(self):
        employee = create_employee(self.organization, "E-STATUS")
        profile = f"/api/v1/employees/{employee.pk}/"

        direct_patch = self.client.patch(profile, {"status": "suspended"}, format="json")
        missing_reason = self.client.post(
            f"{profile}status/",
            {"status": "suspended", "effective_date": date.today().isoformat()},
            format="json",
        )
        changed = self.client.post(
            f"{profile}status/",
            {
                "status": "suspended",
                "effective_date": date.today().isoformat(),
                "reason": "Administrative review",
            },
            format="json",
        )

        self.assertEqual(direct_patch.status_code, 400)
        self.assertEqual(missing_reason.status_code, 400)
        self.assertEqual(changed.status_code, 200)
        employee.refresh_from_db()
        self.assertEqual(employee.status, Employee.Status.SUSPENDED)
        event = EmployeeHistory.objects.filter(
            employee=employee,
            event_type="status_change",
        ).order_by("-created_at").first()
        self.assertEqual(event.reason, "Administrative review")
        self.assertEqual(event.changes, {"from": "active", "to": "suspended"})

    def test_directory_filters_employment_type_and_joining_date(self):
        create_employee(self.organization, "E-FILTER-1", hire_date=date(2024, 1, 10))
        second = create_employee(self.organization, "E-FILTER-2", hire_date=date(2025, 1, 10))
        second.employment_type = Employee.EmploymentType.CONTRACTOR
        second.save(update_fields=["employment_type", "updated_at"])

        filtered = self.client.get(
            "/api/v1/employees/?employment_type=contractor&hire_date_from=2025-01-01&ordering=-hire_date"
        )
        invalid_date = self.client.get("/api/v1/employees/?hire_date_to=not-a-date")

        self.assertEqual(filtered.status_code, 200)
        self.assertEqual(filtered.data["count"], 1)
        self.assertEqual(filtered.data["results"][0]["employee_number"], "E-FILTER-2")
        self.assertEqual(invalid_date.status_code, 400)

    def test_contract_creation_overlap_renewal_and_expiry_notifications(self):
        employee = create_employee(self.organization, "E-CONTRACT")
        profile = f"/api/v1/employees/{employee.pk}/"
        start = date.today() - timedelta(days=30)
        first = self.client.post(
            f"{profile}contracts/",
            {
                "contract_type": "fixed_term",
                "status": "active",
                "start_date": start.isoformat(),
                "end_date": (date.today() + timedelta(days=30)).isoformat(),
            },
            format="json",
        )
        overlap = self.client.post(
            f"{profile}contracts/",
            {
                "contract_type": "fixed_term",
                "status": "active",
                "start_date": date.today().isoformat(),
                "end_date": (date.today() + timedelta(days=60)).isoformat(),
            },
            format="json",
        )
        renewed = self.client.post(
            f"{profile}contracts/{first.data['id']}/renew/",
            {
                "contract_type": "fixed_term",
                "start_date": (date.today() + timedelta(days=31)).isoformat(),
                "end_date": (date.today() + timedelta(days=396)).isoformat(),
                "reason": "Annual extension",
            },
            format="json",
        )

        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(overlap.status_code, 400)
        self.assertEqual(renewed.status_code, 201, renewed.data)
        self.assertEqual(str(renewed.data["renewed_from"]), first.data["id"])
        first_contract = EmploymentContract.objects.get(pk=first.data["id"])
        self.assertEqual(first_contract.status, EmploymentContract.Status.COMPLETED)
        self.assertTrue(
            EmployeeHistory.objects.filter(employee=employee, event_type="contract_renewal").exists()
        )

        expiring_contract = EmploymentContract.objects.create(
            organization=self.organization,
            employee=employee,
            contract_type=EmploymentContract.ContractType.TEMPORARY,
            status=EmploymentContract.Status.ACTIVE,
            start_date=date.today(),
            end_date=date.today() + timedelta(days=7),
        )
        call_command("notify_expiring_contracts", stdout=StringIO())
        notification = ContractExpiryNotification.objects.get(contract=expiring_contract, days_before=7)
        notifications = self.client.get("/api/v1/employee-notifications/")
        self.assertEqual(notifications.status_code, 200)
        self.assertTrue(any(item["id"] == str(notification.pk) for item in notifications.data["results"]))
        read = self.client.post(f"/api/v1/employee-notifications/{notification.pk}/read/")
        self.assertEqual(read.status_code, 200)
        self.assertIsNotNone(read.data["read_at"])

    def test_document_upload_download_validation_and_organization_isolation(self):
        employee = create_employee(self.organization, "E-DOCUMENT")
        document_url = f"/api/v1/employees/{employee.pk}/documents/"

        invalid = self.client.post(
            document_url,
            {
                "document_type": "identification",
                "file": SimpleUploadedFile("id.pdf", b"not a pdf", content_type="application/pdf"),
            },
            format="multipart",
        )
        uploaded = self.client.post(
            document_url,
            {
                    "document_type": "appointment_letter",
                    "name": "Appointment.pdf",
                    "file": SimpleUploadedFile(
                        "appointment.pdf",
                        b"%PDF-1.7\nsample document",
                        content_type="application/pdf",
                    ),
            },
            format="multipart",
        )
        foreign_employee = create_employee(self.other_organization, "E-FOREIGN-DOCUMENT")
        foreign = self.client.get(f"/api/v1/employees/{foreign_employee.pk}/documents/")

        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(uploaded.status_code, 201, uploaded.data)
        self.assertIsNotNone(uploaded.data["download_url"])
        self.assertEqual(foreign.status_code, 404)
        document = EmployeeDocument.objects.get(pk=uploaded.data["id"])
        self.assertTrue(document.file.storage.exists(document.file.name))

        download = self.client.get(uploaded.data["download_url"])
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download["Content-Type"], "application/pdf")
        self.assertIn("attachment", download["Content-Disposition"])
        self.assertEqual(b"".join(download.streaming_content), b"%PDF-1.7\nsample document")

        finance_user, _membership = create_member(
            self.organization,
            "finance-docs@example.test",
            "finance_officer",
        )
        finance = authenticated_client(finance_user, self.organization)
        denied = finance.get(document_url)
        self.assertEqual(denied.status_code, 403)

    def test_profile_photo_upload_is_validated_private_and_served_authenticated(self):
        employee = create_employee(self.organization, "E-PHOTO")
        image_buffer = BytesIO()
        Image.new("RGB", (4, 4), color="green").save(image_buffer, format="PNG")
        photo = SimpleUploadedFile("portrait.png", image_buffer.getvalue(), content_type="image/png")
        bad_photo = SimpleUploadedFile("portrait.png", b"\x89PNG\r\n\x1a\nnot-an-image", content_type="image/png")

        rejected = self.client.post(
            f"/api/v1/employees/{employee.pk}/photo/",
            {"file": bad_photo},
            format="multipart",
        )
        uploaded = self.client.post(
            f"/api/v1/employees/{employee.pk}/photo/",
            {"file": photo},
            format="multipart",
        )

        self.assertEqual(rejected.status_code, 400)
        self.assertEqual(uploaded.status_code, 200, uploaded.data)
        self.assertEqual(uploaded.data["profile_photo_url"], f"/api/v1/employees/{employee.pk}/photo/")
        served = self.client.get(uploaded.data["profile_photo_url"])
        self.assertEqual(served.status_code, 200)
        self.assertEqual(served["Content-Type"], "image/png")
        self.assertEqual(served["Cache-Control"], "private, no-store")


class DashboardApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.organization = create_organization("Dashboard Org", "dashboard-org")
        self.hr_user, _membership = create_member(
            self.organization,
            "dashboard-hr@example.test",
            "hr_administrator",
        )
        self.client = authenticated_client(self.hr_user, self.organization)

    def test_dashboard_returns_database_metrics_and_empty_collections(self):
        empty = self.client.get("/api/v1/dashboard/summary/?period=month")
        self.assertEqual(empty.status_code, 200)
        self.assertEqual(
            empty.data["metrics"],
            {
                "totalEmployees": 0,
                "activeEmployees": 0,
                "employeesOnLeave": 0,
                "newHires": 0,
            },
        )
        self.assertEqual(empty.data["workforceTrend"], [])
        self.assertEqual(empty.data["departmentDistribution"], [])
        self.assertEqual(empty.data["recentHires"], [])

        department = create_department(self.organization, "Engineering", "engineering")
        active = create_employee(
            self.organization,
            "D-001",
            department=department,
            hire_date=date.today(),
        )
        create_employee(
            self.organization,
            "D-002",
            department=department,
            status=Employee.Status.ON_LEAVE,
            hire_date=date.today(),
        )
        create_employee(
            self.organization,
            "D-003",
            status=Employee.Status.TERMINATED,
            hire_date=date.today() - timedelta(days=200),
        )

        from apps.employees.models import EmploymentContract

        EmploymentContract.objects.create(
            organization=self.organization,
            employee=active,
            contract_type=EmploymentContract.ContractType.PERMANENT,
            status=EmploymentContract.Status.ACTIVE,
            start_date=date.today() - timedelta(days=60),
        )
        populated = self.client.get("/api/v1/dashboard/summary/?period=quarter")

        self.assertEqual(
            populated.data["metrics"],
            {
                "totalEmployees": 3,
                "activeEmployees": 1,
                "employeesOnLeave": 1,
                "newHires": 2,
            },
        )
        self.assertEqual(populated.data["departmentDistribution"][0]["name"], "Engineering")
        self.assertEqual(populated.data["departmentDistribution"][0]["employeeCount"], 2)
        self.assertEqual(len(populated.data["recentHires"]), 2)
        self.assertTrue(any(point["headcount"] == 1 for point in populated.data["workforceTrend"]))

    def test_dashboard_rejects_invalid_period_and_is_tenant_scoped(self):
        create_employee(self.organization, "D-010")
        other = create_organization("Different", "different-org")
        create_employee(other, "D-011")

        invalid = self.client.get("/api/v1/dashboard/summary/?period=year")
        response = self.client.get("/api/v1/dashboard/summary/?period=week")

        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(response.data["metrics"]["totalEmployees"], 1)

    def test_employee_role_dashboard_hides_recent_hire_names(self):
        user, _membership = create_member(
            self.organization,
            "employee-dashboard@example.test",
            "employee",
        )
        create_employee(self.organization, "D-020", hire_date=date.today())
        client = authenticated_client(user, self.organization)
        response = client.get("/api/v1/dashboard/summary/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["recentHires"], [])

    def test_custom_role_without_dashboard_permission_is_denied(self):
        user = CustomUser.objects.create_user(
            email="restricted@example.test",
            password="T3st-Password-Only-For-Suites!",
            first_name="Restricted",
            last_name="User",
        )
        membership = Membership.objects.create(organization=self.organization, user=user)
        role = Role.objects.create(
            organization=self.organization,
            code="restricted-dashboard-reader",
            name="Restricted dashboard reader",
            is_system=False,
        )
        MembershipRole.objects.create(
            organization=self.organization,
            membership=membership,
            role=role,
        )
        client = authenticated_client(user, self.organization)

        response = client.get("/api/v1/dashboard/summary/")

        self.assertEqual(response.status_code, 403)
