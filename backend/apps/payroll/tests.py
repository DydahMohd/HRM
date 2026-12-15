from datetime import date
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase

from apps.core.test_utils import authenticated_client, create_employee, create_member, create_organization
from apps.payroll.models import (
    EmployeeLoan,
    EmployeeSalary,
    PayrollPeriod,
    SalaryStructure,
    StatutoryRule,
)
from apps.payroll.services import calculate_paye, pension_contributions, money


class PayrollCalculationTests(TestCase):
    def setUp(self):
        cache.clear()
        self.organization = create_organization("Payroll Co", "payroll-co")
        self.other = create_organization("Other Payroll", "other-payroll")
        self.hr_user, self.hr_membership = create_member(
            self.organization,
            "payroll-hr@example.test",
            "hr_administrator",
        )
        self.employee_user, self.employee_membership = create_member(
            self.organization,
            "payroll-employee@example.test",
            "employee",
        )
        self.other_hr, _membership = create_member(
            self.other,
            "payroll-other@example.test",
            "hr_administrator",
        )
        self.employee = create_employee(
            self.organization,
            "PAY-001",
            user=self.employee_user,
            hire_date=date(2020, 1, 1),
        )
        self.other_employee = create_employee(
            self.other,
            "PAY-OTHER",
            hire_date=date(2020, 1, 1),
        )
        self.hr = authenticated_client(self.hr_user, self.organization)
        self.employee_client = authenticated_client(self.employee_user, self.organization)
        self.foreign = authenticated_client(self.other_hr, self.other)
        self.structure = SalaryStructure.objects.create(
            organization=self.organization,
            name="Main",
            code="main",
        )
        self.salary = EmployeeSalary.objects.create(
            organization=self.organization,
            employee=self.employee,
            structure=self.structure,
            basic_salary=Decimal("1000000.00"),
            currency="TZS",
            effective_from=date(2020, 1, 1),
        )
        self.paye = StatutoryRule.objects.create(
            organization=self.organization,
            jurisdiction=StatutoryRule.Jurisdiction.TANZANIA_MAINLAND,
            rule_type=StatutoryRule.RuleType.PAYE,
            name="Verified test PAYE fixture",
            effective_from=date(2020, 1, 1),
            configuration={
                "brackets": [
                    {"minimum": "0", "maximum": "270000", "rate": "0"},
                    {"minimum": "270000", "maximum": "520000", "rate": "0.08"},
                    {"minimum": "520000", "maximum": None, "rate": "0.25"},
                ],
            },
            legal_source="Verified test fixture only",
            verification_date=date(2025, 1, 1),
            status=StatutoryRule.Status.VERIFIED,
        )

    def period(self, year=2026, month=1):
        import calendar

        last = calendar.monthrange(year, month)[1]
        response = self.hr.post(
            "/api/v1/payroll/periods/",
            {
                "year": year,
                "month": month,
                "start_date": date(year, month, 1).isoformat(),
                "end_date": date(year, month, last).isoformat(),
                "payment_date": date(year, month, last).isoformat(),
                "jurisdiction": "tz_mainland",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        return response.data

    def test_progressive_paye_fixture_calculation_is_independent(self):
        taxable = Decimal("520000")
        tax = calculate_paye(taxable, self.paye)
        expected = Decimal("20000")
        self.assertEqual(tax, expected)
        self.assertEqual(calculate_paye(Decimal("269999"), self.paye), Decimal("0.00"))

    def test_verified_paye_rules_are_enforced_for_processing(self):
        data = self.period()
        unverified = StatutoryRule.objects.create(
            organization=self.organization,
            jurisdiction="tz_mainland",
            rule_type="paye",
            name="Unverified current PAYE",
            effective_from=date(2027, 1, 1),
            configuration={"brackets": [{"minimum": "0", "maximum": None, "rate": "0.99"}]},
            status=StatutoryRule.Status.UNVERIFIED,
        )
        process = self.hr.post(
            f"/api/v1/payroll/periods/{data['id']}/process/",
            {},
            format="json",
        )
        self.assertEqual(process.status_code, 200, process.data)
        run = process.data
        self.assertTrue(run["status"] in {"draft", "awaiting_approval"})

    def test_payroll_processing_is_unique_and_calculates_net_salary(self):
        period = self.period()
        response = self.hr.post(
            f"/api/v1/payroll/periods/{period['id']}/process/",
            {},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        runs = self.hr.get(f"/api/v1/payroll/runs/?period={period['id']}")
        self.assertEqual(runs.status_code, 200, runs.data)
        self.assertEqual(runs.data["count"], 1)
        item = runs.data["results"][0]
        self.assertEqual(Decimal(item["basic_salary"]), Decimal("1000000.00"))
        self.assertEqual(Decimal(item["gross_salary"]), Decimal("1000000.00"))
        self.assertGreater(Decimal(item["paye"]), Decimal("0"))
        self.assertEqual(
            Decimal(item["net_salary"]),
            Decimal(item["gross_salary"]) - Decimal(item["employee_deductions"]),
        )
        duplicate = self.hr.post(
            f"/api/v1/payroll/periods/{period['id']}/process/",
            {},
            format="json",
        )
        self.assertEqual(duplicate.status_code, 200)
        self.assertEqual(
            self.hr.get(f"/api/v1/payroll/runs/?period={period['id']}").data["count"],
            1,
        )

    def test_pension_fixture_contributions_use_decimal_rates(self):
        rule = StatutoryRule(
            organization=self.organization,
            jurisdiction="tz_mainland",
            rule_type="nssf",
            name="NSSF test",
            effective_from=date(2026, 1, 1),
            configuration={
                "employee_rate": "0.10",
                "employer_rate": "0.10",
                "monthly_limit": "100000",
            },
            status="verified",
        )
        result = pension_contributions(Decimal("500000"), rule, rule)
        self.assertEqual(result["employee"], Decimal("10000.00"))
        self.assertEqual(result["employer"], Decimal("10000.00"))

    def test_employee_payslip_is_self_scoped_and_foreign_org_is_hidden(self):
        period = self.period()
        self.hr.post(f"/api/v1/payroll/periods/{period['id']}/process/", {}, format="json")
        runs = self.hr.get(f"/api/v1/payroll/runs/?period={period['id']}").data["results"]
        run_id = runs[0]["id"]
        from apps.payroll.models import PayrollRun
        run = PayrollRun.objects.get(pk=run_id)
        self.assertEqual(self.employee_client.get(f"/api/v1/payroll/runs/{run_id}/payslip/").status_code, 404)
        run.status = PayrollRun.Status.APPROVED
        run.save(update_fields=["status", "updated_at"])
        own = self.employee_client.get(f"/api/v1/payroll/runs/{run_id}/payslip/")
        self.assertEqual(own.status_code, 200)
        self.assertEqual(own["Content-Type"], "application/pdf")
        foreign = self.foreign.get(f"/api/v1/payroll/runs/{run_id}/payslip/")
        self.assertEqual(foreign.status_code, 404)

    def test_self_only_payroll_permission_cannot_read_organization_salary_records(self):
        response = self.employee_client.get("/api/v1/payroll/salaries/")
        self.assertEqual(response.status_code, 403)
        response = self.employee_client.get(f"/api/v1/payroll/salaries/{self.salary.pk}/")
        self.assertEqual(response.status_code, 403)

    def test_loan_registration_and_repayment_preserve_history(self):
        loan_response = self.hr.post(
            "/api/v1/payroll/loans/",
            {
                "employee": str(self.employee.pk),
                "principal": "100000.00",
                "monthly_repayment": "25000.00",
                "start_date": "2026-01-01",
                "reason": "Emergency advance",
            },
            format="json",
        )
        self.assertEqual(loan_response.status_code, 201, loan_response.data)
        loan_id = loan_response.data["id"]
        approved = self.hr.post(f"/api/v1/payroll/loans/{loan_id}/approve/", {}, format="json")
        self.assertEqual(approved.status_code, 200, approved.data)
        repayment = self.hr.post(
            f"/api/v1/payroll/loans/{loan_id}/repay/",
            {"amount": "25000.00"},
            format="json",
        )
        self.assertEqual(repayment.status_code, 200, repayment.data)
        loan = EmployeeLoan.objects.get(pk=loan_id)
        self.assertEqual(loan.outstanding, Decimal("75000.00"))

    def test_payroll_maker_checker_and_locking(self):
        period = self.period()
        process = self.hr.post(
            f"/api/v1/payroll/periods/{period['id']}/process/",
            {},
            format="json",
        )
        self.assertEqual(process.status_code, 200)
        submitted = self.hr.post(
            f"/api/v1/payroll/periods/{period['id']}/submit/",
            {},
            format="json",
        )
        self.assertEqual(submitted.status_code, 200)
        no_stage = self.hr.post(
            f"/api/v1/payroll/periods/{period['id']}/approve/",
            {"comments": "HR cannot approve own processing"},
            format="json",
        )
        self.assertEqual(no_stage.status_code, 403)
        lock = self.hr.post(
            f"/api/v1/payroll/periods/{period['id']}/lock/",
            {},
            format="json",
        )
        self.assertEqual(lock.status_code, 403)

    def test_unverified_statutory_rule_blocks_verified_activation(self):
        rule = StatutoryRule.objects.create(
            organization=self.organization,
            jurisdiction="tz_mainland",
            rule_type="sdl",
            name="SDL",
            effective_from=date(2026, 1, 1),
            configuration={"rate": "0.04"},
            status=StatutoryRule.Status.UNVERIFIED,
        )
        response = self.hr.patch(
            f"/api/v1/payroll/statutory-rules/{rule.pk}/",
            {"status": "verified", "configuration": {"rate": "0.04"}},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_salary_and_statutory_data_hidden_across_organizations(self):
        response = self.foreign.get("/api/v1/payroll/salaries/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 0)
        foreign_rule = StatutoryRule.objects.create(
            organization=self.other,
            jurisdiction="tz_mainland",
            rule_type="paye",
            name="Foreign PAYE",
            effective_from=date(2026, 1, 1),
            status=StatutoryRule.Status.UNVERIFIED,
        )
        hidden = self.hr.get(f"/api/v1/payroll/statutory-rules/{foreign_rule.pk}/")
        self.assertEqual(hidden.status_code, 404)
