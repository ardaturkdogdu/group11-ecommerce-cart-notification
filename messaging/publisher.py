"""
MESSAGING LAYER - producer side.

Uses the *transactional outbox* pattern:
 1. publish_event() stores an OutboxEvent row in the SAME database transaction
    as the order change (so an order can never exist without its event).
 2. After the transaction commits, the event is sent to AWS SQS.
 3. If SQS is unreachable the row stays FAILED and flush_outbox() retries it
    (called by the consumer loop and by `manage.py flush_outbox`).
"""

import json
import logging
import uuid

from django.db import transaction
from django.utils import timezone

from store.models import OutboxEvent

from .sqs_client import get_client, get_queue_url

logger = logging.getLogger(__name__)

MAX_PUBLISH_ATTEMPTS = 10


def publish_event(event_type, payload):
    """Record the event and schedule sending it to SQS when the transaction commits."""
    event = OutboxEvent.objects.create(event_type=event_type, payload=payload)
    transaction.on_commit(lambda: send_outbox_event(event.pk))
    return event


def build_message_body(event):
    return json.dumps(
        {
            "event_id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"group11/outbox/{event.pk}")),
            "event_type": event.event_type,
            "occurred_at": event.created_at.isoformat(),
            "data": event.payload,
        }
    )


def send_outbox_event(event_id):
    """Send one outbox event to SQS. Returns True on success."""
    event = OutboxEvent.objects.get(pk=event_id)
    if event.status == OutboxEvent.Status.SENT:
        return True
    event.attempts += 1
    try:
        response = get_client().send_message(
            QueueUrl=get_queue_url(),
            MessageBody=build_message_body(event),
            MessageAttributes={
                "event_type": {"DataType": "String", "StringValue": event.event_type},
                "source": {"DataType": "String", "StringValue": "group11-api"},
            },
        )
    except Exception as exc:  # network error, wrong credentials, throttling ...
        event.status = OutboxEvent.Status.FAILED
        event.last_error = f"{type(exc).__name__}: {exc}"[:2000]
        event.save(update_fields=["status", "attempts", "last_error"])
        logger.warning("Could not publish %s (attempt %s): %s", event, event.attempts, exc)
        return False

    event.status = OutboxEvent.Status.SENT
    event.sqs_message_id = response["MessageId"]
    event.sent_at = timezone.now()
    event.last_error = ""
    event.save(update_fields=["status", "attempts", "sqs_message_id", "sent_at", "last_error"])
    logger.info("Published %s -> SQS MessageId=%s", event.event_type, event.sqs_message_id)
    return True


def flush_outbox(limit=50):
    """Retry events that were not delivered yet. Returns the number sent."""
    pending = OutboxEvent.objects.filter(
        status__in=[OutboxEvent.Status.PENDING, OutboxEvent.Status.FAILED],
        attempts__lt=MAX_PUBLISH_ATTEMPTS,
    ).values_list("pk", flat=True)[:limit]
    return sum(1 for pk in list(pending) if send_outbox_event(pk))
