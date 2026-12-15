from django.test import TestCase

from apps.core.test_utils import authenticated_client, create_department, create_employee, create_member, create_organization
from apps.ess.models import ProfileChangeRequest


class ESSTests(TestCase):
    def setUp(self):
        self.org = create_organization("ESS Org", "ess-org")
        self.hr_user, _ = create_member(self.org, "ess-hr@example.test", "hr_administrator")
        self.employee_user, _ = create_member(self.org, "ess-employee@example.test", "employee")
        self.other_user, _ = create_member(self.org, "ess-other@example.test", "employee")
        self.hr = authenticated_client(self.hr_user, self.org)
        self.client = authenticated_client(self.employee_user, self.org)
        self.other = authenticated_client(self.other_user, self.org)
        department = create_department(self.org, "Operations", "ess-operations")
        self.employee = create_employee(self.org, "ESS-01", user=self.employee_user, department=department)
        self.other_employee = create_employee(self.org, "ESS-02", user=self.other_user, department=department)

    def test_dashboard_and_profile_only_expose_authenticated_employee(self):
        profile = self.client.get("/api/v1/ess/profile/")
        self.assertEqual(profile.status_code, 200)
        self.assertEqual(profile.data["employee_number"], "ESS-01")
        self.assertNotIn("salary", profile.data)
        dashboard = self.client.get("/api/v1/ess/dashboard/")
        self.assertEqual(dashboard.status_code, 200)
        self.assertEqual(dashboard.data["employee"]["employee_number"], "ESS-01")
        self.assertIsNone(dashboard.data["latest_payroll"])

    def test_profile_change_requires_review_and_applies_approved_value(self):
        response = self.client.post("/api/v1/ess/profile-change-requests/", {"proposed_changes": {"preferred_name": "Sam"}}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        request_id = response.data["id"]
        submitted = self.client.post(f"/api/v1/ess/profile-change-requests/{request_id}/submit/", {}, format="json")
        self.assertEqual(submitted.status_code, 200, submitted.data)
        self.employee.refresh_from_db()
        self.assertEqual(self.employee.preferred_name, "")
        decision = self.hr.post(f"/api/v1/ess/profile-change-requests/{request_id}/review/", {"decision": "approved", "comment": "Verified against employee record."}, format="json")
        self.assertEqual(decision.status_code, 200, decision.data)
        self.employee.refresh_from_db()
        self.assertEqual(self.employee.preferred_name, "Sam")

    def test_owner_scope_prevents_other_employee_request_access(self):
        response = self.client.post("/api/v1/ess/profile-change-requests/", {"proposed_changes": {"preferred_name": "Sam"}}, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.other.get(f"/api/v1/ess/profile-change-requests/{response.data['id']}/").status_code, 404)
        self.assertEqual(self.other.get("/api/v1/ess/payroll/").status_code, 200)
        self.assertEqual(self.other.get("/api/v1/ess/payroll/").data["results"], [])

    def test_suspended_or_terminated_employee_cannot_use_ess(self):
        self.employee.status = "suspended"
        self.employee.save(update_fields=["status", "updated_at"])
        self.assertEqual(self.client.get("/api/v1/ess/profile/").status_code, 403)
        self.employee.status = "terminated"
        self.employee.save(update_fields=["status", "updated_at"])
        self.assertEqual(self.client.get("/api/v1/ess/dashboard/").status_code, 403)

    def test_general_and_document_requests_are_tracked_and_audited(self):
        document = self.client.post("/api/v1/ess/document-requests/", {"document_type": "employment_confirmation", "details": "For a visa application."}, format="json")
        self.assertEqual(document.status_code, 201, document.data)
        self.assertTrue(document.data["request_number"].startswith("DOC-"))
        self.assertEqual(self.hr.get("/api/v1/ess/document-requests/").status_code, 200)
        general = self.client.post("/api/v1/ess/general-requests/", {"subject": "Update contact", "description": "Please help update my contact information."}, format="json")
        self.assertEqual(general.status_code, 201, general.data)
        combined = self.client.get("/api/v1/ess/requests/")
        self.assertEqual(len(combined.data["document_requests"]), 1)
        self.assertEqual(len(combined.data["general_requests"]), 1)

    def test_announcements_are_published_and_acknowledgements_are_scoped(self):
        draft = self.hr.post("/api/v1/ess/announcements/", {"title": "Holiday", "body": "Office closes Friday.", "requires_acknowledgement": True}, format="json")
        self.assertEqual(draft.status_code, 201, draft.data)
        self.assertEqual(self.client.get("/api/v1/ess/announcements/").data["count"], 0)
        live = self.hr.post(f"/api/v1/ess/announcements/{draft.data['id']}/publish/", {}, format="json")
        self.assertEqual(live.status_code, 200, live.data)
        item = self.client.get("/api/v1/ess/announcements/").data["results"][0]
        self.assertFalse(item["acknowledged"])
        ack = self.client.post(f"/api/v1/ess/announcements/{item['id']}/acknowledge/", {}, format="json")
        self.assertEqual(ack.status_code, 200)
        self.assertEqual(self.other.get("/api/v1/ess/announcements/").data["count"], 1)

    def test_module_summaries_load_and_stay_scoped_to_linked_employee(self):
        for path in (
            "/api/v1/ess/attendance/",
            "/api/v1/ess/payroll/",
            "/api/v1/ess/performance/",
            "/api/v1/ess/training/",
            "/api/v1/ess/notifications/",
        ):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, f"{path}: {response.data}")
        self.assertNotIn("employee", self.client.get("/api/v1/ess/performance/").data)

    def test_document_issue_requires_hr_approval_and_existing_private_document(self):
        created = self.client.post("/api/v1/ess/document-requests/", {"document_type": "introduction", "details": "Visitor access"}, format="json")
        self.assertEqual(created.status_code, 201)
        request_id = created.data["id"]
        premature = self.hr.post(f"/api/v1/ess/document-requests/{request_id}/review/", {"decision": "issued", "comment": "Issued"}, format="json")
        self.assertEqual(premature.status_code, 400)
        approved = self.hr.post(f"/api/v1/ess/document-requests/{request_id}/review/", {"decision": "approved", "comment": "Approved"}, format="json")
        self.assertEqual(approved.status_code, 200)
        no_document = self.hr.post(f"/api/v1/ess/document-requests/{request_id}/review/", {"decision": "issued", "comment": "Issued"}, format="json")
        self.assertEqual(no_document.status_code, 400)
