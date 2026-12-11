from datetime import date
from pathlib import PurePath

from rest_framework import serializers

from apps.core.permissions import has_organization_permission
from apps.departments.models import Branch, Department, Position, WorkLocation
from apps.employees.models import (
    ContractExpiryNotification,
    Employee,
    EmployeeAddress,
    EmployeeContact,
    EmployeeDocument,
    EmployeeEmergencyContact,
    EmployeeHistory,
    EmploymentContract,
)


class EmployeeContactSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmployeeContact
        fields = ["kind", "value", "is_primary"]

    def validate(self, attrs):
        value = attrs["value"].strip()
        if attrs["kind"] in {EmployeeContact.Kind.PERSONAL_EMAIL, EmployeeContact.Kind.WORK_EMAIL}:
            attrs["value"] = serializers.EmailField().run_validation(value)
        elif not value:
            raise serializers.ValidationError({"value": "This field may not be blank."})
        else:
            attrs["value"] = value
        return attrs


class EmployeeAddressSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmployeeAddress
        fields = [
            "kind",
            "line_1",
            "line_2",
            "city",
            "region",
            "postal_code",
            "country_code",
            "is_primary",
        ]

    def validate_country_code(self, value):
        normalized = value.upper()
        if len(normalized) != 2 or not normalized.isalpha():
            raise serializers.ValidationError("Use a two-letter country code.")
        return normalized


class EmployeeEmergencyContactSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmployeeEmergencyContact
        fields = ["name", "relationship", "phone", "email", "address", "priority"]


class EmployeeDocumentSerializer(serializers.ModelSerializer):
    download_url = serializers.SerializerMethodField()

    class Meta:
        model = EmployeeDocument
        fields = ["id", "document_type", "name", "mime_type", "contract", "created_at", "download_url"]
        read_only_fields = fields

    def get_download_url(self, obj):
        if not obj.file:
            return None
        return f"/api/v1/employees/{obj.employee_id}/documents/{obj.pk}/download/"


class EmploymentContractSerializer(serializers.ModelSerializer):
    employee_name = serializers.SerializerMethodField()

    class Meta:
        model = EmploymentContract
        fields = [
            "id",
            "employee",
            "employee_name",
            "contract_type",
            "status",
            "start_date",
            "end_date",
            "renewed_from",
        ]
        read_only_fields = ["id", "employee", "employee_name", "renewed_from"]

    def get_employee_name(self, obj):
        return " ".join(part for part in (obj.employee.first_name, obj.employee.middle_name, obj.employee.last_name) if part)

    def validate(self, attrs):
        start_date = attrs.get("start_date", getattr(self.instance, "start_date", None))
        end_date = attrs.get("end_date", getattr(self.instance, "end_date", None))
        if start_date and end_date and end_date < start_date:
            raise serializers.ValidationError({"end_date": "Contract end date cannot be before its start date."})
        if self.instance is None and attrs.get("status", EmploymentContract.Status.DRAFT) not in {
            EmploymentContract.Status.DRAFT,
            EmploymentContract.Status.ACTIVE,
        }:
            raise serializers.ValidationError({"status": "New contracts must be draft or active."})
        return attrs


