from django.core.management.base import BaseCommand

from apps.leaves.models import LeaveType
from apps.organizations.models import Organization


DEFAULT_TYPES = [
    ("Annual Leave", "annual", "Annual leave. Configure entitlement and accrual according to approved policy."),
    ("Sick Leave", "sick", "Sick leave. Configure eligibility and evidence requirements according to approved policy."),
    ("Maternity Leave", "maternity", "Maternity leave. Configure entitlement and eligibility according to approved policy."),
    ("Paternity Leave", "paternity", "Paternity leave. Configure entitlement and eligibility according to approved policy."),
    ("Compassionate Leave", "compassionate", "Compassionate leave. Configure entitlement according to approved policy."),
    ("Unpaid Leave", "unpaid", "Unpaid leave. Configure approval and eligibility policy."),
    ("Study Leave", "study", "Study leave. Configure entitlement and eligibility according to approved policy."),
    ("Special Leave", "special", "Special leave. Configure entitlement and eligibility according to approved policy."),
]


class Command(BaseCommand):
    help = "Create configurable leave type categories for organizations that do not already have them."

    def add_arguments(self, parser):
        parser.add_argument("--organization", help="Limit creation to an organization UUID.")

    def handle(self, *args, **options):
        organizations = Organization.objects.filter(status=Organization.Status.ACTIVE)
        if options["organization"]:
            organizations = organizations.filter(pk=options["organization"])
        created = 0
        for organization in organizations.iterator():
            for name, code, description in DEFAULT_TYPES:
                _leave_type, was_created = LeaveType.objects.get_or_create(
                    organization=organization,
                    code=code,
                    defaults={
                        "name": name,
                        "description": description,
                        "is_paid": code not in {"unpaid"},
                        "annual_entitlement": 0,
                        "accrual_method": LeaveType.AccrualMethod.CUSTOM,
                        "status": LeaveType.Status.ACTIVE,
                    },
                )
                created += int(was_created)
        self.stdout.write(self.style.SUCCESS(f"Created {created} configurable leave type(s)."))
