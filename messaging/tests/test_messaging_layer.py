"""Messaging layer tests against an in-memory AWS SQS (moto)."""

import json
import os
from decimal import Decimal
from unittest import mock

from django.test import TestCase, override_settings
from moto import mock_aws

from messaging import consumer, events, publisher, sqs_client
from store import services
from store.models import Notification, Order, OutboxEvent, Product


@override_settings(SQS_ENDPOINT_URL=None, AWS_REGION="eu-central-1", SQS_WAIT_TIME_SECONDS=0)
class MessagingLayerTests(TestCase):
    def setUp(self):
        os.environ.update(AWS_ACCESS_KEY_ID="testing", AWS_SECRET_ACCESS_KEY="testing")
        self.aws = mock_aws()
        self.aws.start()
        sqs_client.reset_client()
        sqs_client.ensure_queues()
        self.customer, _ = services.get_or_create_customer("Moqbel", "moqbel@example.com")
        self.product = Product.objects.create(name="Watch", price=Decimal("10.00"), stock=10)
        services.add_to_cart(self.customer.pk, self.product.pk, 2)
        self.order = services.checkout(self.customer.pk, "Ataturk Blv. No:1 Ankara")

    def tearDown(self):
        self.aws.stop()
        sqs_client.reset_client()

    def _publish_placed(self):
        with self.captureOnCommitCallbacks(execute=True):
            return publisher.publish_event(events.ORDER_PLACED, events.order_placed_payload(self.order))

    def _receive_raw(self):
        return sqs_client.get_client().receive_message(
            QueueUrl=sqs_client.get_queue_url(), MaxNumberOfMessages=10,
            AttributeNames=["ApproximateReceiveCount"], MessageAttributeNames=["All"])["Messages"]

    def test_queues_created_with_dead_letter_policy(self):
        attrs = sqs_client.get_client().get_queue_attributes(
            QueueUrl=sqs_client.get_queue_url(), AttributeNames=["RedrivePolicy"])["Attributes"]
        policy = json.loads(attrs["RedrivePolicy"])
        self.assertIn("group11-order-events-dlq", policy["deadLetterTargetArn"])
        self.assertEqual(int(policy["maxReceiveCount"]), 3)

    def test_publish_sends_message_after_commit(self):
        event = self._publish_placed()
        event.refresh_from_db()
        self.assertEqual(event.status, OutboxEvent.Status.SENT)
        self.assertTrue(event.sqs_message_id)
        msg = self._receive_raw()[0]
        body = json.loads(msg["Body"])
        self.assertEqual(body["event_type"], "ORDER_PLACED")
        self.assertEqual(body["data"]["order_id"], self.order.pk)
        self.assertEqual(msg["MessageAttributes"]["event_type"]["StringValue"], "ORDER_PLACED")

    def test_consumer_confirms_order_creates_notification_and_deletes_message(self):
        self._publish_placed()
        self.assertEqual(consumer.poll_once(wait_time=0), 1)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.CONFIRMED)
        self.assertEqual(Notification.objects.filter(type="ORDER_CONFIRMED").count(), 1)
        self.assertEqual(sqs_client.queue_stats()["main"]["waiting"], 0)

    def test_duplicate_delivery_is_idempotent(self):
        self._publish_placed()
        message = self._receive_raw()[0]
        self.assertTrue(consumer.process_message(message))
        self.assertTrue(consumer.process_message(message))  # same MessageId delivered again
        self.assertEqual(Notification.objects.count(), 1)

    def test_status_changed_event_creates_notification(self):
        with self.captureOnCommitCallbacks(execute=True):
            order, old = services.change_order_status(self.order.pk, Order.Status.CANCELLED)
            publisher.publish_event(events.ORDER_STATUS_CHANGED, events.order_status_changed_payload(order, old))
        consumer.poll_once(wait_time=0)
        n = Notification.objects.get()
        self.assertEqual(n.type, Notification.Type.ORDER_CANCELLED)

    def test_failed_publish_is_kept_and_retried(self):
        with mock.patch.object(sqs_client, "get_client") as broken, \
             mock.patch.object(publisher, "get_client", broken):
            broken.return_value.send_message.side_effect = ConnectionError("SQS down")
            event = self._publish_placed()
        event.refresh_from_db()
        self.assertEqual(event.status, OutboxEvent.Status.FAILED)
        self.assertIn("SQS down", event.last_error)
        self.assertEqual(publisher.flush_outbox(), 1)  # SQS is back
        event.refresh_from_db()
        self.assertEqual(event.status, OutboxEvent.Status.SENT)
        self.assertEqual(event.attempts, 2)

    def test_bad_message_is_not_deleted(self):
        sqs_client.get_client().send_message(
            QueueUrl=sqs_client.get_queue_url(),
            MessageBody=json.dumps({"event_type": "UNKNOWN", "data": {}}))
        self.assertEqual(consumer.poll_once(wait_time=0), 0)
        # still in the queue (in flight) -> SQS will redeliver and finally move it to the DLQ
        self.assertEqual(sqs_client.queue_stats()["main"]["in_flight"], 1)
