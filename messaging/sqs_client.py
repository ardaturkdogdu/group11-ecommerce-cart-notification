"""
MESSAGING LAYER - AWS SQS connection and queue setup (boto3).

* Production: real AWS SQS, credentials from AWS_ACCESS_KEY_ID /
  AWS_SECRET_ACCESS_KEY environment variables.
* Local development: any SQS-compatible emulator (moto_server, ElasticMQ,
  LocalStack) by setting SQS_ENDPOINT_URL.

Two queues are used:
  group11-order-events      main queue
  group11-order-events-dlq  dead-letter queue; a message that fails
                            SQS_MAX_RECEIVE_COUNT times is moved here
"""

import json
import logging
import threading

import boto3
from botocore.config import Config
from django.conf import settings

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_client = None
_queue_urls = {}


def get_client():
    """Return a (cached) boto3 SQS client."""
    global _client
    with _lock:
        if _client is None:
            _client = boto3.client(
                "sqs",
                region_name=settings.AWS_REGION,
                endpoint_url=settings.SQS_ENDPOINT_URL,
                config=Config(retries={"max_attempts": 3, "mode": "standard"},
                              connect_timeout=5, read_timeout=settings.SQS_WAIT_TIME_SECONDS + 10),
            )
        return _client


def reset_client():
    """Forget cached client/URLs (used by tests)."""
    global _client
    with _lock:
        _client = None
        _queue_urls.clear()


def _create_or_update_queue(client, name, attributes):
    """Create the queue, or update its attributes if it already exists.

    (CreateQueue fails with QueueAlreadyExists when an existing queue has
    different attributes, so existing queues are updated instead.)
    """
    try:
        url = client.get_queue_url(QueueName=name)["QueueUrl"]
    except client.exceptions.QueueDoesNotExist:
        return client.create_queue(QueueName=name, Attributes=attributes)["QueueUrl"]
    if attributes:
        client.set_queue_attributes(QueueUrl=url, Attributes=attributes)
    return url


def ensure_queues():
    """Create the dead-letter queue and the main queue (idempotent) and return the main queue URL."""
    client = get_client()
    dlq_url = _create_or_update_queue(
        client, settings.SQS_DLQ_NAME, {"MessageRetentionPeriod": str(14 * 24 * 3600)}
    )
    dlq_arn = client.get_queue_attributes(QueueUrl=dlq_url, AttributeNames=["QueueArn"])[
        "Attributes"]["QueueArn"]
    main_url = _create_or_update_queue(
        client,
        settings.SQS_QUEUE_NAME,
        {
            "VisibilityTimeout": "30",
            "MessageRetentionPeriod": str(4 * 24 * 3600),
            "ReceiveMessageWaitTimeSeconds": str(settings.SQS_WAIT_TIME_SECONDS),
            "RedrivePolicy": json.dumps(
                {"deadLetterTargetArn": dlq_arn, "maxReceiveCount": str(settings.SQS_MAX_RECEIVE_COUNT)}
            ),
        },
    )
    _queue_urls[settings.SQS_QUEUE_NAME] = main_url
    _queue_urls[settings.SQS_DLQ_NAME] = dlq_url
    logger.info("SQS queues ready: %s (DLQ: %s)", main_url, dlq_url)
    return main_url


def get_queue_url(name=None):
    name = name or settings.SQS_QUEUE_NAME
    if name not in _queue_urls:
        ensure_queues()
    return _queue_urls[name]


def queue_stats():
    """Approximate number of messages in the main queue and the DLQ."""
    client = get_client()
    attrs = ["ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible"]
    result = {}
    for label, name in (("main", settings.SQS_QUEUE_NAME), ("dlq", settings.SQS_DLQ_NAME)):
        a = client.get_queue_attributes(QueueUrl=get_queue_url(name), AttributeNames=attrs)["Attributes"]
        result[label] = {
            "queue": name,
            "waiting": int(a.get("ApproximateNumberOfMessages", 0)),
            "in_flight": int(a.get("ApproximateNumberOfMessagesNotVisible", 0)),
        }
    return result
