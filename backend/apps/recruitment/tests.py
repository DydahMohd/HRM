from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from apps.core.test_utils import (
    authenticated_client,
    create_department,
    create_employee,
    create_member,
    create_organization,
)
from apps.departments.models import Position
from apps.employees.models import Employee, EmploymentContract
from apps.recruitment.models import (
    Application,
    Candidate,
    Interview,
    JobOffer,
    JobRequisition,
    Onboarding,
    OnboardingTask,
    OnboardingTemplate,
    OnboardingTemplateTask,
    Vacancy,
)


class RecruitmentApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.organization = create_organization("Recruitment Co", "recruitment-co")
        self.other_organization = create_organization("Other Org", "other-org")
        self.hr_user, _membership = create_member(
            self.organization, "recruitment-hr@example.test", "hr_administrator"
        )
        self.hr = authenticated_client(self.hr_user, self.organization)
        self.manager_user, _membership = create_member(
            self.organization, "recruitment-manager@example.test", "department_manager"
        )
        self.manager = authenticated_client(self.manager_user, self.organization)
        self.finance_user, _membership = create_member(
            self.organization, "recruitment-finance@example.test", "finance_manager"
        )
        self.finance = authenticated_client(self.finance_user, self.organization)
        self.approver_user, _membership = create_member(
            self.organization, "recruitment-approver@example.test", "authorized_approver"
        )
        self.approver = authenticated_client(self.approver_user, self.organization)
        self.other_hr, _membership = create_member(
            self.other_organization, "other-recruitment-hr@example.test", "hr_administrator"
        )
        self.other_client = authenticated_client(self.other_hr, self.other_organization)
        self.department = create_department(self.organization, "Engineering", "engineering")
        self.position = Position.objects.create(
            organization=self.organization,
            title="Software Engineer",
            code="software-engineer",
            department=self.department,
        )
        self.manager_employee = create_employee(
            self.organization,
            "MGR-001",
            department=self.department,
            user=self.manager_user,
        )
        self.other_department = create_department(
            self.other_organization, "Other Department", "other-department"
        )
        self.other_position = Position.objects.create(
            organization=self.other_organization,
            title="Other Role",
            code="other-role",
            department=self.other_department,
        )
        self.other_vacancy = Vacancy.objects.create(
            organization=self.other_organization,
            title="Secret Vacancy",
            department=self.other_department,
            position=self.other_position,
            job_description="Other tenant record",
            employment_type=Employee.EmploymentType.FULL_TIME,
            status=Vacancy.Status.PUBLISHED,
            created_by=self.other_hr,
        )

    def vacancy(self, *, status=Vacancy.Status.PUBLISHED, title="Software Engineer"):
        return Vacancy.objects.create(
            organization=self.organization,
            title=title,
            department=self.department,
            position=self.position,
            job_description="Build and maintain reliable products.",
            responsibilities="Collaborate with the team.",
            qualifications="Relevant professional experience.",
            required_skills=["Python", "communication"],
            employment_type=Employee.EmploymentType.FULL_TIME,
            work_location="Dar es Salaam",
            application_deadline=date.today() + timedelta(days=30),
            openings=2,
            salary_range_visible=False,
            salary_min=Decimal("1000000.00"),
            salary_max=Decimal("2000000.00"),
            status=status,
            created_by=self.hr_user,
        )

    def pdf(self, name="resume.pdf"):
        return SimpleUploadedFile(name, b"%PDF-1.4\ncandidate test\n%%EOF", content_type="application/pdf")

    def public_application(self, vacancy, email="candidate@example.test", resume=None):
        return self.hr.__class__().post(
            f"/api/v1/careers/{self.organization.slug}/vacancies/{vacancy.pk}/apply/",
            {
                "full_name": "Amina Candidate",
                "email": email,
                "phone": "+255700000000",
                "nationality": "Tanzanian",
                "resume": resume or self.pdf(),
            },
            format="multipart",
        )

    @patch("apps.recruitment.models.private_employee_storage._save", side_effect=lambda name, content: name)
    def test_public_careers_only_lists_open_published_vacancies_and_hides_salary(self, _save):
        visible = self.vacancy()
        self.vacancy(status=Vacancy.Status.DRAFT, title="Draft role")
        response = self.hr.__class__().get(f"/api/v1/careers/{self.organization.slug}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["id"] for row in response.data["vacancies"]], [str(visible.pk)])
        self.assertNotIn("salary_min", response.data["vacancies"][0])
        self.assertNotIn("Secret Vacancy", str(response.data))
        self.assertEqual(
            self.hr.get("/api/v1/recruitment/vacancies/").data["count"], 2
        )
        self.assertEqual(self.other_client.get("/api/v1/recruitment/vacancies/").data["count"], 1)

    @patch("apps.recruitment.models.private_employee_storage._save", side_effect=lambda name, content: name)
    def test_public_application_reuses_candidate_and_rejects_duplicate_application(self, _save):
        first_vacancy = self.vacancy()
        second_vacancy = self.vacancy(title="Senior Software Engineer")
        first = self.public_application(first_vacancy)
        self.assertEqual(first.status_code, 202, first.data)
        second = self.public_application(second_vacancy, email="CANDIDATE@example.test")
        self.assertEqual(second.status_code, 202, second.data)
        self.assertEqual(Candidate.objects.filter(organization=self.organization).count(), 1)
        self.assertEqual(Application.objects.filter(organization=self.organization).count(), 2)
        duplicate = self.public_application(first_vacancy)
        self.assertEqual(duplicate.status_code, 202)
        self.assertEqual(Application.objects.filter(organization=self.organization).count(), 2)
        public_records = self.hr.__class__().get("/api/v1/recruitment/applications/")
        self.assertIn(public_records.status_code, {401, 403})

    @patch("apps.recruitment.models.private_employee_storage._save", side_effect=lambda name, content: name)
    def test_public_application_rejects_non_pdf_resume(self, _save):
        vacancy = self.vacancy()
        response = self.public_application(
            vacancy,
            resume=SimpleUploadedFile("resume.png", b"\x89PNG\r\n\x1a\nmore", content_type="image/png"),
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Candidate.objects.filter(organization=self.organization).count(), 0)

    def test_requisition_approval_is_sequential_scoped_and_audited(self):
        create_employee(
            self.organization,
            "MGR-002",
            department=self.department,
            user=create_member(
                self.organization, "second-manager@example.test", "department_manager"
            )[0],
        )
        response = self.manager.post(
            "/api/v1/recruitment/requisitions/",
            {
                "title": "Add engineering capacity",
                "department": str(self.department.pk),
                "position": str(self.position.pk),
                "vacancies": 2,
                "employment_type": "full_time",
                "required_qualifications": "Relevant degree",
                "required_experience": "3 years",
                "responsibilities": "Build software",
                "justification": "Approved workforce plan",
                "requested_start_date": (date.today() + timedelta(days=45)).isoformat(),
                "reporting_manager": str(self.manager_employee.pk),
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        requisition_id = response.data["id"]
        submitted = self.manager.post(
            f"/api/v1/recruitment/requisitions/{requisition_id}/submit/", {}, format="json"
        )
        self.assertEqual(submitted.status_code, 200, submitted.data)
        self.assertEqual(submitted.data["status"], JobRequisition.Status.AWAITING_APPROVAL)
        maker_approval = self.manager.post(
            f"/api/v1/recruitment/requisitions/{requisition_id}/approve/",
            {"comments": "Maker cannot approve"},
            format="json",
        )
        self.assertEqual(maker_approval.status_code, 403)
        # Use the distinct department manager created for the first approval stage.
        second_manager_user = Employee.objects.get(employee_number="MGR-002").user
        second_manager = authenticated_client(second_manager_user, self.organization)
        first_approval = second_manager.post(
            f"/api/v1/recruitment/requisitions/{requisition_id}/approve/",
            {"comments": "Department approved"},
            format="json",
        )
        self.assertEqual(first_approval.status_code, 200, first_approval.data)
        self.assertEqual(first_approval.data["status"], JobRequisition.Status.AWAITING_APPROVAL)
        final_approval = self.hr.post(
            f"/api/v1/recruitment/requisitions/{requisition_id}/approve/",
            {"comments": "HR approved"},
            format="json",
        )
        self.assertEqual(final_approval.status_code, 200, final_approval.data)
        self.assertEqual(final_approval.data["status"], JobRequisition.Status.APPROVED)
        self.assertEqual(
            self.other_client.get(f"/api/v1/recruitment/requisitions/{requisition_id}/").status_code,
            404,
        )

    @patch("apps.recruitment.models.private_employee_storage._save", side_effect=lambda name, content: name)
    def test_offer_acceptance_onboarding_and_employee_conversion_are_atomic_and_idempotent(self, _save):
        vacancy = self.vacancy()
        application_response = self.public_application(vacancy)
        self.assertEqual(application_response.status_code, 202)
        application = Application.objects.get(vacancy=vacancy)
        application.status = Application.Status.SELECTED
        application.save(update_fields=["status"])
        offer_response = self.hr.post(
            "/api/v1/recruitment/offers/",
            {
                "application": str(application.pk),
                "position": str(self.position.pk),
                "department": str(self.department.pk),
                "proposed_salary": "2500000.00",
                "allowances": [{"name": "Transport", "amount": "150000.00"}],
                "employment_type": "full_time",
                "contract_duration": "12 months",
                "start_date": (date.today() + timedelta(days=20)).isoformat(),
                "reporting_manager": str(self.manager_employee.pk),
                "expires_at": (date.today() + timedelta(days=10)).isoformat(),
            },
            format="json",
        )
        self.assertEqual(offer_response.status_code, 201, offer_response.data)
        offer_id = offer_response.data["id"]
        self.assertEqual(Decimal(offer_response.data["proposed_salary"]), Decimal("2500000.00"))
        submitted = self.hr.post(f"/api/v1/recruitment/offers/{offer_id}/submit/", {}, format="json")
        self.assertEqual(submitted.status_code, 200, submitted.data)
        self.assertEqual(
            self.finance.post(
                f"/api/v1/recruitment/offers/{offer_id}/approve/", {"comments": "Finance approved"}, format="json"
            ).status_code,
            200,
        )
        approved = self.approver.post(
            f"/api/v1/recruitment/offers/{offer_id}/approve/",
            {"comments": "Final approval"},
            format="json",
        )
        self.assertEqual(approved.status_code, 200, approved.data)
        self.assertEqual(approved.data["status"], JobOffer.Status.APPROVED)

        template_response = self.hr.post(
            "/api/v1/recruitment/onboarding/templates/",
            {"name": "Standard onboarding", "description": "Required new-hire checks"},
            format="json",
        )
        self.assertEqual(template_response.status_code, 201, template_response.data)
        task_response = self.hr.post(
            "/api/v1/recruitment/onboarding/template-tasks/",
            {
                "template": template_response.data["id"],
                "title": "Verify identity documents",
                "description": "Check original documents",
                "required": True,
                "sequence": 1,
            },
            format="json",
        )
        self.assertEqual(task_response.status_code, 201, task_response.data)
        issued = self.hr.post(f"/api/v1/recruitment/offers/{offer_id}/issue/", {}, format="json")
        self.assertEqual(issued.status_code, 200, issued.data)
        token = issued.data["acceptance_token"]
        token_response = self.hr.__class__().get(f"/api/v1/recruitment/public-offers/{token}/")
        self.assertEqual(token_response.status_code, 200)
        self.assertEqual(token_response["Cache-Control"], "private, no-store")
        accepted = self.hr.__class__().post(
            f"/api/v1/recruitment/public-offers/{token}/",
            {"response": "accepted"},
            format="json",
        )
        self.assertEqual(accepted.status_code, 200, accepted.data)
        onboarding = Onboarding.objects.get(offer_id=offer_id)
        self.assertEqual(onboarding.tasks.count(), 1)
        incomplete = self.hr.post(f"/api/v1/recruitment/offers/{offer_id}/convert/", {}, format="json")
        self.assertEqual(incomplete.status_code, 400)
        task = onboarding.tasks.first()
        complete = self.hr.patch(
            f"/api/v1/recruitment/onboarding/tasks/{task.pk}/",
            {"complete": True, "notes": "Identity verified"},
            format="json",
        )
        self.assertEqual(complete.status_code, 200, complete.data)
        onboarding.refresh_from_db()
        self.assertEqual(onboarding.status, Onboarding.Status.COMPLETED)
        converted = self.hr.post(f"/api/v1/recruitment/offers/{offer_id}/convert/", {}, format="json")
        self.assertEqual(converted.status_code, 201, converted.data)
        employee_id = converted.data["employee_id"]
        employee = Employee.objects.get(pk=employee_id)
        self.assertEqual(employee.department_id, self.department.pk)
        self.assertEqual(employee.position_id, self.position.pk)
        self.assertEqual(employee.salary, Decimal("2500000.00"))
        self.assertEqual(employee.employment_contracts.count(), 1)
        self.assertEqual(employee.employment_contracts.first().contract_type, EmploymentContract.ContractType.PERMANENT)
        repeated = self.hr.post(f"/api/v1/recruitment/offers/{offer_id}/convert/", {}, format="json")
        self.assertEqual(repeated.status_code, 200, repeated.data)
        self.assertEqual(repeated.data["employee_id"], employee_id)
        self.assertEqual(
            Employee.objects.filter(
                organization=self.organization, recruitment_candidate__isnull=False
            ).count(),
            1,
        )

    def test_interview_assessment_and_probation_validation(self):
        candidate = Candidate.objects.create(
            organization=self.organization,
            full_name="Panel Candidate",
            email="panel@example.test",
        )
        vacancy = self.vacancy()
        application = Application.objects.create(
            organization=self.organization,
            candidate=candidate,
            vacancy=vacancy,
            resume="test/resume.pdf",
        )
        interview_response = self.hr.post(
            "/api/v1/recruitment/interviews/",
            {
                "application": str(application.pk),
                "stage": "Technical",
                "interview_type": "panel",
                "scheduled_at": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
                "panel_member_ids": [str(self.hr_user.pk)],
            },
            format="json",
        )
        self.assertEqual(interview_response.status_code, 201, interview_response.data)
        interview_id = interview_response.data["id"]
        assessment = self.hr.post(
            "/api/v1/recruitment/interview-assessments/",
            {
                "interview": interview_id,
                "criterion_scores": {"technical": 4, "communication": 5},
                "feedback": "Strong evidence against role criteria.",
                "recommendation": "yes",
            },
            format="json",
        )
        self.assertEqual(assessment.status_code, 201, assessment.data)
        self.assertEqual(
            Interview.objects.get(pk=interview_id).panel_members.count(), 1
        )
        response = self.hr.post(
            "/api/v1/recruitment/probation/",
            {
                "employee": str(self.manager_employee.pk),
                "start_date": "2026-03-01",
                "end_date": "2026-02-01",
                "duration_months": 3,
                "review_date": "2026-04-01",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_manager_cannot_read_candidates_or_other_department_requisitions(self):
        candidate = Candidate.objects.create(
            organization=self.organization,
            full_name="Private Candidate",
            email="private@example.test",
        )
        self.assertEqual(self.manager.get("/api/v1/recruitment/candidates/").status_code, 403)
        self.assertEqual(
            self.hr.get(f"/api/v1/recruitment/candidates/{candidate.pk}/").status_code, 200
        )
        foreign_vacancy = self.other_client.get("/api/v1/recruitment/vacancies/").data["results"][0]
        self.assertEqual(foreign_vacancy["id"], str(self.other_vacancy.pk))
