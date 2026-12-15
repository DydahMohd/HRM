from datetime import date, timedelta

from django.test import TestCase
from rest_framework.test import APIClient

from apps.core.test_utils import authenticated_client, create_department, create_employee, create_member, create_organization
from apps.performance.models import DevelopmentRecommendation, PerformanceCycle
from apps.training.models import (
    TrainingApprovalEvent, TrainingCertificate, TrainingCourse, TrainingEnrollment,
    TrainingNotification, TrainingReminderPolicy,
)
from apps.training.services import run_training_notifications


class TrainingApiTests(TestCase):
    def setUp(self):
        self.organization = create_organization("Training Co", "training-co")
        self.hr_user, _ = create_member(self.organization, "training-hr@example.test", "hr_administrator")
        self.employee_user, _ = create_member(self.organization, "training-employee@example.test", "employee")
        self.manager_user, _ = create_member(self.organization, "training-manager@example.test", "department_manager")
        self.other_user, _ = create_member(self.organization, "training-other@example.test", "employee")
        self.hr = authenticated_client(self.hr_user, self.organization)
        self.employee_client = authenticated_client(self.employee_user, self.organization)
        self.manager_client = authenticated_client(self.manager_user, self.organization)
        self.other_client = authenticated_client(self.other_user, self.organization)
        department = create_department(self.organization, "Operations", "operations")
        self.manager = create_employee(self.organization, "TR-MGR", department=department, user=self.manager_user)
        department.manager = self.manager
        department.save(update_fields=["manager", "updated_at"])
        self.employee = create_employee(self.organization, "TR-001", department=department, user=self.employee_user, manager=self.manager)
        other_department = create_department(self.organization, "Support", "support")
        self.other_employee = create_employee(self.organization, "TR-002", department=other_department, user=self.other_user, manager=self.manager)

    def test_course_lifecycle_enrollment_progress_and_certificate(self):
        created = self.hr.post(
            "/api/v1/training/courses/",
            {"title": "Leadership fundamentals", "code": "leadership-fundamentals", "status": "draft"},
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        course_id = created.data["id"]
        published = self.hr.patch(
            f"/api/v1/training/courses/{course_id}/", {"status": "published"}, format="json"
        )
        self.assertEqual(published.status_code, 200, published.data)
        enrollment = self.employee_client.post(
            "/api/v1/training/enrollments/",
            {"course": course_id, "employee": str(self.employee.pk), "due_date": date.today().isoformat()},
            format="json",
        )
        self.assertEqual(enrollment.status_code, 201, enrollment.data)
        approved = self.hr.post(f"/api/v1/training/enrollments/{enrollment.data['id']}/approve/", {"comment": "Approved."}, format="json")
        self.assertEqual(approved.status_code, 200, approved.data)
        progress = self.employee_client.post(
            f"/api/v1/training/enrollments/{enrollment.data['id']}/progress-update/",
            {"progress": 100}, format="json",
        )
        self.assertEqual(progress.status_code, 200, progress.data)
        certificate = self.hr.post(
            "/api/v1/training/certificates/",
            {"enrollment": enrollment.data["id"], "certificate_number": "CERT-001", "issued_on": date.today().isoformat()},
            format="json",
        )
        self.assertEqual(certificate.status_code, 201, certificate.data)
        self.assertEqual(TrainingCertificate.objects.count(), 1)

    def test_training_scope_and_validation(self):
        course = TrainingCourse.objects.create(
            organization=self.organization, title="Published course", code="published", status=TrainingCourse.Status.PUBLISHED,
        )
        first = self.employee_client.post(
            "/api/v1/training/enrollments/",
            {"course": str(course.pk), "employee": str(self.employee.pk)}, format="json",
        )
        self.assertEqual(first.status_code, 201, first.data)
        duplicate = self.employee_client.post(
            "/api/v1/training/enrollments/",
            {"course": str(course.pk), "employee": str(self.employee.pk)}, format="json",
        )
        self.assertEqual(duplicate.status_code, 400)
        invalid = self.employee_client.post(
            f"/api/v1/training/enrollments/{first.data['id']}/progress-update/",
            {"progress": 120}, format="json",
        )
        self.assertEqual(invalid.status_code, 400)
        dashboard = self.employee_client.get("/api/v1/training/dashboard/")
        self.assertEqual(dashboard.status_code, 200, dashboard.data)
        self.assertEqual(dashboard.data["enrollments"], 1)

    def create_course(self, code="leadership", status="published", **fields):
        response = self.hr.post(
            "/api/v1/training/courses/",
            {"title": "Leadership", "code": code, "status": status, **fields}, format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        return response.data

    def test_course_visibility_lifecycle_and_duplicate_code(self):
        draft = self.create_course("unique-course", "draft")
        self.assertEqual(self.employee_client.get("/api/v1/training/courses/").data["count"], 0)
        self.assertEqual(
            self.employee_client.patch(f"/api/v1/training/courses/{draft['id']}/", {"status": "published"}, format="json").status_code,
            404,
        )
        duplicate = self.hr.post(
            "/api/v1/training/courses/", {"title": "Duplicate", "code": "unique-course"}, format="json",
        )
        self.assertEqual(duplicate.status_code, 400)
        published = self.hr.patch(
            f"/api/v1/training/courses/{draft['id']}/", {"status": "published"}, format="json",
        )
        self.assertEqual(published.status_code, 200)
        self.assertEqual(self.employee_client.get("/api/v1/training/courses/").data["count"], 1)
        archived = self.hr.post(f"/api/v1/training/courses/{draft['id']}/archive/", {}, format="json")
        self.assertEqual(archived.status_code, 200)
        denied = self.employee_client.post(
            "/api/v1/training/enrollments/create-self/", {"course": draft["id"]}, format="json",
        )
        self.assertEqual(denied.status_code, 400)

    def test_self_manager_and_admin_enrollment_authorization_and_recommendation_boundary(self):
        course = self.create_course()
        unapproved_cycle = PerformanceCycle.objects.create(
            organization=self.organization, name="Cycle", starts_on=date.today(), ends_on=date.today() + timedelta(days=30),
        )
        unapproved = DevelopmentRecommendation.objects.create(
            organization=self.organization, employee=self.employee, cycle=unapproved_cycle, title="Unapproved",
        )
        bad_link = self.employee_client.post(
            "/api/v1/training/enrollments/create-self/",
            {"course": course["id"], "recommended_source": str(unapproved.pk)}, format="json",
        )
        self.assertEqual(bad_link.status_code, 400)
        approved = DevelopmentRecommendation.objects.create(
            organization=self.organization, employee=self.employee, cycle=unapproved_cycle,
            title="Approved", status=DevelopmentRecommendation.Status.APPROVED,
        )
        self_link = self.employee_client.post(
            "/api/v1/training/enrollments/create-self/",
            {"course": course["id"], "recommended_source": str(approved.pk)}, format="json",
        )
        self.assertEqual(self_link.status_code, 201, self_link.data)
        self.assertEqual(str(self_link.data["employee"]), str(self.employee.pk))
        dashboard = self.hr.get("/api/v1/training/dashboard/")
        self.assertEqual(dashboard.data["recommendation_enrollments"], 1)
        self.assertEqual(dashboard.data["recommendations_converted"], 1)
        feed = self.employee_client.get("/api/v1/training/enrollments/integration-feed/")
        self.assertEqual(feed.data["count"], 1)
        self.assertFalse(feed.data["lms_enrollment_created"])
        duplicate = self.employee_client.post(
            "/api/v1/training/enrollments/create-self/", {"course": course["id"]}, format="json",
        )
        self.assertEqual(duplicate.status_code, 400)
        forbidden = self.employee_client.post(
            "/api/v1/training/enrollments/",
            {"course": course["id"], "employee": str(self.other_employee.pk)}, format="json",
        )
        self.assertEqual(forbidden.status_code, 403)
        manager_request = self.manager_client.post(
            "/api/v1/training/enrollments/",
            {"course": course["id"], "employee": str(self.other_employee.pk)}, format="json",
        )
        self.assertEqual(manager_request.status_code, 201, manager_request.data)

    def test_approval_rejection_history_progress_certificate_and_scope(self):
        course = self.create_course("completion")
        requested = self.employee_client.post(
            "/api/v1/training/enrollments/create-self/",
            {"course": course["id"], "due_date": (date.today() + timedelta(days=7)).isoformat(), "notes": "Private note"}, format="json",
        )
        self.assertEqual(requested.status_code, 201, requested.data)
        enrollment_id = requested.data["id"]
        forbidden = self.other_client.post(
            f"/api/v1/training/enrollments/{enrollment_id}/approve/", {"comment": "No."}, format="json",
        )
        self.assertEqual(forbidden.status_code, 403)
        rejected = self.hr.post(
            f"/api/v1/training/enrollments/{enrollment_id}/reject/", {"comment": "Capacity review."}, format="json",
        )
        self.assertEqual(rejected.status_code, 200, rejected.data)
        self.assertEqual(rejected.data["status"], TrainingEnrollment.Status.REJECTED)
        self.assertEqual(TrainingApprovalEvent.objects.filter(enrollment_id=enrollment_id).count(), 1)
        history = self.employee_client.get("/api/v1/training/approval-history/")
        self.assertEqual(history.status_code, 200, history.data)
        self.assertEqual(history.data["count"], 1)
        inbox = self.employee_client.get("/api/v1/training/notifications/")
        self.assertGreater(inbox.data["count"], 0)
        duplicate = self.hr.post(
            f"/api/v1/training/enrollments/{enrollment_id}/approve/", {"comment": "Duplicate."}, format="json",
        )
        self.assertEqual(duplicate.status_code, 400)

        second = self.employee_client.post(
            "/api/v1/training/enrollments/create-self/", {"course": course["id"]}, format="json",
        )
        # The unique course/employee key deliberately prevents resubmission after rejection.
        self.assertEqual(second.status_code, 400)
        next_course = self.create_course("completion-2")
        enrollment = self.employee_client.post(
            "/api/v1/training/enrollments/create-self/", {"course": next_course["id"]}, format="json",
        )
        self.assertEqual(enrollment.status_code, 201)
        enrollment_id = enrollment.data["id"]
        approved = self.hr.post(
            f"/api/v1/training/enrollments/{enrollment_id}/approve/", {"comment": "Approved."}, format="json",
        )
        self.assertEqual(approved.status_code, 200)
        update_forbidden = self.other_client.post(
            f"/api/v1/training/enrollments/{enrollment_id}/progress-update/", {"progress": 50}, format="json",
        )
        self.assertEqual(update_forbidden.status_code, 404)
        invalid = self.employee_client.post(
            f"/api/v1/training/enrollments/{enrollment_id}/progress-update/", {"progress": 50.5}, format="json",
        )
        self.assertEqual(invalid.status_code, 400)
        not_yet_complete = self.hr.post(
            "/api/v1/training/certificates/",
            {"enrollment": enrollment_id, "certificate_number": "CERT-PENDING", "issued_on": date.today().isoformat()}, format="json",
        )
        self.assertEqual(not_yet_complete.status_code, 400)
        completed = self.employee_client.post(
            f"/api/v1/training/enrollments/{enrollment_id}/progress-update/", {"progress": 100}, format="json",
        )
        self.assertEqual(completed.status_code, 200)
        self.assertEqual(completed.data["status"], TrainingEnrollment.Status.COMPLETED)
        certificate = self.hr.post(
            "/api/v1/training/certificates/",
            {"enrollment": enrollment_id, "certificate_number": "CERT-ELIGIBLE", "issued_on": date.today().isoformat()}, format="json",
        )
        self.assertEqual(certificate.status_code, 201, certificate.data)
        duplicate_certificate = self.hr.post(
            "/api/v1/training/certificates/",
            {"enrollment": enrollment_id, "certificate_number": "CERT-SECOND", "issued_on": date.today().isoformat()}, format="json",
        )
        self.assertEqual(duplicate_certificate.status_code, 400)
        self.assertEqual(self.employee_client.get("/api/v1/training/certificates/").data["count"], 1)
        self.assertEqual(self.other_client.get(f"/api/v1/training/certificates/{certificate.data['id']}/").status_code, 404)
        self.assertEqual(TrainingApprovalEvent.objects.filter(enrollment_id=enrollment_id).count(), 1)
        self.assertTrue(TrainingNotification.objects.filter(enrollment_id=enrollment_id, kind="certificate_issued").exists())

    def test_dashboard_filters_calculations_and_scheduled_notifications_are_idempotent(self):
        course = self.create_course("analytics")
        due = date.today() + timedelta(days=3)
        created = self.employee_client.post(
            "/api/v1/training/enrollments/create-self/", {"course": course["id"], "due_date": due.isoformat()}, format="json",
        )
        enrollment_id = created.data["id"]
        self.hr.post(f"/api/v1/training/enrollments/{enrollment_id}/approve/", {"comment": "Approved."}, format="json")
        policy, _ = TrainingReminderPolicy.objects.get_or_create(organization=self.organization)
        policy.reminder_days = [3]
        policy.save(update_fields=["reminder_days", "updated_at"])
        first = run_training_notifications(as_of=date.today(), organization=self.organization)
        repeated = run_training_notifications(as_of=date.today(), organization=self.organization)
        self.assertGreater(first, 0)
        self.assertEqual(repeated, 0)
        self.assertTrue(TrainingNotification.objects.filter(enrollment_id=enrollment_id, kind="due_soon").exists())
        overdue = run_training_notifications(as_of=due + timedelta(days=2), organization=self.organization)
        overdue_repeat = run_training_notifications(as_of=due + timedelta(days=2), organization=self.organization)
        self.assertGreater(overdue, 0)
        self.assertEqual(overdue_repeat, 0)
        TrainingEnrollment.objects.filter(pk=enrollment_id).update(due_date=date.today() - timedelta(days=2))
        dashboard = self.hr.get("/api/v1/training/dashboard/")
        self.assertEqual(dashboard.status_code, 200)
        self.assertEqual(dashboard.data["published_courses"], 1)
        self.assertEqual(dashboard.data["active"], 1)
        self.assertEqual(dashboard.data["overdue"], 1)
        self.assertEqual(dashboard.data["completion_rate"], 0)
        filtered = self.manager_client.get(f"/api/v1/training/dashboard/?employee={self.employee.pk}")
        self.assertEqual(filtered.data["enrollments"], 1)
        department_filtered = self.hr.get(f"/api/v1/training/dashboard/?department={self.employee.department_id}")
        self.assertEqual(department_filtered.data["enrollments"], 1)
        manager_filtered = self.hr.get(f"/api/v1/training/dashboard/?manager={self.manager.pk}")
        self.assertEqual(manager_filtered.data["enrollments"], 1)
        self.assertNotIn("Private note", str(dashboard.data))
        completed = self.employee_client.post(
            f"/api/v1/training/enrollments/{enrollment_id}/progress-update/", {"progress": 100}, format="json",
        )
        self.assertEqual(completed.status_code, 200)
        after_completion = self.hr.get("/api/v1/training/dashboard/")
        self.assertEqual(after_completion.data["completed"], 1)
        self.assertEqual(after_completion.data["completion_rate"], 100)
        self.assertEqual(len(after_completion.data["completion_trends"]), 1)

    def test_cross_organization_training_records_are_not_visible_or_linkable(self):
        other_org = create_organization("Other Training Co", "other-training-co")
        foreign_course = TrainingCourse.objects.create(
            organization=other_org, title="Foreign course", code="foreign-course",
            status=TrainingCourse.Status.PUBLISHED,
        )
        self.assertEqual(
            self.employee_client.get(f"/api/v1/training/courses/{foreign_course.pk}/").status_code,
            404,
        )
        enrollment = self.employee_client.post(
            "/api/v1/training/enrollments/create-self/", {"course": str(foreign_course.pk)}, format="json",
        )
        self.assertEqual(enrollment.status_code, 400)
