"""Event contracts exchanged through AWS SQS."""

ORDER_PLACED = "ORDER_PLACED"
ORDER_STATUS_CHANGED = "ORDER_STATUS_CHANGED"

ALL_EVENTS = {ORDER_PLACED, ORDER_STATUS_CHANGED}


def order_placed_payload(order):
    return {
        "order_id": order.pk,
        "customer_id": order.customer_id,
        "customer_email": order.customer.email,
        "total_amount": str(order.total_amount),
        "item_count": sum(i.quantity for i in order.items.all()),
    }


def order_status_changed_payload(order, old_status):
    return {
        "order_id": order.pk,
        "customer_id": order.customer_id,
        "old_status": old_status,
        "new_status": order.status,
    }
