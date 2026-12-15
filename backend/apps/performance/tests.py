from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from apps.core.test_utils import (
    authenticated_client,
    create_department,
    create_employee,
    create_member,
    create_organization,
)
from apps.performance.models import (
    Assessment,
    AssessmentRevision,
    Competency,
    CompetencyAssessment,
    CompetencyMapping,
    Feedback,
    KPI,
    Objective,
    PerformanceEvidence,
    PerformanceEvidencePolicy,
    PerformanceImprovementPlan,
    PerformanceNotification,
    PerformanceCycle,
    PerformanceReminderPolicy,
    PerformanceWorkflowStage,
    PIPHistory,
)
from apps.performance.services import process_performance_evidence_retention, run_performance_notifications


class PerformanceApiTests(TestCase):
    def setUp(self):
        self.org = create_organization("Performance Co", "performance-co")
        self.other_org = create_organization("Other Performance Co", "other-performance-co")
        self.hr_user, _ = create_member(self.org, "performance-hr@example.test", "hr_administrator")
        self.hr = authenticated_client(self.hr_user, self.org)
        self.manager_user, _ = create_member(self.org, "performance-manager@example.test", "department_manager")
        self.manager = authenticated_client(self.manager_user, self.org)
        self.employee_user, _ = create_member(self.org, "performance-employee@example.test", "employee")
        self.employee_client = authenticated_client(self.employee_user, self.org)
        self.peer_user, _ = create_member(self.org, "performance-peer@example.test", "employee")
        self.peer = authenticated_client(self.peer_user, self.org)
        department = create_department(self.org, "Performance", "performance")
        self.manager_employee = create_employee(self.org, "PM-001", department=department, user=self.manager_user)
        department.manager = self.manager_employee
        department.save(update_fields=["manager", "updated_at"])
        self.employee = create_employee(
            self.org, "PM-002", department=department, user=self.employee_user, manager=self.manager_employee
        )
        self.peer_employee = create_employee(self.org, "PM-003", department=department, user=self.peer_user)
        self.other_employee = create_employee(self.other_org, "PM-OTHER", user=None)
        response = self.hr.post(
            "/api/v1/performance/cycles/",
            {"name": "Annual 2026", "starts_on": date.today().isoformat(),
             "ends_on": (date.today() + timedelta(days=30)).isoformat(), "minimum_360_responses": 2},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.cycle_id = response.data["id"]

    def test_scoped_objectives_kpi_formula_and_cross_tenant_rejection(self):
        other_cycle = self.hr.post(
            "/api/v1/performance/cycles/",
            {"name": "Other Cycle", "starts_on": date.today().isoformat(),
             "ends_on": (date.today() + timedelta(days=3)).isoformat()},
            format="json",
        )
        self.assertEqual(other_cycle.status_code, 201)
        bad = self.hr.post(
            "/api/v1/performance/objectives/",
            {"cycle": self.cycle_id, "employee": str(self.other_employee.pk), "title": "Cross-tenant"},
            format="json",
        )
        self.assertEqual(bad.status_code, 400, bad.data)
        created = self.hr.post(
            "/api/v1/performance/objectives/",
            {"cycle": self.cycle_id, "employee": str(self.employee.pk), "title": "Deliver project", "weight": "70"},
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        objective_id = created.data["id"]
        child = self.hr.post(
            "/api/v1/performance/objectives/",
            {"cycle": self.cycle_id, "employee": str(self.employee.pk), "parent": objective_id, "title": "Milestone"},
            format="json",
        )
        self.assertEqual(child.status_code, 201, child.data)
        cross_owner = self.hr.post(
            "/api/v1/performance/objectives/",
            {"cycle": self.cycle_id, "employee": str(self.peer_employee.pk), "parent": objective_id, "title": "Invalid child"},
            format="json",
        )
        self.assertEqual(cross_owner.status_code, 400, cross_owner.data)
        kpi = self.hr.post(
            "/api/v1/performance/kpis/",
            {"objective": objective_id, "name": "Tasks delivered", "target": "20", "actual": "15"},
            format="json",
        )
        self.assertEqual(kpi.status_code, 201, kpi.data)
        self.assertEqual(Decimal(kpi.data["achievement"]), Decimal("75.00"))
        self.assertIn("actual / target", kpi.data["formula"])
        self.assertIn("divided by target", kpi.data["formula_explanation"])
        zero_target = self.hr.post(
            "/api/v1/performance/kpis/",
            {"objective": objective_id, "name": "Invalid target", "target": "0"},
            format="json",
        )
        self.assertEqual(zero_target.status_code, 400)
        manager_list = self.manager.get("/api/v1/performance/objectives/")
        self.assertEqual(manager_list.data["count"], 2)

    def test_custom_rating_scale_enforces_minimum_and_anonymity_floor(self):
        invalid_cycle = self.hr.post(
            "/api/v1/performance/cycles/",
            {"name": "Unsafe threshold", "starts_on": date.today().isoformat(),
             "ends_on": (date.today() + timedelta(days=5)).isoformat(), "minimum_360_responses": 1},
            format="json",
        )
        self.assertEqual(invalid_cycle.status_code, 400)
        scale = self.hr.post(
            "/api/v1/performance/rating-scales/",
            {"name": "Three-point scale", "minimum": "1", "maximum": "3",
             "levels": [{"value": 1, "label": "Needs improvement"}, {"value": 3, "label": "Exceeds"}]},
            format="json",
        )
        self.assertEqual(scale.status_code, 201, scale.data)
        bad_levels = self.hr.post(
            "/api/v1/performance/rating-scales/",
            {"name": "Invalid scale", "minimum": "1", "maximum": "3",
             "levels": [{"value": 4, "label": "Out of range"}]},
            format="json",
        )
        self.assertEqual(bad_levels.status_code, 400)
        invalid_assessment = self.employee_client.post(
            "/api/v1/performance/assessments/",
            {"cycle": self.cycle_id, "employee": str(self.employee.pk), "self_rating": "4"},
            format="json",
        )
        self.assertEqual(invalid_assessment.status_code, 400)

    def test_self_assessment_revision_and_manager_review_workflow(self):
        created = self.employee_client.post(
            "/api/v1/performance/assessments/",
            {"cycle": self.cycle_id, "employee": str(self.employee.pk),
             "self_rating": "4", "manager_rating": "5", "status": "completed"},
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data["status"], Assessment.Status.DRAFT)
        self.assertIsNone(created.data["manager_rating"])
        assessment_id = created.data["id"]
        submitted = self.employee_client.post(
            f"/api/v1/performance/assessments/{assessment_id}/submit-self/",
            {"self_rating": "4", "self_assessment": "Delivered agreed outcomes."},
            format="json",
        )
        self.assertEqual(submitted.status_code, 200, submitted.data)
        revised = self.manager.post(
            f"/api/v1/performance/assessments/{assessment_id}/request-revision/",
            {"reason": "Add evidence."}, format="json",
        )
        self.assertEqual(revised.status_code, 200, revised.data)
        self.assertEqual(AssessmentRevision.objects.filter(assessment_id=assessment_id).count(), 1)
        resubmitted = self.employee_client.post(
            f"/api/v1/performance/assessments/{assessment_id}/submit-self/",
            {"self_rating": "4.5", "self_assessment": "Added evidence."},
            format="json",
        )
        self.assertEqual(resubmitted.status_code, 200, resubmitted.data)
        reviewed = self.manager.post(
            f"/api/v1/performance/assessments/{assessment_id}/manager-review/",
            {"manager_rating": "4", "manager_review": "Good progress."},
            format="json",
        )
        self.assertEqual(reviewed.status_code, 200, reviewed.data)
        self.assertEqual(reviewed.data["status"], Assessment.Status.COMPLETED)
        self.assertEqual(Decimal(reviewed.data["overall_rating"]), Decimal("4.20"))
        self.assertEqual(self.hr.get("/api/v1/performance/assessments/").data["count"], 1)
        self.assertEqual(PerformanceNotification.objects.filter(user=self.employee_user).count(), 1)
        denied = self.peer.post(
            f"/api/v1/performance/assessments/{assessment_id}/manager-review/",
            {"manager_rating": "4"}, format="json",
        )
        self.assertEqual(denied.status_code, 404)

    def test_assessment_creation_is_draft_only_and_self_assessment_is_idempotent(self):
        malicious = self.employee_client.post(
            "/api/v1/performance/assessments/",
            {"cycle": self.cycle_id, "employee": str(self.employee.pk), "self_rating": "4",
             "manager_rating": "5", "manager_review": "Forged", "status": "completed"},
            format="json",
        )
        self.assertEqual(malicious.status_code, 201, malicious.data)
        self.assertEqual(malicious.data["status"], Assessment.Status.DRAFT)
        self.assertIsNone(malicious.data["manager_rating"])
        self.assertEqual(malicious.data["manager_review"], "")
        self.assertEqual(
            self.employee_client.patch(
                f"/api/v1/performance/assessments/{malicious.data['id']}/",
                {"status": "completed"}, format="json",
            ).status_code,
            405,
        )
        self.hr.post(f"/api/v1/performance/cycles/{self.cycle_id}/activate/", {}, format="json")
        first = self.employee_client.post(
            "/api/v1/performance/assessments/create-self/",
            {"cycle": self.cycle_id}, format="json",
        )
        second = self.employee_client.post(
            "/api/v1/performance/assessments/create-self/",
            {"cycle": self.cycle_id}, format="json",
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(
            Assessment.objects.filter(cycle_id=self.cycle_id, employee=self.employee).count(),
            1,
        )

    def test_cascading_department_objective_and_configurable_kpi_formulas(self):
        organization_objective = self.hr.post(
            "/api/v1/performance/objectives/",
            {"cycle": self.cycle_id, "objective_type": "organization", "title": "Improve service"},
            format="json",
        )
        self.assertEqual(organization_objective.status_code, 201, organization_objective.data)
        department_objective = self.hr.post(
            "/api/v1/performance/objectives/",
            {"cycle": self.cycle_id, "objective_type": "department",
             "department": str(self.employee.department_id), "parent": organization_objective.data["id"],
             "title": "Improve engineering response"},
            format="json",
        )
        self.assertEqual(department_objective.status_code, 201, department_objective.data)
        manager_objectives = self.manager.get("/api/v1/performance/objectives/")
        self.assertEqual(manager_objectives.data["count"], 1)

        objective = self.hr.post(
            "/api/v1/performance/objectives/",
            {"cycle": self.cycle_id, "employee": str(self.employee.pk), "title": "Delivery"},
            format="json",
        )
        self.assertEqual(objective.status_code, 201)
        lower = self.hr.post(
            "/api/v1/performance/kpis/",
            {"objective": objective.data["id"], "name": "Defect rate", "target": "10",
             "actual": "5", "calculation_method": "lower_is_better"},
            format="json",
        )
        self.assertEqual(lower.status_code, 201, lower.data)
        self.assertEqual(Decimal(lower.data["achievement"]), Decimal("100.00"))
        in_range = self.hr.post(
            "/api/v1/performance/kpis/",
            {"objective": objective.data["id"], "name": "Response time", "target": "5",
             "target_max": "10", "actual": "7", "calculation_method": "target_range"},
            format="json",
        )
        self.assertEqual(in_range.status_code, 201, in_range.data)
        self.assertEqual(Decimal(in_range.data["achievement"]), Decimal("100.00"))
        manual = self.hr.post(
            "/api/v1/performance/kpis/",
            {"objective": objective.data["id"], "name": "Leadership", "target": "1",
             "manual_score": "85", "calculation_method": "manual"},
            format="json",
        )
        self.assertEqual(manual.status_code, 201, manual.data)
        self.assertEqual(Decimal(manual.data["achievement"]), Decimal("85.00"))

    def test_super_administrator_has_no_implicit_performance_access(self):
        admin_user, _membership = create_member(self.org, "system-admin@example.test", "super_administrator")
        admin = authenticated_client(admin_user, self.org)
        self.assertEqual(admin.get("/api/v1/performance/dashboard/").status_code, 403)

    def test_360_anonymity_threshold_and_pip_approval_history(self):
        first = self.manager.post(
            "/api/v1/performance/feedback/",
            {"cycle": self.cycle_id, "recipient": str(self.employee.pk), "kind": "manager",
             "message": "Strong collaboration.", "anonymous": True},
            format="json",
        )
        self.assertEqual(first.status_code, 201, first.data)
        hidden_rows = self.manager.get("/api/v1/performance/feedback/")
        self.assertEqual(hidden_rows.data["count"], 0)
        too_early = self.manager.get(
            f"/api/v1/performance/feedback/360-summary/?employee={self.employee.pk}&cycle={self.cycle_id}"
        )
        self.assertFalse(too_early.data["published"])
        self.assertNotIn("response_count", too_early.data)
        second = self.peer.post(
            "/api/v1/performance/feedback/",
            {"cycle": self.cycle_id, "recipient": str(self.employee.pk), "kind": "peer",
             "message": "Helpful teammate.", "anonymous": True},
            format="json",
        )
        self.assertEqual(second.status_code, 201, second.data)
        duplicate = self.peer.post(
            "/api/v1/performance/feedback/",
            {"cycle": self.cycle_id, "recipient": str(self.employee.pk), "kind": "peer",
             "message": "Duplicate.", "anonymous": True},
            format="json",
        )
        self.assertEqual(duplicate.status_code, 400)
        published = self.manager.get(
            f"/api/v1/performance/feedback/360-summary/?employee={self.employee.pk}&cycle={self.cycle_id}"
        )
        self.assertTrue(published.data["published"])
        self.assertIsNone(published.data["feedback"][0]["author"])
        self.assertNotIn("created_at", published.data["feedback"][0])
        self.assertEqual(PerformanceNotification.objects.filter(user=self.employee_user, category="feedback_ready").count(), 1)

        plan = self.hr.post(
            "/api/v1/performance/pips/",
            {"employee": str(self.employee.pk), "cycle": self.cycle_id, "title": "Delivery support",
             "goals": ["Weekly planning"], "starts_on": date.today().isoformat(),
             "ends_on": (date.today() + timedelta(days=30)).isoformat()},
            format="json",
        )
        self.assertEqual(plan.status_code, 201, plan.data)
        submitted = self.hr.post(f"/api/v1/performance/pips/{plan.data['id']}/submit/", {"note": "The improvement plan is ready for review."}, format="json")
        self.assertEqual(submitted.status_code, 200, submitted.data)
        approved = self.hr.post(f"/api/v1/performance/pips/{plan.data['id']}/approve/", {"note": "Reviewed and approved with documented support."}, format="json")
        self.assertEqual(approved.status_code, 200, approved.data)
        self.assertEqual(approved.data["status"], PerformanceImprovementPlan.Status.ACTIVE)
        self.assertEqual(PIPHistory.objects.filter(plan_id=plan.data["id"]).count(), 2)
        reviewed = self.hr.post(
            f"/api/v1/performance/pips/{plan.data['id']}/update-status/",
            {"status": "under_review", "note": "The scheduled review is complete."},
            format="json",
        )
        self.assertEqual(reviewed.status_code, 200, reviewed.data)
        self.assertEqual(reviewed.data["status"], PerformanceImprovementPlan.Status.UNDER_REVIEW)
        self.assertEqual(PIPHistory.objects.filter(plan_id=plan.data["id"]).count(), 3)

    def test_private_evidence_validation_and_tenant_scoped_delivery(self):
        uploaded = SimpleUploadedFile("evidence.pdf", b"%PDF-1.4\nproof\n%%EOF", content_type="application/pdf")
        with patch("apps.performance.models.private_employee_storage._save", side_effect=lambda name, content: name):
            valid = self.employee_client.post(
                "/api/v1/performance/evidence/",
                {"employee": str(self.employee.pk), "cycle": self.cycle_id, "caption": "Outcome", "file": uploaded},
                format="multipart",
            )
        self.assertEqual(valid.status_code, 201, valid.data)
        self.assertEqual(PerformanceEvidence.objects.count(), 1)
        self.assertNotIn("file", valid.data)
        self.assertIn("/download/", valid.data["download_url"])
        self.assertEqual(valid.data["employee_name"], str(self.employee))
        self.assertEqual(valid.data["cycle_name"], "Annual 2026")
        forbidden_download = self.peer.get(
            f"/api/v1/performance/evidence/{valid.data['id']}/download/"
        )
        self.assertEqual(forbidden_download.status_code, 404)
        invalid = self.employee_client.post(
            "/api/v1/performance/evidence/",
            {"employee": str(self.employee.pk), "cycle": self.cycle_id,
             "file": SimpleUploadedFile("evidence.txt", b"not a supported document")},
            format="multipart",
        )
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(self.peer.get("/api/v1/performance/evidence/").data["count"], 0)

    def test_dashboard_and_audited_csv_report(self):
        response = self.hr.post(
            "/api/v1/performance/assessments/",
            {"cycle": self.cycle_id, "employee": str(self.employee.pk)},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        dashboard = self.manager.get("/api/v1/performance/dashboard/")
        self.assertEqual(dashboard.status_code, 200)
        filtered_dashboard = self.manager.get(
            f"/api/v1/performance/dashboard/?status=completed&cycle={self.cycle_id}"
        )
        self.assertEqual(filtered_dashboard.status_code, 200)
        self.assertEqual(filtered_dashboard.data["assessments"], 0)
        report = self.manager.get("/api/v1/performance/reports/")
        self.assertEqual(report.status_code, 200)
        self.assertIn("text/csv", report["Content-Type"])
        self.assertIn("PM-002", report.content.decode())

    def test_configured_approval_workflow_sequential_authorized_and_idempotent(self):
        stages = [
            {"sequence": 1, "name": "Self assessment", "stage_type": "self_assessment"},
            {"sequence": 2, "name": "Line manager", "stage_type": "line_manager"},
            {"sequence": 3, "name": "HR approval", "stage_type": "hr_review", "reviewer_role_code": "hr_administrator"},
        ]
        for stage in stages:
            response = self.hr.post(
                "/api/v1/performance/approval-stages/",
                {"cycle": self.cycle_id, "enabled": True, **stage}, format="json",
            )
            self.assertEqual(response.status_code, 201, response.data)
        activated = self.hr.post(f"/api/v1/performance/cycles/{self.cycle_id}/activate/", {}, format="json")
        self.assertEqual(activated.status_code, 200, activated.data)
        assessment = Assessment.objects.get(cycle_id=self.cycle_id, employee=self.employee)
        self.assertEqual(assessment.current_stage.sequence, 1)
        skipped_self = self.employee_client.post(
            f"/api/v1/performance/assessments/{assessment.pk}/stage-decision/",
            {"decision": "approved", "comment": "Attempt to skip self submission."}, format="json",
        )
        self.assertEqual(skipped_self.status_code, 400)
        submitted = self.employee_client.post(
            f"/api/v1/performance/assessments/{assessment.pk}/submit-self/",
            {"self_rating": "4", "self_assessment": "Completed planned work."}, format="json",
        )
        self.assertEqual(submitted.status_code, 200, submitted.data)
        assessment.refresh_from_db()
        self.assertEqual(assessment.current_stage.sequence, 2)
        skipped = self.hr.post(
            f"/api/v1/performance/assessments/{assessment.pk}/stage-decision/",
            {"decision": "approved", "comment": "Attempt to skip manager."}, format="json",
        )
        self.assertEqual(skipped.status_code, 403)
        unauthorized = self.peer.post(
            f"/api/v1/performance/assessments/{assessment.pk}/stage-decision/",
            {"decision": "approved", "comment": "Not the manager.", "rating": "4"}, format="json",
        )
        self.assertEqual(unauthorized.status_code, 404)
        approved_manager = self.manager.post(
            f"/api/v1/performance/assessments/{assessment.pk}/stage-decision/",
            {"decision": "approved", "comment": "Manager review complete.", "rating": "4"}, format="json",
        )
        self.assertEqual(approved_manager.status_code, 200, approved_manager.data)
        duplicate = self.manager.post(
            f"/api/v1/performance/assessments/{assessment.pk}/stage-decision/",
            {"decision": "approved", "comment": "Duplicate action.", "rating": "4"}, format="json",
        )
        self.assertEqual(duplicate.status_code, 403)
        returned_by_hr = self.hr.post(
            f"/api/v1/performance/assessments/{assessment.pk}/stage-decision/",
            {"decision": "returned", "comment": "Clarify evidence before final approval."}, format="json",
        )
        self.assertEqual(returned_by_hr.status_code, 200, returned_by_hr.data)
        resubmitted = self.employee_client.post(
            f"/api/v1/performance/assessments/{assessment.pk}/submit-self/",
            {"self_rating": "4.5", "self_assessment": "Clarified the evidence."}, format="json",
        )
        self.assertEqual(resubmitted.status_code, 200, resubmitted.data)
        self.assertEqual(Decimal(resubmitted.data["manager_rating"]), Decimal("4"))
        assessment.refresh_from_db()
        self.assertEqual(PerformanceWorkflowStage.objects.get(cycle_id=self.cycle_id, sequence=3).pk, assessment.current_stage_id)
        approved_hr = self.hr.post(
            f"/api/v1/performance/assessments/{assessment.pk}/stage-decision/",
            {"decision": "approved", "comment": "Final HR approval."}, format="json",
        )
        self.assertEqual(approved_hr.status_code, 200, approved_hr.data)
        self.assertEqual(approved_hr.data["status"], Assessment.Status.COMPLETED)
        duplicate_final = self.hr.post(
            f"/api/v1/performance/assessments/{assessment.pk}/stage-decision/",
            {"decision": "approved", "comment": "Duplicate final action."}, format="json",
        )
        self.assertEqual(duplicate_final.status_code, 400)
        self.assertEqual(assessment.approval_events.count(), 5)

    def test_workflow_return_and_rejection_are_audited(self):
        for stage in [
            {"sequence": 1, "name": "Self assessment", "stage_type": "self_assessment"},
            {"sequence": 2, "name": "Line manager", "stage_type": "line_manager"},
        ]:
            response = self.hr.post(
                "/api/v1/performance/approval-stages/",
                {"cycle": self.cycle_id, "enabled": True, **stage}, format="json",
            )
            self.assertEqual(response.status_code, 201, response.data)
        self.hr.post(f"/api/v1/performance/cycles/{self.cycle_id}/activate/", {}, format="json")
        assessment = Assessment.objects.get(cycle_id=self.cycle_id, employee=self.employee)
        self.employee_client.post(
            f"/api/v1/performance/assessments/{assessment.pk}/submit-self/",
            {"self_rating": "3", "self_assessment": "Initial submission."}, format="json",
        )
        returned = self.manager.post(
            f"/api/v1/performance/assessments/{assessment.pk}/stage-decision/",
            {"decision": "returned", "comment": "Please add evidence."}, format="json",
        )
        self.assertEqual(returned.status_code, 200, returned.data)
        self.assertEqual(AssessmentRevision.objects.filter(assessment=assessment).count(), 1)
        resubmitted = self.employee_client.post(
            f"/api/v1/performance/assessments/{assessment.pk}/submit-self/",
            {"self_rating": "4", "self_assessment": "Added supporting evidence."}, format="json",
        )
        self.assertEqual(resubmitted.status_code, 200, resubmitted.data)
        rejected = self.manager.post(
            f"/api/v1/performance/assessments/{assessment.pk}/stage-decision/",
            {"decision": "rejected", "comment": "Goals were not met."}, format="json",
        )
        self.assertEqual(rejected.status_code, 200, rejected.data)
        self.assertEqual(rejected.data["approval_status"], Assessment.ApprovalStatus.REJECTED)
        self.assertEqual(assessment.approval_events.count(), 4)

    def test_reminders_escalation_and_scheduled_job_are_idempotent(self):
        cycle = PerformanceCycle.objects.get(pk=self.cycle_id)
        cycle.status = cycle.Status.ACTIVE
        cycle.review_deadline = date.today() + timedelta(days=3)
        cycle.save(update_fields=["status", "review_deadline", "updated_at"])
        assessment = Assessment.objects.create(
            organization=self.org, cycle=cycle, employee=self.employee,
        )
        assessment.status = Assessment.Status.DRAFT
        assessment.save(update_fields=["status", "updated_at"])
        policy, _ = PerformanceReminderPolicy.objects.get_or_create(organization=self.org)
        policy.manager_reminder_days = []
        policy.hr_reminder_days = []
        policy.self_reminder_days = [3]
        policy.escalation_after_days = 3
        policy.save()
        upcoming = run_performance_notifications(as_of=date.today(), organization=self.org)
        self.assertGreater(upcoming, 0)
        self.assertTrue(PerformanceNotification.objects.filter(category="self_due_3d").exists())
        cycle.review_deadline = date.today() - timedelta(days=5)
        cycle.save(update_fields=["review_deadline", "updated_at"])
        assessment.status = Assessment.Status.SELF_SUBMITTED
        assessment.save(update_fields=["status", "updated_at"])
        first = run_performance_notifications(as_of=date.today(), organization=self.org)
        second = run_performance_notifications(as_of=date.today(), organization=self.org)
        self.assertGreater(first, 0)
        self.assertEqual(second, 0)
        self.assertTrue(PerformanceNotification.objects.filter(category="assessment_escalation").exists())
        self.assertTrue(PerformanceNotification.objects.filter(delivery_status="delivered", delivered_at__isnull=False).exists())

    def test_evidence_size_scan_authorization_and_retention_policy(self):
        policy = PerformanceEvidencePolicy.objects.create(
            organization=self.org,
            max_file_size_bytes=64,
            require_scanning=True,
            retention_days=30,
            retention_action=PerformanceEvidencePolicy.RetentionAction.ARCHIVE,
        )
        oversized = self.employee_client.post(
            "/api/v1/performance/evidence/",
            {"employee": str(self.employee.pk), "cycle": self.cycle_id,
             "file": SimpleUploadedFile("large.pdf", b"%PDF-1.4" + b"x" * 80)},
            format="multipart",
        )
        self.assertEqual(oversized.status_code, 400)
        with patch("apps.performance.models.private_employee_storage._save", side_effect=lambda name, content: name):
            uploaded = self.employee_client.post(
                "/api/v1/performance/evidence/",
                {"employee": str(self.employee.pk), "cycle": self.cycle_id,
                 "file": SimpleUploadedFile("private.pdf", b"%PDF-1.4\nproof\n%%EOF")},
                format="multipart",
            )
        self.assertEqual(uploaded.status_code, 201, uploaded.data)
        evidence = PerformanceEvidence.objects.get(pk=uploaded.data["id"])
        self.assertEqual(evidence.scan_status, PerformanceEvidence.ScanStatus.PENDING)
        self.assertEqual(
            self.employee_client.get(f"/api/v1/performance/evidence/{evidence.pk}/download/").status_code,
            403,
        )
        processed = process_performance_evidence_retention(
            as_of=date.today() + timedelta(days=31), organization=self.org,
        )
        self.assertEqual(processed, 1)
        evidence.refresh_from_db()
        self.assertEqual(evidence.scan_status, PerformanceEvidence.ScanStatus.ARCHIVED)
        self.assertFalse(policy.allowed_extensions == [])

    def test_analytics_calculations_department_filter_and_feedback_privacy(self):
        assessment = Assessment.objects.create(
            organization=self.org, cycle_id=self.cycle_id, employee=self.employee,
            status=Assessment.Status.COMPLETED, self_rating=Decimal("4"), manager_rating=Decimal("5"),
        )
        objective = Objective.objects.create(
            organization=self.org, cycle_id=self.cycle_id, employee=self.employee,
            title="Deliver outcome", progress=100, status=Objective.Status.COMPLETED,
        )
        KPI.objects.create(
            organization=self.org, objective=objective, name="Delivery", target=Decimal("10"), actual=Decimal("8"),
        )
        competency = Competency.objects.create(organization=self.org, name="Planning")
        CompetencyMapping.objects.create(
            organization=self.org, competency=competency, department=self.employee.department,
            expected_rating=Decimal("4"),
        )
        CompetencyAssessment.objects.create(
            organization=self.org, assessment=assessment, competency=competency, rating=Decimal("2"),
            comments="Confidential feedback must not appear in analytics.",
        )
        dashboard = self.hr.get("/api/v1/performance/dashboard/")
        self.assertEqual(dashboard.status_code, 200)
        self.assertEqual(dashboard.data["objective_completion"]["rate"], 100)
        self.assertEqual(dashboard.data["review_completion"]["rate"], 100)
        self.assertEqual(Decimal(str(dashboard.data["kpi_achievement_trends"][0]["average_achievement"])), Decimal("80"))
        self.assertEqual(Decimal(str(dashboard.data["competency_gaps"][0]["gap"])), Decimal("2"))
        self.assertIn("performance_trends", dashboard.data)
        scoped = self.hr.get(f"/api/v1/performance/dashboard/?department={self.employee.department_id}")
        self.assertEqual(scoped.data["assessments"], 1)
        self.assertNotIn("Confidential feedback", str(dashboard.data))
