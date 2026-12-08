"""API layer tests: endpoints, validation and error responses (SQS mocked with moto)."""

import os
from decimal import Decimal

from django.test import override_settings
from moto import mock_aws
from rest_framework.test import APITestCase

from messaging import consumer, sqs_client
from store.models import OutboxEvent, Product


@override_settings(SQS_ENDPOINT_URL=None, AWS_REGION="eu-central-1", SQS_WAIT_TIME_SECONDS=0)
class ApiLayerTests(APITestCase):
    def setUp(self):
        os.environ.update(AWS_ACCESS_KEY_ID="testing", AWS_SECRET_ACCESS_KEY="testing")
        self.aws = mock_aws()
        self.aws.start()
        sqs_client.reset_client()
        self.p1 = Product.objects.create(name="Headphones", price=Decimal("199.90"), stock=10)
        self.p2 = Product.objects.create(name="Mouse", price=Decimal("99.00"), stock=1)
        r = self.client.post("/api/customers/", {"full_name": "Mariya", "email": "mariya@example.com"}, format="json")
        self.assertEqual(r.status_code, 201)
        self.cid = r.data["id"]

    def tearDown(self):
        self.aws.stop()
        sqs_client.reset_client()

    def test_health(self):
        self.assertEqual(self.client.get("/api/health/").data["status"], "ok")

    def test_list_and_search_products(self):
        self.assertEqual(len(self.client.get("/api/products/").data), 2)
        self.assertEqual(self.client.get("/api/products/?search=head").data[0]["name"], "Headphones")

    def test_create_product_validation(self):
        r = self.client.post("/api/products/", {"name": "X", "price": "-5", "stock": -1}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.data["error"]["code"], "validation_error")
        self.assertEqual(set(r.data["error"]["details"]), {"name", "price", "stock"})

    def test_cart_add_update_remove(self):
        r = self.client.post(f"/api/customers/{self.cid}/cart/items/", {"product_id": self.p1.pk, "quantity": 2}, format="json")
        self.assertEqual(r.status_code, 201)
        item_id = r.data["items"][0]["id"]
        self.assertEqual(r.data["total"], "399.80")
        r = self.client.patch(f"/api/customers/{self.cid}/cart/items/{item_id}/", {"quantity": 3}, format="json")
        self.assertEqual(r.data["item_count"], 3)
        r = self.client.delete(f"/api/customers/{self.cid}/cart/items/{item_id}/")
        self.assertEqual(r.data["items"], [])

    def test_error_responses(self):
        base = f"/api/customers/{self.cid}/cart/items/"
        self.assertEqual(self.client.post(base, {"product_id": 999}, format="json").status_code, 404)
        r = self.client.post(base, {"product_id": self.p2.pk, "quantity": 5}, format="json")
        self.assertEqual((r.status_code, r.data["error"]["code"]), (409, "out_of_stock"))
        r = self.client.post(base, {"product_id": "abc", "quantity": 0}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.client.get("/api/customers/999/cart/").status_code, 404)
        r = self.client.post("/api/orders/", {"customer_id": self.cid, "shipping_address": "Ankara street 1"}, format="json")
        self.assertEqual((r.status_code, r.data["error"]["code"]), (400, "empty_cart"))

    def test_end_to_end_checkout_event_and_status_change(self):
        self.client.post(f"/api/customers/{self.cid}/cart/items/", {"product_id": self.p1.pk, "quantity": 2}, format="json")
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post("/api/orders/", {"customer_id": self.cid,
                                                  "shipping_address": "Ataturk Blv. No:1 Ankara"}, format="json")
        self.assertEqual(r.status_code, 201)
        order_id = r.data["id"]
        self.assertEqual(r.data["status"], "PENDING")
        self.assertEqual(OutboxEvent.objects.get().status, "SENT")

        consumer.poll_once(wait_time=0)  # async processing
        self.assertEqual(self.client.get(f"/api/orders/{order_id}/").data["status"], "CONFIRMED")

        r = self.client.patch(f"/api/orders/{order_id}/status/", {"status": "DELIVERED"}, format="json")
        self.assertEqual((r.status_code, r.data["error"]["code"]), (409, "invalid_status_transition"))
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.patch(f"/api/orders/{order_id}/status/", {"status": "SHIPPED"}, format="json")
        self.assertEqual(r.data["status"], "SHIPPED")
        consumer.poll_once(wait_time=0)

        notes = self.client.get(f"/api/customers/{self.cid}/notifications/").data
        self.assertEqual([n["type"] for n in notes], ["STATUS_CHANGED", "ORDER_CONFIRMED"])
        status = self.client.get("/api/messaging/status/").data
        self.assertTrue(status["sqs_reachable"])
        self.assertEqual(status["outbox"]["SENT"], 2)

    def test_invalid_status_value(self):
        r = self.client.patch("/api/orders/1/status/", {"status": "LOST"}, format="json")
        self.assertEqual(r.status_code, 400)

    
    def test_invalid_order_status_filter(self):
        r = self.client.get("/api/orders/?status=INVALID")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.data["error"]["code"], "validation_error")

    def test_invalid_customer_filter(self):
        r = self.client.get("/api/orders/?customer_id=0")
        self.assertEqual(r.status_code, 400)

    def test_valid_order_filters(self):
        r = self.client.get(
            f"/api/orders/?customer_id={self.cid}&status=CONFIRMED"
        )
        self.assertEqual(r.status_code, 200)