class EmployeeListSerializer(serializers.ModelSerializer):
    department = serializers.CharField(source="department.name", read_only=True, allow_null=True)
    department_id = serializers.UUIDField(read_only=True, allow_null=True)
    position = serializers.CharField(source="position.title", read_only=True, allow_null=True)
    position_id = serializers.UUIDField(read_only=True, allow_null=True)
    branch = serializers.CharField(source="branch.name", read_only=True, allow_null=True)
    branch_id = serializers.UUIDField(read_only=True, allow_null=True)
    work_location_detail = serializers.CharField(source="work_location_record.name", read_only=True, allow_null=True)
    work_location_id = serializers.UUIDField(source="work_location_record_id", read_only=True, allow_null=True)
    manager_id = serializers.UUIDField(read_only=True, allow_null=True)
    manager = serializers.SerializerMethodField()
    full_name = serializers.SerializerMethodField()
    email = serializers.SerializerMethodField()
    phone = serializers.SerializerMethodField()
    profile_photo_url = serializers.SerializerMethodField()

    class Meta:
        model = Employee
        fields = [
            "id",
            "employee_number",
            "first_name",
            "middle_name",
            "last_name",
            "preferred_name",
            "full_name",
            "department",
            "department_id",
            "position",
            "position_id",
            "branch",
            "branch_id",
            "work_location_detail",
            "work_location_id",
            "manager",
            "manager_id",
            "employment_type",
            "status",
            "hire_date",
            "email",
            "phone",
            "profile_photo_url",
        ]
        read_only_fields = fields

    def _may_read_contact(self):
        membership = getattr(self.context.get("request"), "membership", None)
        return bool(
            membership
            and has_organization_permission(membership, "employee.read.contact")
        )

    def get_full_name(self, obj):
        return " ".join(part for part in (obj.first_name, obj.middle_name, obj.last_name) if part)

    def get_manager(self, obj):
        if not obj.manager_id:
            return None
        return " ".join(part for part in (obj.manager.first_name, obj.manager.middle_name, obj.manager.last_name) if part)

    def _contact_value(self, obj, kinds):
        if not self._may_read_contact():
            return None
        contact = next(
            (item for item in obj.contacts.all() if item.kind in kinds and item.is_primary),
            None,
        )
        if contact is None:
            contact = next((item for item in obj.contacts.all() if item.kind in kinds), None)
        return contact.value if contact else None

    def get_email(self, obj):
        return self._contact_value(obj, {EmployeeContact.Kind.WORK_EMAIL, EmployeeContact.Kind.PERSONAL_EMAIL})

    def get_phone(self, obj):
        return self._contact_value(obj, {EmployeeContact.Kind.MOBILE, EmployeeContact.Kind.PHONE})

    def get_profile_photo_url(self, obj):
        if not obj.profile_photo:
            return None
        return f"/api/v1/employees/{obj.pk}/photo/"


class EmployeeDetailSerializer(EmployeeListSerializer):
    contacts = EmployeeContactSerializer(many=True, read_only=True)
    addresses = EmployeeAddressSerializer(many=True, read_only=True)
    emergency_contacts = EmployeeEmergencyContactSerializer(many=True, read_only=True)
    documents = EmployeeDocumentSerializer(many=True, read_only=True)
    contracts = EmploymentContractSerializer(source="employment_contracts", many=True, read_only=True)
    national_identification_number = serializers.CharField(read_only=True)
    date_of_birth = serializers.DateField(read_only=True)
    salary = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True, allow_null=True)

    class Meta(EmployeeListSerializer.Meta):
        fields = EmployeeListSerializer.Meta.fields + [
            "date_of_birth",
            "gender",
            "nationality",
            "marital_status",
            "national_identification_number",
            "work_location",
            "salary",
            "salary_currency",
            "contacts",
            "addresses",
            "emergency_contacts",
            "documents",
            "contracts",
        ]

    def get_fields(self):
        fields = super().get_fields()
        membership = getattr(self.context.get("request"), "membership", None)
        if not membership or not has_organization_permission(membership, "employee.read.sensitive"):
            for name in ("date_of_birth", "gender", "nationality", "marital_status", "national_identification_number", "addresses", "emergency_contacts"):
                fields.pop(name, None)
        if not membership or not (
            has_organization_permission(membership, "employee.documents.manage")
            or has_organization_permission(membership, "employee.documents.read")
        ):
            fields.pop("documents", None)
        if not membership or not (
            has_organization_permission(membership, "employee.contracts.manage")
            or has_organization_permission(membership, "employee.contracts.read")
        ):
            fields.pop("contracts", None)
        if not membership or not has_organization_permission(membership, "employee.compensation.manage"):
            fields.pop("salary", None)
            fields.pop("salary_currency", None)
        return fields


