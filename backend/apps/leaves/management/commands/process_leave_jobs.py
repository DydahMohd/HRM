from datetime import date

from django.core.management.base import BaseCommand, CommandError

from apps.leaves.services import run_leave_accruals, run_leave_notifications


class Command(BaseCommand):
    help = "Idempotently accrue configured leave balances and create leave notifications."

    def add_arguments(self, parser):
        parser.add_argument("--as-of", help="Run using an explicit YYYY-MM-DD date.")
        parser.add_argument("--organization", help="Limit processing to an organization UUID.")

    def handle(self, *args, **options):
        as_of = None
        if options["as_of"]:
            try:
                as_of = date.fromisoformat(options["as_of"])
            except ValueError as exc:
                raise CommandError("--as-of must use YYYY-MM-DD.") from exc

        organization = None
        if options["organization"]:
            from apps.organizations.models import Organization

            try:
                organization = Organization.objects.get(pk=options["organization"])
            except (Organization.DoesNotExist, ValueError) as exc:
                raise CommandError("--organization must be an existing organization UUID.") from exc

        accrued = run_leave_accruals(organization=organization, as_of=as_of)
        notifications = run_leave_notifications(as_of=as_of, organization=organization)
        self.stdout.write(
            self.style.SUCCESS(
                f"Created {accrued} leave balance accrual entr(y/ies) and {notifications} notification(s)."
            )
        )
