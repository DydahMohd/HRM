from datetime import date

from django.core.cache import cache
from django.test import TestCase

from apps.core.test_utils import (
    authenticated_client,
    create_employee,
    create_member,
    create_organization,
)
from apps.departments.models import Branch, Department, JobGrade, Position
from apps.employees.models import Employee, EmployeeHistory


class OrganizationManagementApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.organization = create_organization()
        self.other_organization = create_organization("Other Org", "other-org")
        self.admin, _membership = create_member(
            self.organization,
            "org-admin@example.test",
            "hr_administrator",
        )
        self.client = authenticated_client(self.admin, self.organization)
        self.other_admin, _membership = create_member(
            self.other_organization,
            "other-admin@example.test",
            "hr_administrator",
        )
        self.foreign_client = authenticated_client(self.other_admin, self.other_organization)

    def test_organization_profile_update_is_tenant_scoped(self):
        response = self.client.patch(
            "/api/v1/organization/",
            {
                "name": "Northstar Group",
                "registration_number": "REG-144",
                "tax_identification_number": "TIN-492",
                "currency": "eur",
                "timezone": "Europe/Paris",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["name"], "Northstar Group")
        self.assertEqual(response.data["currency"], "EUR")
        self.assertEqual(response.data["timezone"], "Europe/Paris")
        self.assertEqual(self.foreign_client.get("/api/v1/organization/").data["name"], "Other Org")
        self.assertNotEqual(response.data["id"], self.foreign_client.get("/api/v1/organization/").data["id"])

    def test_department_position_and_branch_relationships(self):
        employee = create_employee(self.organization, "E-ORG-1")
        department_response = self.client.post(
            "/api/v1/departments/",
            {"name": "Engineering", "code": "engineering", "manager": str(employee.pk)},
            format="json",
        )
        self.assertEqual(department_response.status_code, 201, department_response.data)
        department_id = department_response.data["id"]
        self.assertEqual(department_response.data["manager_name"], "Sample E-ORG-1")
        self.assertEqual(department_response.data["employee_count"], 0)
        department_update = self.client.patch(
            f"/api/v1/departments/{department_id}/",
            {"description": "Product engineering"},
            format="json",
        )
        self.assertEqual(department_update.status_code, 200, department_update.data)
        self.assertEqual(department_update.data["description"], "Product engineering")

        child = self.client.post(
            "/api/v1/departments/",
            {"name": "Platform", "code": "platform", "parent": department_id},
            format="json",
        )
        self.assertEqual(child.status_code, 201, child.data)
        circular_department = self.client.patch(
            f"/api/v1/departments/{department_id}/",
            {"parent": child.data["id"]},
            format="json",
        )
        self.assertEqual(circular_department.status_code, 400)

        grade = self.client.post(
            "/api/v1/job-grades/",
            {
                "code": "g5",
                "name": "Grade 5",
                "minimum_salary": "50000.00",
                "maximum_salary": "80000.00",
            },
            format="json",
        )
        self.assertEqual(grade.status_code, 201, grade.data)
        position = self.client.post(
            "/api/v1/positions/",
            {
                "title": "Engineer",
                "code": "engineer",
                "department": department_id,
                "grade": grade.data["id"],
                "required_qualifications": "Relevant degree",
                "responsibilities": "Build and maintain services",
            },
            format="json",
        )
        self.assertEqual(position.status_code, 201, position.data)

        branch = self.client.post(
            "/api/v1/branches/",
            {"name": "Central", "code": "central", "manager": str(employee.pk)},
            format="json",
        )
        self.assertEqual(branch.status_code, 201, branch.data)
        branch_update = self.client.patch(
            f"/api/v1/branches/{branch.data['id']}/",
            {"status": "inactive"},
            format="json",
        )
        self.assertEqual(branch_update.status_code, 200, branch_update.data)
        self.assertEqual(branch_update.data["status"], "inactive")
        location = self.client.post(
            "/api/v1/work-locations/",
            {
                "name": "Central office",
                "kind": "branch",
                "branch": branch.data["id"],
                "address": "1 Main Street",
            },
            format="json",
        )
        self.assertEqual(location.status_code, 201, location.data)
        self.assertEqual(Branch.objects.get(pk=branch.data["id"]).organization_id, self.organization.pk)

        hr_officer, _membership = create_member(
            self.organization,
            "officer@example.test",
            "hr_officer",
        )
        officer_client = authenticated_client(hr_officer, self.organization)
        hidden_grade = officer_client.get(f"/api/v1/job-grades/{grade.data['id']}/")
        self.assertEqual(hidden_grade.status_code, 200)
        self.assertNotIn("minimum_salary", hidden_grade.data)
        self.assertNotIn("maximum_salary", hidden_grade.data)
        salary_write = officer_client.patch(
            f"/api/v1/job-grades/{grade.data['id']}/",
            {"minimum_salary": "55000.00"},
            format="json",
        )
        self.assertEqual(salary_write.status_code, 400)
        hidden_profile = officer_client.get("/api/v1/organization/")
        self.assertEqual(hidden_profile.status_code, 200)
        self.assertNotIn("tax_identification_number", hidden_profile.data)
        self.assertNotIn("registration_number", hidden_profile.data)
        manager_user, _membership = create_member(
            self.organization,
            "manager@example.test",
            "department_manager",
        )
        manager_client = authenticated_client(manager_user, self.organization)
        denied_update = manager_client.post(
            "/api/v1/departments/",
            {"name": "Unauthorized", "code": "unauthorized"},
            format="json",
        )
        self.assertEqual(denied_update.status_code, 403)
        denied_profile_edit = officer_client.patch(
            "/api/v1/organization/",
            {"name": "Not authorized"},
            format="json",
        )
        self.assertEqual(denied_profile_edit.status_code, 403)

    def test_position_reporting_cycle_is_rejected(self):
        first = self.client.post(
            "/api/v1/positions/",
            {"title": "Lead", "code": "lead"},
            format="json",
        )
        second = self.client.post(
            "/api/v1/positions/",
            {"title": "Associate", "code": "associate", "reporting_position": first.data["id"]},
            format="json",
        )
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(second.status_code, 201, second.data)

        cycle = self.client.patch(
            f"/api/v1/positions/{first.data['id']}/",
            {"reporting_position": second.data["id"]},
            format="json",
        )
        self.assertEqual(cycle.status_code, 400)
        self.assertIn("reporting_position", cycle.data)

    def test_employee_transfers_are_historic_and_reporting_cycles_are_rejected(self):
        department = self.client.post(
            "/api/v1/departments/",
            {"name": "Operations", "code": "operations"},
            format="json",
        )
        branch_one = self.client.post(
            "/api/v1/branches/",
            {"name": "East", "code": "east"},
            format="json",
        )
        branch_two = self.client.post(
            "/api/v1/branches/",
            {"name": "West", "code": "west"},
            format="json",
        )
        self.assertEqual(department.status_code, 201)
        self.assertEqual(branch_one.status_code, 201)
        self.assertEqual(branch_two.status_code, 201)

        first = self.client.post(
            "/api/v1/employees/",
            {
                "employee_number": "E-301",
                "first_name": "Avery",
                "last_name": "One",
                "hire_date": date.today().isoformat(),
                "department": department.data["id"],
                "branch": branch_one.data["id"],
            },
            format="json",
        )
        second = self.client.post(
            "/api/v1/employees/",
            {
                "employee_number": "E-302",
                "first_name": "Blake",
                "last_name": "Two",
                "hire_date": date.today().isoformat(),
                "manager": first.data["id"],
            },
            format="json",
        )
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(second.status_code, 201, second.data)

        cycle = self.client.patch(
            f"/api/v1/employees/{first.data['id']}/",
            {"manager": second.data["id"], "change_reason": "Reporting update"},
            format="json",
        )
        self.assertEqual(cycle.status_code, 400)
        self.assertIn("manager", cycle.data)

        transfer = self.client.patch(
            f"/api/v1/employees/{second.data['id']}/",
            {
                "department": department.data["id"],
                "branch": branch_two.data["id"],
                "manager": first.data["id"],
                "change_reason": "Regional team transfer",
            },
            format="json",
        )
        self.assertEqual(transfer.status_code, 200, transfer.data)
        history = self.client.get(f"/api/v1/employees/{second.data['id']}/history/")
        self.assertEqual(history.status_code, 200)
        self.assertTrue(
            any(
                item["event_type"] == EmployeeHistory.EventType.EMPLOYMENT_CHANGE
                and "branch" in item["changes"]
                for item in history.data
            )
        )
        self.assertEqual(str(Employee.objects.get(pk=second.data["id"]).branch_id), branch_two.data["id"])

    def test_department_api_and_chart_do_not_cross_organization_boundaries(self):
        own = self.client.post(
            "/api/v1/departments/",
            {"name": "Private Team", "code": "private-team"},
            format="json",
        )
        foreign = self.foreign_client.post(
            "/api/v1/departments/",
            {"name": "Foreign Team", "code": "foreign-team"},
            format="json",
        )
        self.assertEqual(own.status_code, 201)
        self.assertEqual(foreign.status_code, 201)

        listing = self.client.get("/api/v1/departments/")
        chart = self.client.get("/api/v1/organization-chart/")
        foreign_detail = self.client.get(f"/api/v1/departments/{foreign.data['id']}/")
        self.assertEqual(listing.data["count"], 1)
        self.assertEqual(chart.status_code, 200)
        self.assertEqual([row["id"] for row in chart.data["departments"]], [own.data["id"]])
        self.assertEqual(foreign_detail.status_code, 404)
