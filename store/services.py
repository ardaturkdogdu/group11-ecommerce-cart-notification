"""
DATA LAYER - data access / repository functions.

All reads and writes to the relational database go through these functions.
They use Django ORM queries, transactions and row-level locks
(select_for_update) so stock levels stay consistent when several customers
order the same product at the same time.
"""

from decimal import Decimal

from django.db import transaction
from django.db.models import F, Prefetch

from .exceptions import EmptyCart, InvalidStatusTransition, NotFound, OutOfStock
from .models import Cart, CartItem, Customer, Notification, Order, OrderItem, Product


# --------------------------------------------------------------------------- customers
def get_or_create_customer(full_name, email):
    customer, created = Customer.objects.get_or_create(
        email=email.lower().strip(), defaults={"full_name": full_name.strip()}
    )
    Cart.objects.get_or_create(customer=customer)
    return customer, created


def get_customer(customer_id):
    try:
        return Customer.objects.get(pk=customer_id)
    except Customer.DoesNotExist:
        raise NotFound(f"Customer {customer_id} does not exist.")


# --------------------------------------------------------------------------- products
def list_products(search=None, only_in_stock=False):
    qs = Product.objects.filter(is_active=True)
    if search:
        qs = qs.filter(name__icontains=search)
    if only_in_stock:
        qs = qs.filter(stock__gt=0)
    return qs


def get_product(product_id):
    try:
        return Product.objects.get(pk=product_id, is_active=True)
    except Product.DoesNotExist:
        raise NotFound(f"Product {product_id} does not exist.")


# --------------------------------------------------------------------------- cart
def get_cart(customer_id):
    customer = get_customer(customer_id)
    cart, _ = Cart.objects.get_or_create(customer=customer)
    return Cart.objects.prefetch_related(
        Prefetch("items", queryset=CartItem.objects.select_related("product"))
    ).get(pk=cart.pk)


@transaction.atomic
def add_to_cart(customer_id, product_id, quantity):
    cart = get_cart(customer_id)
    product = get_product(product_id)
    item = CartItem.objects.filter(cart=cart, product=product).first()
    new_quantity = quantity + (item.quantity if item else 0)
    if new_quantity > product.stock:
        raise OutOfStock(
            f"Only {product.stock} unit(s) of '{product.name}' in stock.",
            {"product_id": product.pk, "available": product.stock, "requested": new_quantity},
        )
    if item:
        item.quantity = new_quantity
        item.save(update_fields=["quantity", "updated_at"])
    else:
        item = CartItem.objects.create(cart=cart, product=product, quantity=quantity)
    return get_cart(customer_id)


def _get_cart_item(customer_id, item_id):
    try:
        return CartItem.objects.select_related("product", "cart").get(
            pk=item_id, cart__customer_id=customer_id
        )
    except CartItem.DoesNotExist:
        raise NotFound(f"Cart item {item_id} does not exist in this cart.")


@transaction.atomic
def update_cart_item(customer_id, item_id, quantity):
    item = _get_cart_item(customer_id, item_id)
    if quantity > item.product.stock:
        raise OutOfStock(
            f"Only {item.product.stock} unit(s) of '{item.product.name}' in stock.",
            {"product_id": item.product_id, "available": item.product.stock, "requested": quantity},
        )
    item.quantity = quantity
    item.save(update_fields=["quantity", "updated_at"])
    return get_cart(customer_id)


def remove_cart_item(customer_id, item_id):
    _get_cart_item(customer_id, item_id).delete()
    return get_cart(customer_id)


def clear_cart(customer_id):
    cart = get_cart(customer_id)
    cart.items.all().delete()
    return get_cart(customer_id)


# --------------------------------------------------------------------------- orders
def _orders_qs():
    return Order.objects.select_related("customer").prefetch_related(
        Prefetch("items", queryset=OrderItem.objects.select_related("product"))
    )


def list_orders(customer_id=None, status=None):
    qs = _orders_qs()
    if customer_id:
        qs = qs.filter(customer_id=customer_id)
    if status:
        qs = qs.filter(status=status)
    return qs


def get_order(order_id):
    try:
        return _orders_qs().get(pk=order_id)
    except Order.DoesNotExist:
        raise NotFound(f"Order {order_id} does not exist.")


@transaction.atomic
def checkout(customer_id, shipping_address):
    """Turn the customer's cart into an order.

    Locks the product rows, checks and decrements stock, copies prices into
    OrderItems and empties the cart - all in a single transaction.
    """
    cart = get_cart(customer_id)
    items = list(cart.items.all())
    if not items:
        raise EmptyCart("Cart is empty - add products before checking out.")

    product_ids = [i.product_id for i in items]
    locked = {p.pk: p for p in Product.objects.select_for_update().filter(pk__in=product_ids)}

    problems = [
        {"product_id": i.product_id, "available": locked[i.product_id].stock, "requested": i.quantity}
        for i in items
        if locked[i.product_id].stock < i.quantity
    ]
    if problems:
        raise OutOfStock("Some products do not have enough stock.", {"items": problems})

    total = sum((locked[i.product_id].price * i.quantity for i in items), Decimal("0.00"))
    order = Order.objects.create(
        customer_id=customer_id, total_amount=total, shipping_address=shipping_address
    )
    OrderItem.objects.bulk_create(
        [
            OrderItem(order=order, product_id=i.product_id, quantity=i.quantity,
                      unit_price=locked[i.product_id].price)
            for i in items
        ]
    )
    for i in items:
        Product.objects.filter(pk=i.product_id).update(stock=F("stock") - i.quantity)
    cart.items.all().delete()
    return get_order(order.pk)


@transaction.atomic
def change_order_status(order_id, new_status):
    try:
        order = Order.objects.select_for_update().get(pk=order_id)
    except Order.DoesNotExist:
        raise NotFound(f"Order {order_id} does not exist.")
    if not order.can_transition_to(new_status):
        raise InvalidStatusTransition(
            f"Cannot change order status from {order.status} to {new_status}.",
            {"current": order.status, "requested": new_status,
             "allowed": sorted(Order.TRANSITIONS[order.status])},
        )
    old_status = order.status
    order.status = new_status
    order.save(update_fields=["status", "updated_at"])
    if new_status == Order.Status.CANCELLED:
        # give the stock back
        for item in order.items.all():
            Product.objects.filter(pk=item.product_id).update(stock=F("stock") + item.quantity)
    return get_order(order.pk), old_status


# --------------------------------------------------------------------------- notifications
def list_notifications(customer_id):
    return Notification.objects.filter(customer_id=customer_id).select_related("order")


def create_notification_once(*, sqs_message_id, customer_id, order_id, type, message):
    """Idempotent insert: a message delivered twice by SQS creates one notification."""
    notification, created = Notification.objects.get_or_create(
        sqs_message_id=sqs_message_id,
        defaults={"customer_id": customer_id, "order_id": order_id, "type": type, "message": message},
    )
    return notification, created


def mark_notifications_read(customer_id):
    return Notification.objects.filter(customer_id=customer_id, is_read=False).update(is_read=True)
