from decimal import Decimal
from datetime import date
from uuid import UUID

from django.db import transaction
from django.db.models import Sum
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import filters, status
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import ModelViewSet, ReadOnlyModelViewSet

from apps.audit.services import record_audit_event
from apps.core.permissions import IsOrganizationMember, has_organization_permission
from apps.employees.models import Employee
from apps.payroll.models import (
    AllowanceType,
    DeductionType,
    EmployeeAllowance,
    EmployeeDeduction,
    EmployeeLoan,
    EmployeeSalary,
    LoanRepayment,
    PayrollApproval,
    PayrollAuditLog,
    PayrollPayment,
    PayrollPeriod,
    PayrollRun,
    Payslip,
    SalaryRevision,
    SalaryStructure,
    StatutoryRule,
)
from apps.payroll.serializers import (
    AllowanceTypeSerializer,
    DeductionTypeSerializer,
    EmployeeAllowanceSerializer,
    EmployeeDeductionSerializer,
    EmployeeLoanSerializer,
    EmployeeSalarySerializer,
    LoanRepaymentSerializer,
    PayrollActionSerializer,
    PayrollApprovalSerializer,
    PayrollPaymentSerializer,
    PayrollPeriodSerializer,
    PayrollRunSerializer,
    SalaryRevisionSerializer,
    SalaryStructureSerializer,
    StatutoryRuleSerializer,
)
from apps.payroll.services import generate_simple_payslip_pdf, process_payroll_period


class PayrollPagination(PageNumberPagination):
    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100


def has_permission(request, *codes):
    return any(has_organization_permission(request.membership, code) for code in codes)


def require_permission(request, *codes):
    if not has_permission(request, *codes):
        raise PermissionDenied("You do not have permission to access this payroll operation.")


class PayrollManagePermission(BasePermission):
    def has_permission(self, request, view):
        action_name = getattr(view, "action", "")
        if action_name in {"list", "retrieve"} and request.method in {"GET", "HEAD"}:
            return has_permission(request, "payroll.read.all", "payroll.salary.read")
        return has_permission(request, "payroll.manage", "payroll.salary.manage")


class PayrollReadPermission(BasePermission):
    def has_permission(self, request, view):
        return has_permission(request, "payroll.read.all", "payroll.read.self")


def same_org_employee(request, employee):
    if employee.organization_id != request.organization.pk:
        raise ValidationError({"employee": "The employee belongs to another organization."})


class SalaryStructureViewSet(ModelViewSet):
    queryset = SalaryStructure.objects.all()
    serializer_class = SalaryStructureSerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember, PayrollManagePermission]
    pagination_class = PayrollPagination

    def get_queryset(self):
        return SalaryStructure.objects.filter(organization_id=self.request.organization.pk)

    def perform_create(self, serializer):
        serializer.save(organization=self.request.organization)


class EmployeeSalaryViewSet(ModelViewSet):
    serializer_class = EmployeeSalarySerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember]
    pagination_class = PayrollPagination

    def get_permissions(self):
        if self.action in {"list", "retrieve"}:
            return [IsAuthenticated(), IsOrganizationMember(), PayrollManagePermission()]
        return [IsAuthenticated(), IsOrganizationMember(), PayrollManagePermission()]

    def get_queryset(self):
        return EmployeeSalary.objects.filter(
            organization_id=self.request.organization.pk,
        ).select_related("employee", "structure")

    def perform_create(self, serializer):
        employee = serializer.validated_data["employee"]
        same_org_employee(self.request, employee)
        salary = serializer.save(organization=self.request.organization)
        record_audit_event(
            request=self.request,
            action="payroll.salary_created",
            entity_type="employee_salary",
            object_id=salary.pk,
        )

    @transaction.atomic
    def perform_update(self, serializer):
        salary = self.get_object()
        previous_basic = salary.basic_salary
        updated = serializer.save()
        if previous_basic != updated.basic_salary:
            SalaryRevision.objects.create(
                organization=self.request.organization,
                salary=updated,
                employee=updated.employee,
                previous_basic=previous_basic,
                new_basic=updated.basic_salary,
                effective_date=updated.effective_from,
                reason=self.request.data.get("reason", "Salary revision"),
                actor=self.request.user,
            )
        record_audit_event(
            request=self.request,
            action="payroll.salary_updated",
            entity_type="employee_salary",
            object_id=updated.pk,
        )


