"""
API LAYER - request validation and response representation (DRF serializers).
"""

from decimal import Decimal

from rest_framework import serializers

from store.models import Cart, CartItem, Customer, Notification, Order, OrderItem, OutboxEvent, Product


# ---------------------------------------------------------------- responses
class ProductSerializer(serializers.ModelSerializer):
    price = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal("0.01"))
    stock = serializers.IntegerField(min_value=0, max_value=100000)
    name = serializers.CharField(min_length=2, max_length=120)

    class Meta:
        model = Product
        fields = ["id", "name", "description", "price", "stock", "image_url", "is_active"]
        read_only_fields = ["id", "is_active"]


class CustomerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Customer
        fields = ["id", "full_name", "email", "created_at"]
        read_only_fields = ["id", "created_at"]


class CartItemSerializer(serializers.ModelSerializer):
    product = ProductSerializer(read_only=True)
    subtotal = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)

    class Meta:
        model = CartItem
        fields = ["id", "product", "quantity", "subtotal"]


class CartSerializer(serializers.ModelSerializer):
    items = CartItemSerializer(many=True, read_only=True)
    total = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    item_count = serializers.SerializerMethodField()

    class Meta:
        model = Cart
        fields = ["id", "customer", "items", "item_count", "total", "updated_at"]

    def get_item_count(self, cart):
        return sum(i.quantity for i in cart.items.all())


class OrderItemSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="product.name", read_only=True)
    subtotal = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)

    class Meta:
        model = OrderItem
        fields = ["id", "product", "product_name", "quantity", "unit_price", "subtotal"]


class OrderSerializer(serializers.ModelSerializer):
    items = OrderItemSerializer(many=True, read_only=True)
    customer_email = serializers.EmailField(source="customer.email", read_only=True)
    allowed_next_statuses = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = ["id", "customer", "customer_email", "status", "allowed_next_statuses",
                  "total_amount", "shipping_address", "items", "created_at", "updated_at"]

    def get_allowed_next_statuses(self, order):
        return sorted(Order.TRANSITIONS[order.status])


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = ["id", "order", "type", "message", "sqs_message_id", "is_read", "created_at"]


class OutboxEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = OutboxEvent
        fields = ["id", "event_type", "payload", "status", "attempts", "sqs_message_id",
                  "last_error", "created_at", "sent_at"]


# ---------------------------------------------------------------- requests
class CustomerLoginSerializer(serializers.Serializer):
    full_name = serializers.CharField(min_length=2, max_length=120)
    email = serializers.EmailField()


class AddCartItemSerializer(serializers.Serializer):
    product_id = serializers.IntegerField(min_value=1)
    quantity = serializers.IntegerField(min_value=1, max_value=99, default=1)


class UpdateCartItemSerializer(serializers.Serializer):
    quantity = serializers.IntegerField(min_value=1, max_value=99)


class CheckoutSerializer(serializers.Serializer):
    customer_id = serializers.IntegerField(min_value=1)
    shipping_address = serializers.CharField(min_length=10, max_length=255)

    def validate_shipping_address(self, value):
        value = " ".join(value.split())
        if len(value) < 10:
            raise serializers.ValidationError("Shipping address must be at least 10 characters.")
        return value


class OrderStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Order.Status.choices)


class OrderFilterSerializer(serializers.Serializer):
    customer_id = serializers.IntegerField(
        min_value=1, required=False
    )
    status = serializers.ChoiceField(
        choices=Order.Status.choices,
        required=False
    )
