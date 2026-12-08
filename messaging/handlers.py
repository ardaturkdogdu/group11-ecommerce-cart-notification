"""
MESSAGING LAYER - business reaction to events consumed from SQS.

ORDER_PLACED          -> order PENDING -> CONFIRMED + "order confirmed" notification
ORDER_STATUS_CHANGED  -> "status changed" / "order cancelled" notification
"""

import logging

from django.db import transaction

from store import services
from store.models import Notification, Order

from . import events

logger = logging.getLogger(__name__)


class UnknownEventError(Exception):
    pass


@transaction.atomic
def handle_order_placed(data, message_id):
    order = services.get_order(data["order_id"])
    if order.status == Order.Status.PENDING:
        order, _ = services.change_order_status(order.pk, Order.Status.CONFIRMED)
    services.create_notification_once(
        sqs_message_id=message_id,
        customer_id=order.customer_id,
        order_id=order.pk,
        type=Notification.Type.ORDER_CONFIRMED,
        message=f"Your order #{order.pk} ({order.total_amount} TL) has been confirmed.",
    )


@transaction.atomic
def handle_order_status_changed(data, message_id):
    new_status = data["new_status"]
    if new_status == Order.Status.CANCELLED:
        ntype = Notification.Type.ORDER_CANCELLED
        text = f"Your order #{data['order_id']} has been cancelled."
    else:
        ntype = Notification.Type.STATUS_CHANGED
        text = f"Your order #{data['order_id']} is now {new_status.lower()} (was {data['old_status'].lower()})."
    services.create_notification_once(
        sqs_message_id=message_id,
        customer_id=data["customer_id"],
        order_id=data["order_id"],
        type=ntype,
        message=text,
    )


HANDLERS = {
    events.ORDER_PLACED: handle_order_placed,
    events.ORDER_STATUS_CHANGED: handle_order_status_changed,
}


def dispatch(event_type, data, message_id):
    handler = HANDLERS.get(event_type)
    if handler is None:
        raise UnknownEventError(f"No handler for event type {event_type!r}")
    handler(data, message_id)
