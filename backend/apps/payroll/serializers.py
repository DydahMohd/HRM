from rest_framework import serializers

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
    PayrollComponent,
    PayrollPeriod,
    PayrollRun,
    PayrollPayment,
    SalaryRevision,
    SalaryStructure,
    StatutoryRule,
)


class SalaryStructureSerializer(serializers.ModelSerializer):
    class Meta:
        model = SalaryStructure
        fields = ["id", "name", "code", "description", "is_active"]
        read_only_fields = ["id"]


class EmployeeSalarySerializer(serializers.ModelSerializer):
    employee_name = serializers.SerializerMethodField()

    class Meta:
        model = EmployeeSalary
        fields = [
            "id", "employee", "employee_name", "structure", "basic_salary", "currency",
            "frequency", "effective_from", "effective_to", "bank_name", "account_holder",
            "bank_account", "payment_method", "is_active",
        ]
        read_only_fields = ["id", "employee_name"]

    def get_employee_name(self, obj):
        return f"{obj.employee.first_name} {obj.employee.last_name}".strip()


class SalaryRevisionSerializer(serializers.ModelSerializer):
    actor_name = serializers.SerializerMethodField()

    class Meta:
        model = SalaryRevision
        fields = ["id", "salary", "employee", "previous_basic", "new_basic", "effective_date", "reason", "actor_name", "created_at"]
        read_only_fields = fields

    def get_actor_name(self, obj):
        return f"{obj.actor.first_name} {obj.actor.last_name}".strip() or obj.actor.email


class AllowanceTypeSerializer(serializers.ModelSerializer):
    class Meta:
        model = AllowanceType
        fields = [
            "id", "name", "code", "calculation", "fixed_amount", "percentage",
            "taxable", "pensionable", "recurring", "effective_from", "effective_to", "is_active",
        ]
        read_only_fields = ["id"]


class EmployeeAllowanceSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmployeeAllowance
        fields = [
            "id", "employee", "allowance_type", "fixed_override", "percentage_override",
            "effective_from", "effective_to", "is_active",
        ]
        read_only_fields = ["id"]


class DeductionTypeSerializer(serializers.ModelSerializer):
    class Meta:
        model = DeductionType
        fields = ["id", "name", "code", "kind", "recurring", "is_active"]
        read_only_fields = ["id"]


class EmployeeDeductionSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmployeeDeduction
        fields = [
            "id", "employee", "deduction_type", "amount", "effective_from",
            "effective_to", "reason", "is_active",
        ]
        read_only_fields = ["id"]


class StatutoryRuleSerializer(serializers.ModelSerializer):
    class Meta:
        model = StatutoryRule
        fields = [
            "id", "jurisdiction", "rule_type", "name", "effective_from", "effective_to",
            "configuration", "legal_source", "verification_date", "status",
        ]
        read_only_fields = ["id"]

    def validate(self, attrs):
        status = attrs.get("status", getattr(self.instance, "status", StatutoryRule.Status.UNVERIFIED))
        source = attrs.get("legal_source", getattr(self.instance, "legal_source", ""))
        verification = attrs.get("verification_date", getattr(self.instance, "verification_date", None))
        if status == StatutoryRule.Status.VERIFIED and (not source or not verification):
            raise serializers.ValidationError(
                {"status": "Verified rules require a legal source and verification date."}
            )
        return attrs


class PayrollPeriodSerializer(serializers.ModelSerializer):
    class Meta:
        model = PayrollPeriod
        fields = [
            "id", "year", "month", "start_date", "end_date", "payment_date",
            "jurisdiction", "status", "allow_self_approval", "processed_by",
        ]
        read_only_fields = ["id", "status", "processed_by"]


class PayrollComponentSerializer(serializers.ModelSerializer):
    class Meta:
        model = PayrollComponent
        fields = [
            "id", "code", "name", "category", "amount", "taxable",
            "pensionable", "source_type", "metadata",
        ]
        read_only_fields = fields


class PayrollRunSerializer(serializers.ModelSerializer):
    employee_name = serializers.SerializerMethodField()
    employee_number = serializers.CharField(source="employee.employee_number", read_only=True)
    components = PayrollComponentSerializer(many=True, read_only=True)

    class Meta:
        model = PayrollRun
        fields = [
            "id", "period", "employee", "employee_name", "employee_number", "status",
            "basic_salary", "gross_salary", "taxable_income", "paye",
            "employee_pension", "employee_deductions", "employer_pension",
            "sdl", "wcf", "net_salary", "calculation_breakdown", "calculated_at",
            "components",
        ]
        read_only_fields = fields

    def get_employee_name(self, obj):
        return f"{obj.employee.first_name} {obj.employee.last_name}".strip()


class EmployeeLoanSerializer(serializers.ModelSerializer):
    outstanding_balance = serializers.DecimalField(
        source="outstanding",
        max_digits=14,
        decimal_places=2,
        read_only=True,
    )

    class Meta:
        model = EmployeeLoan
        fields = [
            "id", "employee", "principal", "approved_amount", "monthly_repayment",
            "outstanding", "outstanding_balance", "start_date", "end_date", "reason",
            "status", "approved_by",
        ]
        read_only_fields = ["id", "approved_by", "approved_amount", "outstanding", "status"]


class LoanRepaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = LoanRepayment
        fields = ["id", "loan", "payroll_run", "amount", "effective_date", "actor", "created_at"]
        read_only_fields = fields


class PayrollApprovalSerializer(serializers.ModelSerializer):
    actor_name = serializers.SerializerMethodField()

    class Meta:
        model = PayrollApproval
        fields = ["id", "period", "sequence", "role_code", "status", "actor_name", "comments", "acted_at"]
        read_only_fields = fields

    def get_actor_name(self, obj):
        if not obj.actor:
            return None
        return f"{obj.actor.first_name} {obj.actor.last_name}".strip() or obj.actor.email


class PayrollPaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = PayrollPayment
        fields = [
            "id", "run", "payment_reference", "bank_name", "bank_account",
            "amount", "status", "reconciled_at", "reconciliation_reference",
        ]
        read_only_fields = ["id", "run", "bank_name", "bank_account", "amount"]


class PayrollActionSerializer(serializers.Serializer):
    comments = serializers.CharField(max_length=2000, allow_blank=True, required=False, default="")
