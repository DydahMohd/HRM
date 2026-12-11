from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.employees.models import ContractExpiryNotification, EmploymentContract


class Command(BaseCommand):
    help = "Create in-app notifications for active contracts approaching their end date."

    def add_arguments(self, parser):
        parser.add_argument(
            "--days",
            default="30,7,1",
            help="Comma-separated notice windows before expiry (default: 30,7,1).",
        )

    def handle(self, *args, **options):
        try:
            days_before_values = sorted(
                {
                    int(value.strip())
                    for value in options["days"].split(",")
                    if value.strip()
                }
            )
        except ValueError as exc:
            raise CommandError("--days must contain positive integers.") from exc
        if not days_before_values or any(value < 1 or value > 365 for value in days_before_values):
            raise CommandError("--days must contain values between 1 and 365.")

        today = timezone.localdate()
        created_count = 0
        for days_before in days_before_values:
            expiry_date = today + timedelta(days=days_before)
            contracts = EmploymentContract.objects.filter(
                status=EmploymentContract.Status.ACTIVE,
                end_date=expiry_date,
            ).select_related("employee")
            for contract in contracts.iterator():
                _notification, created = ContractExpiryNotification.objects.get_or_create(
                    organization_id=contract.organization_id,
                    contract=contract,
                    days_before=days_before,
                    defaults={"expected_end_date": contract.end_date},
                )
                created_count += int(created)
        self.stdout.write(self.style.SUCCESS(f"Created {created_count} contract expiry notification(s)."))
