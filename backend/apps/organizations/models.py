from django.db import models

from apps.core.models import OrganizationOwnedModel, TimeStampedModel, UUIDModel


class Organization(UUIDModel, TimeStampedModel):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"
        ARCHIVED = "archived", "Archived"

    name = models.CharField(max_length=180)
    slug = models.SlugField(max_length=80, unique=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    logo = models.URLField(blank=True)
    registration_number = models.CharField(max_length=100, blank=True)
    tax_identification_number = models.CharField(max_length=100, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=40, blank=True)
    address = models.CharField(max_length=350, blank=True)
    website = models.URLField(blank=True)
    country = models.CharField(max_length=100, blank=True)
    currency = models.CharField(max_length=3, default="USD")

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class OrganizationSettings(OrganizationOwnedModel):
    timezone = models.CharField(max_length=64, default="UTC")
    locale = models.CharField(max_length=16, default="en")
    date_format = models.CharField(max_length=32, default="yyyy-MM-dd")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization"], name="one_settings_per_organization"),
        ]


class TenantBoundModel(OrganizationOwnedModel):
    class Meta:
        abstract = True

    def clean(self):
        super().clean()
        self._validate_related_organizations()

    def save(self, *args, **kwargs):
        self._validate_related_organizations()
        return super().save(*args, **kwargs)

    def _validate_related_organizations(self):
        for field in self._meta.concrete_fields:
            if not isinstance(field, models.ForeignKey) or field.name == "organization":
                continue
            related_id = getattr(self, field.attname)
            related_model = field.remote_field.model
            if related_id is None or not any(
                related_field.name == "organization"
                for related_field in related_model._meta.get_fields()
            ):
                continue
            related_organization_id = (
                related_model._default_manager.filter(pk=related_id)
                .values_list("organization_id", flat=True)
                .first()
            )
            if related_organization_id != self.organization_id:
                from django.core.exceptions import ValidationError

                raise ValidationError({field.name: "Related records must belong to the same organization."})
