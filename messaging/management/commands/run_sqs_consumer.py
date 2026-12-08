from django.core.management.base import BaseCommand

from messaging.consumer import run_forever
from messaging.sqs_client import ensure_queues


class Command(BaseCommand):
    help = "Run the AWS SQS order-event consumer (long polling)."

    def handle(self, *args, **options):
        url = ensure_queues()
        self.stdout.write(self.style.SUCCESS(f"Listening on {url} (Ctrl+C to stop)"))
        try:
            run_forever()
        except KeyboardInterrupt:
            self.stdout.write("Consumer stopped.")
