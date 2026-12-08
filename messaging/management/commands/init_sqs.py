from django.core.management.base import BaseCommand

from messaging.sqs_client import ensure_queues, queue_stats


class Command(BaseCommand):
    help = "Create the SQS main queue and dead-letter queue if they do not exist."

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS(f"Main queue: {ensure_queues()}"))
        self.stdout.write(str(queue_stats()))
