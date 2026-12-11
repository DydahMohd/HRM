from getpass import getpass

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.models import CustomUser, Membership, MembershipRole
from apps.organizations.models import Organization, OrganizationSettings
from apps.permissions.models import Role


class Command(BaseCommand):
    help = "Create an organization and its first Super Administrator membership."

    def add_arguments(self, parser):
        parser.add_argument("--name", required=True)
        parser.add_argument("--slug", required=True)
        parser.add_argument("--admin-email", required=True)
        parser.add_argument("--admin-first-name", default="Organization")
        parser.add_argument("--admin-last-name", default="Administrator")

    @transaction.atomic
    def handle(self, *args, **options):
        email = options["admin_email"].strip().lower()
        if Organization.objects.filter(slug=options["slug"]).exists():
            raise CommandError("An organization with that slug already exists.")
        if CustomUser.objects.filter(email__iexact=email).exists():
            raise CommandError("That email already belongs to a user; use a separate account for this bootstrap.")

        password = getpass("Initial administrator password: ")
        confirmation = getpass("Confirm password: ")
        if password != confirmation:
            raise CommandError("Passwords do not match.")

        user = CustomUser(
            email=email,
            first_name=options["admin_first_name"],
            last_name=options["admin_last_name"],
        )
        try:
            validate_password(password, user=user)
        except ValidationError as exc:
            raise CommandError("; ".join(exc.messages)) from exc

        user.set_password(password)
        user.save()
        organization = Organization.objects.create(name=options["name"], slug=options["slug"])
        OrganizationSettings.objects.create(organization=organization)
        membership = Membership.objects.create(organization=organization, user=user)
        role = Role.objects.get(code="super_administrator")
        MembershipRole.objects.create(organization=organization, membership=membership, role=role)

        self.stdout.write(self.style.SUCCESS(
            f"Created organization '{organization.slug}' and administrator membership for {user.email}."
        ))