class EmployeeWriteSerializer(serializers.ModelSerializer):
    contacts = EmployeeContactSerializer(many=True, required=False)
    addresses = EmployeeAddressSerializer(many=True, required=False)
    emergency_contacts = EmployeeEmergencyContactSerializer(many=True, required=False)
    department = serializers.PrimaryKeyRelatedField(
        queryset=Department.objects.all(),
        required=False,
        allow_null=True,
    )
    position = serializers.PrimaryKeyRelatedField(
        queryset=Position.objects.all(),
        required=False,
        allow_null=True,
    )
    manager = serializers.PrimaryKeyRelatedField(
        queryset=Employee.objects.all(),
        required=False,
        allow_null=True,
    )
    branch = serializers.PrimaryKeyRelatedField(
        queryset=Branch.objects.all(),
        required=False,
        allow_null=True,
    )
    work_location_record = serializers.PrimaryKeyRelatedField(
        queryset=WorkLocation.objects.all(),
        required=False,
        allow_null=True,
    )
    national_identification_number = serializers.CharField(
        write_only=True,
        required=False,
        allow_blank=True,
        max_length=80,
    )
    change_reason = serializers.CharField(write_only=True, required=False, allow_blank=False, max_length=500)
    initial_contract = EmploymentContractSerializer(write_only=True, required=False)
    salary = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        required=False,
        allow_null=True,
        min_value=0,
    )

    class Meta:
        model = Employee
        fields = [
            "id",
            "employee_number",
            "first_name",
            "middle_name",
            "last_name",
            "preferred_name",
            "date_of_birth",
            "gender",
            "nationality",
            "marital_status",
            "national_identification_number",
            "hire_date",
            "employment_type",
            "work_location",
            "salary",
            "salary_currency",
            "change_reason",
            "initial_contract",
            "status",
            "terminated_at",
            "department",
            "position",
            "manager",
            "branch",
            "work_location_record",
            "contacts",
            "addresses",
            "emergency_contacts",
        ]
        read_only_fields = ["id", "terminated_at"]

    def get_fields(self):
        fields = super().get_fields()
        membership = getattr(self.context.get("request"), "membership", None)
        if not membership or not has_organization_permission(membership, "employee.read.sensitive"):
            for name in ("date_of_birth", "gender", "nationality", "marital_status", "national_identification_number", "addresses", "emergency_contacts"):
                fields.pop(name, None)
        if not membership or not has_organization_permission(membership, "employee.compensation.manage"):
            fields.pop("salary", None)
            fields.pop("salary_currency", None)
        return fields

    def to_internal_value(self, data):
        forbidden = {"terminated_at"}.intersection(data)
        if self.instance and "status" in data:
            forbidden.add("status")
        if forbidden:
            raise serializers.ValidationError(
                {"status": "Use the dated employment status action to change employee status."}
            )
        restricted = {
            name: "You do not have permission to change this field."
            for name in data
            if name in {
                "date_of_birth",
                "gender",
                "nationality",
                "marital_status",
                "national_identification_number",
                "addresses",
                "emergency_contacts",
                "salary",
                "salary_currency",
            }
            and name not in self.fields
        }
        if restricted:
            raise serializers.ValidationError(restricted)
        return super().to_internal_value(data)

    def create(self, validated_data):
        validated_data.pop("change_reason", None)
        initial_contract = validated_data.pop("initial_contract", None)
        contacts = validated_data.pop("contacts", [])
        addresses = validated_data.pop("addresses", [])
        emergency_contacts = validated_data.pop("emergency_contacts", [])
        employee = Employee.objects.create(**validated_data)
        self._replace_related(employee, "contacts", EmployeeContact, contacts)
        self._replace_related(employee, "addresses", EmployeeAddress, addresses)
        self._replace_related(employee, "emergency_contacts", EmployeeEmergencyContact, emergency_contacts)
        if initial_contract:
            EmploymentContract.objects.create(
                organization=employee.organization,
                employee=employee,
                **initial_contract,
            )
        return employee

    def update(self, instance, validated_data):
        validated_data.pop("change_reason", None)
        contacts = validated_data.pop("contacts", None)
        addresses = validated_data.pop("addresses", None)
        emergency_contacts = validated_data.pop("emergency_contacts", None)
        employee = super().update(instance, validated_data)
        if contacts is not None:
            self._replace_related(employee, "contacts", EmployeeContact, contacts)
        if addresses is not None:
            self._replace_related(employee, "addresses", EmployeeAddress, addresses)
        if emergency_contacts is not None:
            self._replace_related(employee, "emergency_contacts", EmployeeEmergencyContact, emergency_contacts)
        return employee

    @staticmethod
    def _replace_related(employee, relation, model, records):
        getattr(employee, relation).all().delete()
        model.objects.bulk_create(
            [
                model(
                    organization=employee.organization,
                    employee=employee,
                    **record,
                )
                for record in records
            ]
        )

    def validate_date_of_birth(self, value):
        if value and value >= date.today():
            raise serializers.ValidationError("Date of birth must be in the past.")
        return value

    def validate_salary_currency(self, value):
        normalized = value.upper()
        if normalized and (len(normalized) != 3 or not normalized.isalpha()):
            raise serializers.ValidationError("Use a three-letter currency code.")
        return normalized

    def validate(self, attrs):
        organization_id = self.context["request"].organization.pk
        for field in ("department", "position", "manager", "branch", "work_location_record"):
            related = attrs.get(field)
            if related is not None and related.organization_id != organization_id:
                raise serializers.ValidationError(
                    {field: "The selected record does not belong to this organization."}
                )

        manager = attrs.get("manager")
        visited = set()
        while manager is not None:
            if manager.pk == getattr(self.instance, "pk", None) or manager.pk in visited:
                raise serializers.ValidationError(
                    {"manager": "An employee cannot report to themselves or their descendants."}
                )
            visited.add(manager.pk)
            manager = manager.manager

        work_location = attrs.get(
            "work_location_record",
            getattr(self.instance, "work_location_record", None),
        )
        branch = attrs.get("branch", getattr(self.instance, "branch", None))
        if work_location and work_location.branch_id and (
            branch is None or work_location.branch_id != branch.pk
        ):
            raise serializers.ValidationError(
                {"work_location_record": "The selected work location belongs to another branch."}
            )

        department = attrs.get("department", getattr(self.instance, "department", None))
        position = attrs.get("position", getattr(self.instance, "position", None))
        if position and position.department_id and (
            department is None or position.department_id != department.pk
        ):
            raise serializers.ValidationError(
                {"position": "The position must belong to the selected department."}
            )
        salary = attrs.get("salary", getattr(self.instance, "salary", None))
        currency = attrs.get("salary_currency", getattr(self.instance, "salary_currency", ""))
        if salary is not None and not currency:
            raise serializers.ValidationError(
                {"salary_currency": "Provide a currency code with compensation."}
            )
        if salary is None and "salary" in attrs and "salary_currency" not in attrs:
            attrs["salary_currency"] = ""
        if self.instance is None and attrs.get("status", Employee.Status.ACTIVE) in {
            Employee.Status.TERMINATED,
            Employee.Status.RESIGNED,
            Employee.Status.RETIRED,
        }:
            raise serializers.ValidationError(
                {"status": "Register the employee before recording an end-of-employment status."}
            )
        if self.instance and any(
            field in attrs and getattr(self.instance, f"{field}_id" if field in {"department", "position"} else field)
            != (attrs[field].pk if field in {"department", "position"} and attrs[field] else attrs[field])
            for field in (
                "department",
                "position",
                "salary",
                "manager",
                "branch",
                "work_location_record",
                "work_location",
            )
        ) and not attrs.get("change_reason"):
            raise serializers.ValidationError(
                {"change_reason": "Provide a reason for organizational assignment or compensation changes."}
            )
        return attrs