class SalaryRevisionViewSet(ReadOnlyModelViewSet):
    serializer_class = SalaryRevisionSerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember, PayrollManagePermission]
    pagination_class = PayrollPagination

    def get_queryset(self):
        return SalaryRevision.objects.filter(
            organization_id=self.request.organization.pk,
        ).select_related("salary", "employee", "actor")


class AllowanceTypeViewSet(ModelViewSet):
    serializer_class = AllowanceTypeSerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember, PayrollManagePermission]
    pagination_class = PayrollPagination

    def get_queryset(self):
        return AllowanceType.objects.filter(organization_id=self.request.organization.pk)

    def perform_create(self, serializer):
        serializer.save(organization=self.request.organization)


class EmployeeAllowanceViewSet(ModelViewSet):
    serializer_class = EmployeeAllowanceSerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember, PayrollManagePermission]
    pagination_class = PayrollPagination

    def get_queryset(self):
        return EmployeeAllowance.objects.filter(
            organization_id=self.request.organization.pk,
        ).select_related("employee", "allowance_type")

    def perform_create(self, serializer):
        same_org_employee(self.request, serializer.validated_data["employee"])
        serializer.save(organization=self.request.organization)


class DeductionTypeViewSet(ModelViewSet):
    serializer_class = DeductionTypeSerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember, PayrollManagePermission]
    pagination_class = PayrollPagination

    def get_queryset(self):
        return DeductionType.objects.filter(organization_id=self.request.organization.pk)

    def perform_create(self, serializer):
        serializer.save(organization=self.request.organization)


class EmployeeDeductionViewSet(ModelViewSet):
    serializer_class = EmployeeDeductionSerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember, PayrollManagePermission]
    pagination_class = PayrollPagination

    def get_queryset(self):
        return EmployeeDeduction.objects.filter(
            organization_id=self.request.organization.pk,
        ).select_related("employee", "deduction_type")

    def perform_create(self, serializer):
        same_org_employee(self.request, serializer.validated_data["employee"])
        serializer.save(organization=self.request.organization)


class StatutoryRuleViewSet(ModelViewSet):
    serializer_class = StatutoryRuleSerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember, PayrollManagePermission]
    pagination_class = PayrollPagination

    def get_queryset(self):
        return StatutoryRule.objects.filter(organization_id=self.request.organization.pk)

    def perform_create(self, serializer):
        item = serializer.save(organization=self.request.organization)
        record_audit_event(
            request=self.request,
            action="payroll.statutory_rule_created",
            entity_type="statutory_rule",
            object_id=item.pk,
            metadata={"rule_type": item.rule_type, "status": item.status},
        )


