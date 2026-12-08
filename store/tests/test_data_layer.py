"""Data layer tests: ORM entities, constraints, transactions and stock consistency."""

from decimal import Decimal

from django.db import IntegrityError
from django.test import TestCase

from store import services
from store.exceptions import EmptyCart, InvalidStatusTransition, NotFound, OutOfStock
from store.models import CartItem, Notification, Order, Product


class DataLayerTests(TestCase):
    def setUp(self):
        self.customer, _ = services.get_or_create_customer("Arda Turkdogdu", "Arda@Example.com")
        self.keyboard = Product.objects.create(name="Keyboard", price=Decimal("100.00"), stock=5)
        self.mouse = Product.objects.create(name="Mouse", price=Decimal("50.50"), stock=2)

    def test_customer_email_normalised_and_cart_created(self):
        self.assertEqual(self.customer.email, "arda@example.com")
        self.assertTrue(hasattr(self.customer, "cart"))
        again, created = services.get_or_create_customer("X", "ARDA@example.com")
        self.assertFalse(created)
        self.assertEqual(again.pk, self.customer.pk)

    def test_add_same_product_twice_merges_quantity(self):
        services.add_to_cart(self.customer.pk, self.keyboard.pk, 2)
        cart = services.add_to_cart(self.customer.pk, self.keyboard.pk, 1)
        self.assertEqual(cart.items.count(), 1)
        self.assertEqual(cart.items.first().quantity, 3)
        self.assertEqual(cart.total, Decimal("300.00"))

    def test_cannot_add_more_than_stock(self):
        with self.assertRaises(OutOfStock):
            services.add_to_cart(self.customer.pk, self.mouse.pk, 3)

    def test_unknown_product_raises_not_found(self):
        with self.assertRaises(NotFound):
            services.add_to_cart(self.customer.pk, 999, 1)

    def test_checkout_creates_order_decrements_stock_and_empties_cart(self):
        services.add_to_cart(self.customer.pk, self.keyboard.pk, 2)
        services.add_to_cart(self.customer.pk, self.mouse.pk, 1)
        order = services.checkout(self.customer.pk, "Ataturk Blv. No:1 Ankara")
        self.assertEqual(order.status, Order.Status.PENDING)
        self.assertEqual(order.total_amount, Decimal("250.50"))
        self.assertEqual(order.items.count(), 2)
        self.keyboard.refresh_from_db(); self.mouse.refresh_from_db()
        self.assertEqual((self.keyboard.stock, self.mouse.stock), (3, 1))
        self.assertEqual(CartItem.objects.filter(cart__customer=self.customer).count(), 0)

    def test_checkout_with_empty_cart_fails(self):
        with self.assertRaises(EmptyCart):
            services.checkout(self.customer.pk, "Ataturk Blv. No:1 Ankara")

    def test_checkout_rolls_back_when_stock_changed(self):
        services.add_to_cart(self.customer.pk, self.mouse.pk, 2)
        Product.objects.filter(pk=self.mouse.pk).update(stock=1)  # someone else bought one
        with self.assertRaises(OutOfStock):
            services.checkout(self.customer.pk, "Ataturk Blv. No:1 Ankara")
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(CartItem.objects.count(), 1)  # cart untouched

    def test_status_transitions_and_cancel_restores_stock(self):
        services.add_to_cart(self.customer.pk, self.keyboard.pk, 2)
        order = services.checkout(self.customer.pk, "Ataturk Blv. No:1 Ankara")
        with self.assertRaises(InvalidStatusTransition):
            services.change_order_status(order.pk, Order.Status.DELIVERED)
        order, old = services.change_order_status(order.pk, Order.Status.CANCELLED)
        self.assertEqual(old, Order.Status.PENDING)
        self.keyboard.refresh_from_db()
        self.assertEqual(self.keyboard.stock, 5)

    def test_notification_insert_is_idempotent(self):
        services.add_to_cart(self.customer.pk, self.keyboard.pk, 1)
        order = services.checkout(self.customer.pk, "Ataturk Blv. No:1 Ankara")
        kwargs = dict(sqs_message_id="msg-1", customer_id=self.customer.pk, order_id=order.pk,
                      type=Notification.Type.ORDER_CONFIRMED, message="hi")
        _, created1 = services.create_notification_once(**kwargs)
        _, created2 = services.create_notification_once(**kwargs)
        self.assertEqual((created1, created2), (True, False))
        self.assertEqual(Notification.objects.count(), 1)

    def test_db_constraint_rejects_non_positive_price(self):
        with self.assertRaises(IntegrityError):
            Product.objects.create(name="Free", price=Decimal("0"), stock=1)
