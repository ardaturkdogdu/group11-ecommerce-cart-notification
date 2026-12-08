from django.core.management.base import BaseCommand

from messaging.publisher import flush_outbox


class Command(BaseCommand):
    help = "Re-send order events that could not be published to SQS."

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS(f"{flush_outbox()} event(s) published."))
