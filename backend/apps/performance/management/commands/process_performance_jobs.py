from datetime import date

from django.core.management.base import BaseCommand, CommandError

from apps.organizations.models import Organization
from apps.performance.services import (
    process_performance_evidence_retention,
    run_performance_notifications,
)


class Command(BaseCommand):
    help = "Idempotently create performance reminders/escalations and process evidence retention."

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
            try:
                organization = Organization.objects.get(pk=options["organization"])
            except (Organization.DoesNotExist, ValueError) as exc:
                raise CommandError("--organization must be an existing organization UUID.") from exc

        notifications = run_performance_notifications(as_of=as_of, organization=organization)
        processed = process_performance_evidence_retention(as_of=as_of, organization=organization)
        self.stdout.write(
            self.style.SUCCESS(
                f"Created {notifications} in-app performance notification(s) and processed {processed} evidence record(s)."
            )
        )