class PayrollPeriodViewSet(ModelViewSet):
    serializer_class = PayrollPeriodSerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember]
    pagination_class = PayrollPagination
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_permissions(self):
        if self.action in {"list", "retrieve"}:
            return [IsAuthenticated(), IsOrganizationMember(), PayrollReadPermission()]
        return [IsAuthenticated(), IsOrganizationMember(), PayrollManagePermission()]

    def get_queryset(self):
        return PayrollPeriod.objects.filter(organization_id=self.request.organization.pk)

    def perform_create(self, serializer):
        require_permission(self.request, "payroll.process", "payroll.manage")
        period = serializer.save(
            organization=self.request.organization,
            processed_by=self.request.user,
        )
        record_audit_event(
            request=self.request,
            action="payroll.period_created",
            entity_type="payroll_period",
            object_id=period.pk,
        )

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def process(self, request, pk=None):
        require_permission(request, "payroll.process", "payroll.manage")
        period = self.get_object()
        if period.status == PayrollPeriod.Status.LOCKED:
            raise ValidationError({"status": "Locked periods cannot be processed."})
        processed = process_payroll_period(period, request.user)
        record_audit_event(
            request=request,
            action="payroll.period_processed",
            entity_type="payroll_period",
            object_id=period.pk,
            metadata={"employee_runs": processed},
        )
        return Response(PayrollPeriodSerializer(period).data)

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def submit(self, request, pk=None):
        require_permission(request, "payroll.process", "payroll.manage")
        period = self.get_object()
        if period.status != PayrollPeriod.Status.AWAITING_APPROVAL:
            raise ValidationError({"status": "Only awaiting-approval payroll periods can be submitted."})
        for run in period.runs.all():
            if run.status != PayrollRun.Status.CALCULATED:
                raise ValidationError({"runs": "Every payroll run must be calculated before submission."})
        for sequence, role_code in enumerate(["payroll_officer", "finance_manager", "authorized_approver"], 1):
            PayrollApproval.objects.get_or_create(
                organization=self.request.organization,
                period=period,
                sequence=sequence,
                defaults={"role_code": role_code},
            )
        return Response(PayrollPeriodSerializer(period).data)

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def approve(self, request, pk=None):
        require_permission(request, "payroll.approve")
        period = self.get_object()
        serializer = PayrollActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        approval = period.approvals.filter(status=PayrollApproval.Status.PENDING).order_by("sequence").first()
        if approval is None:
            raise ValidationError({"status": "This payroll period has no pending approval."})
        if period.processed_by_id == request.user.pk and not period.allow_self_approval:
            raise PermissionDenied("The payroll maker cannot approve their own payroll.")
        if not request.membership.roles.filter(code=approval.role_code).exists() and not has_permission(
            request, "payroll.approve.all"
        ):
            raise PermissionDenied("You are not authorized for this payroll approval stage.")
        approval.status = PayrollApproval.Status.APPROVED
        approval.actor = request.user
        approval.comments = serializer.validated_data["comments"]
        approval.acted_at = timezone.now()
        approval.save(update_fields=["status", "actor", "comments", "acted_at", "updated_at"])
        next_approval = period.approvals.filter(status=PayrollApproval.Status.PENDING).order_by("sequence").first()
        if next_approval is None:
            period.status = PayrollPeriod.Status.APPROVED
            period.save(update_fields=["status", "updated_at"])
            period.runs.update(status=PayrollRun.Status.APPROVED)
        record_audit_event(
            request=request,
            action="payroll.period_approved",
            entity_type="payroll_period",
            object_id=period.pk,
            metadata={"sequence": approval.sequence, "comments_recorded": bool(approval.comments)},
        )
        return Response(PayrollPeriodSerializer(period).data)

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def reject(self, request, pk=None):
        require_permission(request, "payroll.approve")
        period = self.get_object()
        serializer = PayrollActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        approval = period.approvals.filter(status=PayrollApproval.Status.PENDING).order_by("sequence").first()
        if approval is None:
            raise ValidationError({"status": "This payroll period has no pending approval."})
        approval.status = PayrollApproval.Status.REJECTED
        approval.actor = request.user
        approval.comments = serializer.validated_data["comments"]
        approval.acted_at = timezone.now()
        approval.save(update_fields=["status", "actor", "comments", "acted_at", "updated_at"])
        period.status = PayrollPeriod.Status.REJECTED
        period.save(update_fields=["status", "updated_at"])
        period.runs.update(status=PayrollRun.Status.REJECTED)
        record_audit_event(
            request=request,
            action="payroll.period_rejected",
            entity_type="payroll_period",
            object_id=period.pk,
            metadata={"sequence": approval.sequence},
        )
        return Response(PayrollPeriodSerializer(period).data)

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def lock(self, request, pk=None):
        require_permission(request, "payroll.lock")
        period = self.get_object()
        if period.status != PayrollPeriod.Status.APPROVED:
            raise ValidationError({"status": "Only approved payroll periods can be locked."})
        period.status = PayrollPeriod.Status.LOCKED
        period.save(update_fields=["status", "updated_at"])
        period.runs.update(status=PayrollRun.Status.LOCKED)
        record_audit_event(
            request=request,
            action="payroll.period_locked",
            entity_type="payroll_period",
            object_id=period.pk,
        )
        return Response(PayrollPeriodSerializer(period).data)

    @action(detail=True, methods=["get"])
    def bank_export(self, request, pk=None):
        require_permission(request, "payroll.manage", "payroll.read.all")
        period = self.get_object()
        import csv
        import io

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow([
            "payment_reference", "employee_number", "account_holder",
            "bank_name", "bank_account", "amount", "status",
        ])
        payments = PayrollPayment.objects.filter(
            organization_id=request.organization.pk,
            run__period=period,
        ).select_related("run__employee")
        for payment in payments.order_by("run__employee__last_name"):
            run = payment.run
            salary = run.salary
            writer.writerow([
                payment.payment_reference,
                run.employee.employee_number,
                salary.account_holder,
                payment.bank_name,
                payment.bank_account,
                payment.amount,
                payment.status,
            ])
        response = HttpResponse(output.getvalue(), content_type="text/csv")
        response["Content-Disposition"] = (
            f'attachment; filename="bank-payments-{period.year}-{period.month:02d}.csv"'
        )
        return response


