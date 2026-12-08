"""
MESSAGING LAYER - consumer side (long-polling worker).

Flow for every message:
  receive (long polling) -> parse JSON -> dispatch to handler -> delete message
If the handler raises, the message is NOT deleted: after the visibility timeout
SQS delivers it again, and after SQS_MAX_RECEIVE_COUNT failures SQS moves it
to the dead-letter queue.
"""

import json
import logging
import threading
import time

from django.conf import settings
from django.db import close_old_connections

from .handlers import dispatch
from .publisher import flush_outbox
from .sqs_client import get_client, get_queue_url

logger = logging.getLogger(__name__)


def process_message(message):
    """Handle one SQS message. Returns True if it was processed and deleted."""
    message_id = message["MessageId"]
    try:
        body = json.loads(message["Body"])
        dispatch(body["event_type"], body["data"], message_id)
    except Exception:
        receive_count = message.get("Attributes", {}).get("ApproximateReceiveCount", "?")
        logger.exception("Failed to process message %s (receive count %s); will be retried",
                         message_id, receive_count)
        return False

    get_client().delete_message(QueueUrl=get_queue_url(), ReceiptHandle=message["ReceiptHandle"])
    logger.info("Consumed %s MessageId=%s", body["event_type"], message_id)
    return True


def poll_once(max_messages=10, wait_time=None):
    """Receive up to max_messages and process them. Returns number processed successfully."""
    wait = settings.SQS_WAIT_TIME_SECONDS if wait_time is None else wait_time
    response = get_client().receive_message(
        QueueUrl=get_queue_url(),
        MaxNumberOfMessages=max_messages,
        WaitTimeSeconds=wait,
        AttributeNames=["ApproximateReceiveCount"],
        MessageAttributeNames=["All"],
    )
    messages = response.get("Messages", [])
    return sum(1 for m in messages if process_message(m))


def run_forever(stop_event=None):
    stop_event = stop_event or threading.Event()
    logger.info("SQS consumer started on queue %s", settings.SQS_QUEUE_NAME)
    while not stop_event.is_set():
        close_old_connections()
        try:
            flush_outbox()
            poll_once()
        except Exception:
            logger.exception("Consumer loop error; retrying in 5 seconds")
            time.sleep(5)
        finally:
            close_old_connections()


_thread = None


def start_background_consumer():
    """Start the consumer in a daemon thread (used on single-process free hosting)."""
    global _thread
    if _thread and _thread.is_alive():
        return _thread
    _thread = threading.Thread(target=run_forever, name="sqs-consumer", daemon=True)
    _thread.start()
    return _thread
