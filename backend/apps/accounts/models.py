from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.core.exceptions import ValidationError
from django.db import models

from apps.core.models import OrganizationOwnedModel, TimeStampedModel, UUIDModel


class CustomUserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError("An email address is required.")
        user = self.model(email=self.normalize_email(email).strip().lower(), **extra_fields)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)
        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superusers must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superusers must have is_superuser=True.")
        return self.create_user(email, password, **extra_fields)


class CustomUser(UUIDModel, TimeStampedModel, AbstractBaseUser, PermissionsMixin):
    email = models.EmailField(unique=True)
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    date_joined = models.DateTimeField(auto_now_add=True)
    objects = CustomUserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["first_name", "last_name"]

    class Meta:
        ordering = ["email"]

    def __str__(self):
        return self.email


class Membership(OrganizationOwnedModel):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INVITED = "invited", "Invited"
        SUSPENDED = "suspended", "Suspended"

    user = models.ForeignKey(CustomUser, on_delete=models.PROTECT, related_name="memberships")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    roles = models.ManyToManyField(
        "permissions.Role",
        through="MembershipRole",
        related_name="memberships",
        blank=True,
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization", "user"], name="unique_organization_membership"),
        ]
        indexes = [
            models.Index(fields=["organization", "status"], name="membership_org_status_idx"),
        ]

    def __str__(self):
        return f"{self.user.email} @ {self.organization}"


class MembershipRole(OrganizationOwnedModel):
    membership = models.ForeignKey(Membership, on_delete=models.CASCADE, related_name="membership_roles")
    role = models.ForeignKey("permissions.Role", on_delete=models.PROTECT, related_name="membership_roles")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["membership", "role"], name="unique_membership_role"),
        ]

    def clean(self):
        super().clean()
        if self.membership_id and self.organization_id != self.membership.organization_id:
            raise ValidationError({"organization": "Must match the membership organization."})
        if self.role_id and self.role.organization_id not in {None, self.organization_id}:
            raise ValidationError({"role": "Role must be global or belong to this organization."})

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)
