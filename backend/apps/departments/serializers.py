from rest_framework import serializers

from apps.core.permissions import has_organization_permission
from apps.departments.models import Branch, Department, JobGrade, Position, WorkLocation
from apps.employees.models import Employee


class DepartmentSerializer(serializers.ModelSerializer):
    parent = serializers.PrimaryKeyRelatedField(
        queryset=Department.objects.all(),
        required=False,
        allow_null=True,
    )
    manager = serializers.PrimaryKeyRelatedField(
        queryset=Employee.objects.all(),
        required=False,
        allow_null=True,
    )
    manager_name = serializers.SerializerMethodField()
    employee_count = serializers.SerializerMethodField()

    class Meta:
        model = Department
        fields = [
            "id", "name", "code", "description", "status", "parent",
            "manager", "manager_name", "employee_count",
        ]
        read_only_fields = ["id"]

    def get_manager_name(self, obj):
        if not obj.manager_id:
            return None
        return " ".join(
            part for part in (obj.manager.first_name, obj.manager.middle_name, obj.manager.last_name) if part
        )

    def get_employee_count(self, obj):
        count = getattr(obj, "employee_count", None)
        return count if count is not None else obj.employees.count()

    def validate(self, attrs):
        organization_id = self.context["request"].organization.pk
        for field in ("parent", "manager"):
            related = attrs.get(field)
            if related and related.organization_id != organization_id:
                raise serializers.ValidationError({field: "The selected record belongs to another organization."})
        parent = attrs.get("parent")
        visited = set()
        while parent is not None:
            if parent.pk == getattr(self.instance, "pk", None) or parent.pk in visited:
                raise serializers.ValidationError({"parent": "A department cannot report to itself or its descendants."})
            visited.add(parent.pk)
            parent = parent.parent
        return attrs


class PositionSerializer(serializers.ModelSerializer):
    department = serializers.PrimaryKeyRelatedField(
        queryset=Department.objects.all(),
        required=False,
        allow_null=True,
    )
    grade = serializers.PrimaryKeyRelatedField(
        queryset=JobGrade.objects.all(),
        required=False,
        allow_null=True,
    )
    reporting_position = serializers.PrimaryKeyRelatedField(
        queryset=Position.objects.all(),
        required=False,
        allow_null=True,
    )

    class Meta:
        model = Position
        fields = [
            "id", "title", "code", "department", "description",
            "required_qualifications", "responsibilities", "grade",
            "reporting_position", "status",
        ]
        read_only_fields = ["id"]

    def validate(self, attrs):
        organization_id = self.context["request"].organization.pk
        for field in ("department", "grade", "reporting_position"):
            related = attrs.get(field)
            if related and related.organization_id != organization_id:
                raise serializers.ValidationError({field: "The selected record belongs to another organization."})
        reporting_position = attrs.get(
            "reporting_position",
            getattr(self.instance, "reporting_position", None),
        )
        visited = set()
        while reporting_position is not None:
            if reporting_position.pk == getattr(self.instance, "pk", None) or reporting_position.pk in visited:
                raise serializers.ValidationError(
                    {"reporting_position": "A position cannot report to itself or its descendants."}
                )
            visited.add(reporting_position.pk)
            reporting_position = reporting_position.reporting_position
        return attrs


class JobGradeSerializer(serializers.ModelSerializer):
    minimum_salary = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=0,
        required=False,
        allow_null=True,
    )
    maximum_salary = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=0,
        required=False,
        allow_null=True,
    )

    class Meta:
        model = JobGrade
        fields = [
            "id", "code", "name", "description", "minimum_salary",
            "maximum_salary", "status",
        ]
        read_only_fields = ["id"]

    def get_fields(self):
        fields = super().get_fields()
        request = self.context.get("request")
        membership = getattr(request, "membership", None)
        if not membership or not has_organization_permission(membership, "employee.compensation.manage"):
            fields.pop("minimum_salary", None)
            fields.pop("maximum_salary", None)
        return fields

    def to_internal_value(self, data):
        if any(field in data for field in ("minimum_salary", "maximum_salary")):
            membership = getattr(self.context.get("request"), "membership", None)
            if not membership or not has_organization_permission(membership, "employee.compensation.manage"):
                raise serializers.ValidationError({"salary": "You do not have permission to manage salary references."})
        return super().to_internal_value(data)

    def validate(self, attrs):
        minimum = attrs.get("minimum_salary", getattr(self.instance, "minimum_salary", None))
        maximum = attrs.get("maximum_salary", getattr(self.instance, "maximum_salary", None))
        if minimum is not None and maximum is not None and minimum > maximum:
            raise serializers.ValidationError({"maximum_salary": "Maximum salary must be at least the minimum salary."})
        return attrs


class BranchSerializer(serializers.ModelSerializer):
    manager = serializers.PrimaryKeyRelatedField(
        queryset=Employee.objects.all(),
        required=False,
        allow_null=True,
    )
    manager_name = serializers.SerializerMethodField()

    class Meta:
        model = Branch
        fields = ["id", "name", "code", "address", "email", "phone", "manager", "manager_name", "status"]
        read_only_fields = ["id"]

    def get_manager_name(self, obj):
        if not obj.manager_id:
            return None
        return " ".join(part for part in (obj.manager.first_name, obj.manager.last_name) if part)

    def validate_manager(self, manager):
        if manager and manager.organization_id != self.context["request"].organization.pk:
            raise serializers.ValidationError("The manager belongs to another organization.")
        return manager


class WorkLocationSerializer(serializers.ModelSerializer):
    branch = serializers.PrimaryKeyRelatedField(
        queryset=Branch.objects.all(),
        required=False,
        allow_null=True,
    )

    class Meta:
        model = WorkLocation
        fields = ["id", "name", "kind", "address", "branch", "status"]
        read_only_fields = ["id"]

    def validate(self, attrs):
        branch = attrs.get("branch")
        if branch and branch.organization_id != self.context["request"].organization.pk:
            raise serializers.ValidationError({"branch": "The branch belongs to another organization."})
        kind = attrs.get("kind", getattr(self.instance, "kind", None))
        effective_branch = branch if "branch" in attrs else getattr(self.instance, "branch", None)
        if kind == WorkLocation.Kind.BRANCH and effective_branch is None:
            raise serializers.ValidationError({"branch": "Select the branch for a branch work location."})
        return attrs
