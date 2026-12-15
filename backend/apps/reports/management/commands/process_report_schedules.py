from django.core.management.base import BaseCommand

from apps.reports.scheduler import process_due_schedules


class Command(BaseCommand):
    help = "Generate due scheduled HR report results for in-app retrieval."

    def handle(self, *args, **options):
        count = process_due_schedules()
        self.stdout.write(self.style.SUCCESS(f"Processed {count} scheduled report(s)."))