class EmployeeHistorySerializer(serializers.ModelSerializer):
    actor_name = serializers.SerializerMethodField()

    class Meta:
        model = EmployeeHistory
        fields = ["id", "event_type", "effective_date", "reason", "changes", "actor_name", "created_at"]
        read_only_fields = fields

    def get_fields(self):
        fields = super().get_fields()
        return fields

    def to_representation(self, instance):
        data = super().to_representation(instance)
        membership = getattr(self.context.get("request"), "membership", None)
        if (
            instance.event_type == EmployeeHistory.EventType.COMPENSATION_CHANGE
            and (not membership or not has_organization_permission(membership, "employee.compensation.manage"))
        ):
            data.pop("changes", None)
            data.pop("reason", None)
        return data

    def get_actor_name(self, obj):
        return f"{obj.actor.first_name} {obj.actor.last_name}".strip()


class ContractExpiryNotificationSerializer(serializers.ModelSerializer):
    employee_id = serializers.UUIDField(source="contract.employee_id", read_only=True)
    employee_name = serializers.SerializerMethodField()
    employee_number = serializers.CharField(source="contract.employee.employee_number", read_only=True)

    class Meta:
        model = ContractExpiryNotification
        fields = ["id", "employee_id", "employee_name", "employee_number", "expected_end_date", "days_before", "read_at", "created_at"]
        read_only_fields = fields

    def get_employee_name(self, obj):
        employee = obj.contract.employee
        return " ".join(part for part in (employee.first_name, employee.middle_name, employee.last_name) if part)