class PayrollRunViewSet(ReadOnlyModelViewSet):
    serializer_class = PayrollRunSerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember, PayrollReadPermission]
    pagination_class = PayrollPagination
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["employee__employee_number", "employee__first_name", "employee__last_name"]
    ordering_fields = ["gross_salary", "net_salary", "calculated_at"]

    def get_queryset(self):
        queryset = PayrollRun.objects.filter(
            organization_id=self.request.organization.pk,
        ).select_related(
            "employee", "period", "salary",
        ).prefetch_related("components").order_by("-calculated_at", "-created_at")
        if has_organization_permission(self.request.membership, "payroll.read.all"):
            pass
        else:
            queryset = queryset.filter(employee__user_id=self.request.user.pk, status__in=[PayrollRun.Status.APPROVED, PayrollRun.Status.LOCKED])
        period = self.request.query_params.get("period")
        if period:
            try:
                UUID(period)
            except ValueError as exc:
                raise ValidationError({"period": "Provide a valid payroll period UUID."}) from exc
            queryset = queryset.filter(period_id=period)
        return queryset


class PayslipView(APIView):
    permission_classes = [IsAuthenticated, IsOrganizationMember]

    def get(self, request, run_id):
        try:
            UUID(str(run_id))
        except ValueError as exc:
            raise ValidationError({"run": "Provide a valid payroll run UUID."}) from exc
        run = PayrollRun.objects.filter(
            pk=run_id,
            organization_id=request.organization.pk,
        ).select_related("employee", "period", "organization").first()
        if run is None:
            raise NotFound("Payslip not found.")
        if not has_organization_permission(request.membership, "payroll.read.all") and run.employee.user_id != request.user.pk:
            raise NotFound("Payslip not found.")
        if run.status not in {PayrollRun.Status.APPROVED, PayrollRun.Status.LOCKED}:
            raise NotFound("Payslip not found.")
        payslip, _created = Payslip.objects.get_or_create(
            organization=request.organization,
            run=run,
            employee=run.employee,
        )
        pdf = generate_simple_payslip_pdf(run)
        payslip.generated_at = timezone.now()
        payslip.save(update_fields=["generated_at", "updated_at"])
        return HttpResponse(pdf, content_type="application/pdf", headers={
            "Content-Disposition": f'attachment; filename="payslip-{run.employee.employee_number}-{run.period.year}-{run.period.month:02d}.pdf"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        })


class PayrollDashboardView(APIView):
    permission_classes = [IsAuthenticated, IsOrganizationMember]

    def get(self, request):
        require_permission(request, "payroll.dashboard.view", "payroll.read.all")
        runs = PayrollRun.objects.filter(
            organization_id=request.organization.pk,
        ).select_related("period")
        totals = runs.aggregate(
            gross=Sum("gross_salary"),
            net=Sum("net_salary"),
            employee_deductions=Sum("employee_deductions"),
            paye=Sum("paye"),
            pension=Sum("employee_pension"),
            employer_pension=Sum("employer_pension"),
            sdl=Sum("sdl"),
            wcf=Sum("wcf"),
        )
        periods = PayrollPeriod.objects.filter(
            organization_id=request.organization.pk,
        ).order_by("-year", "-month")[:12]
        return Response({
            "total_gross_payroll": str(totals["gross"] or Decimal("0.00")),
            "total_net_payroll": str(totals["net"] or Decimal("0.00")),
            "total_employee_deductions": str(totals["employee_deductions"] or Decimal("0.00")),
            "total_employer_contributions": str(
                (totals["employer_pension"] or Decimal("0"))
                + (totals["sdl"] or Decimal("0"))
                + (totals["wcf"] or Decimal("0"))
            ),
            "paye_liability": str(totals["paye"] or Decimal("0.00")),
            "pension_liability": str(
                (totals["pension"] or Decimal("0")) + (totals["employer_pension"] or Decimal("0"))
            ),
            "sdl_liability": str(totals["sdl"] or Decimal("0.00")),
            "wcf_liability": str(totals["wcf"] or Decimal("0.00")),
            "pending_approvals": PayrollApproval.objects.filter(
                organization_id=request.organization.pk,
                status=PayrollApproval.Status.PENDING,
            ).count(),
            "period_statuses": [
                {"year": item.year, "month": item.month, "status": item.status}
                for item in periods
            ],
        })


class PayrollReportView(APIView):
    permission_classes = [IsAuthenticated, IsOrganizationMember]

    def get(self, request):
        require_permission(request, "payroll.read.all", "payroll.salary.read")
        runs = PayrollRun.objects.filter(
            organization_id=request.organization.pk,
        ).select_related("employee", "period")
        period = request.query_params.get("period")
        if period:
            try:
                UUID(period)
            except ValueError as exc:
                raise ValidationError({"period": "Provide a valid payroll period UUID."}) from exc
            runs = runs.filter(period_id=period)
        department = request.query_params.get("department")
        if department:
            try:
                UUID(department)
            except ValueError as exc:
                raise ValidationError({"department": "Provide a valid department UUID."}) from exc
            runs = runs.filter(employee__department_id=department)
        import csv
        import io

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow([
            "employee_number", "employee_name", "department", "period",
            "basic_salary", "gross_salary", "paye", "employee_pension",
            "employee_deductions", "employer_pension", "sdl", "wcf", "net_salary",
        ])
        for run in runs.order_by("employee__last_name", "employee__first_name"):
            writer.writerow([
                run.employee.employee_number,
                f"{run.employee.first_name} {run.employee.last_name}",
                run.employee.department.name if run.employee.department_id else "",
                f"{run.period.year}-{run.period.month:02d}",
                run.basic_salary,
                run.gross_salary,
                run.paye,
                run.employee_pension,
                run.employee_deductions,
                run.employer_pension,
                run.sdl,
                run.wcf,
                run.net_salary,
            ])
        response = HttpResponse(output.getvalue(), content_type="text/csv")
        response["Content-Disposition"] = 'attachment; filename="payroll-report.csv"'
        return response


class EmployeeLoanViewSet(ModelViewSet):
    serializer_class = EmployeeLoanSerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember, PayrollManagePermission]
    pagination_class = PayrollPagination

    def get_queryset(self):
        return EmployeeLoan.objects.filter(
            organization_id=self.request.organization.pk,
        ).select_related("employee", "approved_by")

    def perform_create(self, serializer):
        employee = serializer.validated_data["employee"]
        same_org_employee(self.request, employee)
        principal = serializer.validated_data["principal"]
        monthly = serializer.validated_data["monthly_repayment"]
        if monthly <= Decimal("0"):
            raise ValidationError({"monthly_repayment": "Monthly repayment must be greater than zero."})
        if monthly > principal:
            raise ValidationError({"monthly_repayment": "Monthly repayment cannot exceed the principal."})
        serializer.save(
            organization=self.request.organization,
            approved_amount=Decimal("0"),
            outstanding=principal,
            status=EmployeeLoan.Status.PENDING,
        )

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def approve(self, request, pk=None):
        require_permission(request, "payroll.manage")
        loan = self.get_object()
        if loan.status != EmployeeLoan.Status.PENDING:
            raise ValidationError({"status": "Only pending loans can be approved."})
        loan.status = EmployeeLoan.Status.APPROVED
        loan.approved_amount = loan.principal
        loan.approved_by = request.user
        loan.save(update_fields=["status", "approved_amount", "approved_by", "updated_at"])
        record_audit_event(
            request=request,
            action="payroll.loan_approved",
            entity_type="employee_loan",
            object_id=loan.pk,
        )
        return Response(EmployeeLoanSerializer(loan).data)

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def repay(self, request, pk=None):
        require_permission(request, "payroll.manage")
        loan = self.get_object()
        amount = request.data.get("amount")
        try:
            amount = Decimal(str(amount))
        except Exception as exc:
            raise ValidationError({"amount": "Provide a valid decimal amount."}) from exc
        if amount <= Decimal("0") or amount > loan.outstanding:
            raise ValidationError({"amount": "Repayment must be positive and cannot exceed the outstanding balance."})
        loan.outstanding -= amount
        loan.status = EmployeeLoan.Status.COMPLETED if loan.outstanding == Decimal("0") else EmployeeLoan.Status.ACTIVE
        loan.save(update_fields=["outstanding", "status", "updated_at"])
        repayment = LoanRepayment.objects.create(
            organization=request.organization,
            loan=loan,
            payroll_run=None,
            amount=amount,
            effective_date=date.today(),
            actor=request.user,
        )
        record_audit_event(
            request=request,
            action="payroll.loan_repaid",
            entity_type="loan_repayment",
            object_id=repayment.pk,
        )
        return Response(EmployeeLoanSerializer(loan).data)


class PayrollPaymentViewSet(ModelViewSet):
    serializer_class = PayrollPaymentSerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember, PayrollManagePermission]
    pagination_class = PayrollPagination
    http_method_names = ["get", "patch", "head", "options"]

    def get_queryset(self):
        return PayrollPayment.objects.filter(
            organization_id=self.request.organization.pk,
        ).select_related("run", "run__employee", "run__period")
