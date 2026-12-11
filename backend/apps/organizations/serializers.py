from rest_framework import serializers

from apps.core.permissions import has_organization_permission
from apps.organizations.models import Organization, OrganizationSettings


class OrganizationTimezoneField(serializers.Field):
    def get_attribute(self, instance):
        return instance

    def to_representation(self, organization):
        return (
            OrganizationSettings.objects.filter(organization_id=organization.pk)
            .values_list("timezone", flat=True)
            .first()
            or "UTC"
        )

    def to_internal_value(self, data):
        value = serializers.CharField(max_length=64, allow_blank=False).run_validation(data)
        return {"timezone": value}


class OrganizationSerializer(serializers.ModelSerializer):
    timezone = OrganizationTimezoneField(source="*")

    class Meta:
        model = Organization
        fields = [
            "id", "name", "slug", "logo", "registration_number",
            "tax_identification_number", "email", "phone", "address",
            "website", "country", "timezone", "currency", "status",
        ]
        read_only_fields = ["id", "slug"]

    def validate_currency(self, value):
        normalized = value.upper()
        if len(normalized) != 3 or not normalized.isalpha():
            raise serializers.ValidationError("Use a three-letter currency code.")
        return normalized

    def update(self, instance, validated_data):
        timezone = validated_data.pop("timezone", None)
        organization = super().update(instance, validated_data)
        if timezone is not None:
            settings, _created = OrganizationSettings.objects.get_or_create(organization=organization)
            settings.timezone = timezone
            settings.save(update_fields=["timezone", "updated_at"])
        return organization

    def get_fields(self):
        fields = super().get_fields()
        membership = getattr(self.context.get("request"), "membership", None)
        if not membership or not has_organization_permission(membership, "organization.manage"):
            fields.pop("registration_number", None)
            fields.pop("tax_identification_number", None)
        return fields
