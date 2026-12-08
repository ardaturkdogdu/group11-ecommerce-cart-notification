"""
API LAYER - REST endpoints (Django REST Framework).

The views validate input, call the data layer (store.services) and publish
events through the messaging layer (messaging.publisher). Database change and
event record happen in one transaction.
"""

from django.db import connection, transaction
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action, api_view
from rest_framework.response import Response
from rest_framework.views import APIView

from messaging import events
from messaging.publisher import publish_event
from messaging.sqs_client import queue_stats
from store import services
from store.models import OutboxEvent

from .serializers import (
    AddCartItemSerializer,
    CartSerializer,
    CheckoutSerializer,
    CustomerLoginSerializer,
    CustomerSerializer,
    NotificationSerializer,
    OrderSerializer,
    OrderStatusSerializer,
    OutboxEventSerializer,
    ProductSerializer,
    UpdateCartItemSerializer,
)


def _valid(serializer_class, data):
    serializer = serializer_class(data=data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


# ------------------------------------------------------------------ health
@extend_schema(responses={200: dict})
@api_view(["GET"])
def health(request):
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return Response({"status": "ok", "database": "ok", "time": timezone.now()})


# ------------------------------------------------------------------ products
class ProductViewSet(viewsets.ModelViewSet):
    """GET/POST /api/products/ , GET/PUT/PATCH/DELETE /api/products/{id}/"""

    serializer_class = ProductSerializer
    http_method_names = ["get", "post", "put", "patch", "delete"]

    @extend_schema(parameters=[
        OpenApiParameter("search", str, description="Filter by product name"),
        OpenApiParameter("in_stock", bool, description="Only products with stock > 0"),
    ])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    def get_queryset(self):
        return services.list_products(
            search=self.request.query_params.get("search"),
            only_in_stock=self.request.query_params.get("in_stock") in ("1", "true"),
        )

    def get_object(self):
        return services.get_product(self.kwargs["pk"])

    def perform_destroy(self, instance):
        # soft delete: products referenced by orders must stay in the database
        instance.is_active = False
        instance.save(update_fields=["is_active"])


# ------------------------------------------------------------------ customers
class CustomerViewSet(viewsets.ViewSet):
    @extend_schema(request=CustomerLoginSerializer, responses={200: CustomerSerializer, 201: CustomerSerializer})
    def create(self, request):
        """POST /api/customers/ - register, or return the existing customer with this email."""
        data = _valid(CustomerLoginSerializer, request.data)
        customer, created = services.get_or_create_customer(data["full_name"], data["email"])
        return Response(CustomerSerializer(customer).data,
                        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)

    @extend_schema(responses=CustomerSerializer)
    def retrieve(self, request, pk=None):
        return Response(CustomerSerializer(services.get_customer(pk)).data)


# ------------------------------------------------------------------ cart
class CartView(APIView):
    @extend_schema(responses=CartSerializer)
    def get(self, request, customer_id):
        """GET /api/customers/{id}/cart/"""
        return Response(CartSerializer(services.get_cart(customer_id)).data)

    @extend_schema(responses=CartSerializer)
    def delete(self, request, customer_id):
        """DELETE /api/customers/{id}/cart/ - empty the cart"""
        return Response(CartSerializer(services.clear_cart(customer_id)).data)


class CartItemsView(APIView):
    @extend_schema(request=AddCartItemSerializer, responses={201: CartSerializer})
    def post(self, request, customer_id):
        """POST /api/customers/{id}/cart/items/ {"product_id": 1, "quantity": 2}"""
        data = _valid(AddCartItemSerializer, request.data)
        cart = services.add_to_cart(customer_id, data["product_id"], data["quantity"])
        return Response(CartSerializer(cart).data, status=status.HTTP_201_CREATED)


class CartItemDetailView(APIView):
    @extend_schema(request=UpdateCartItemSerializer, responses=CartSerializer)
    def patch(self, request, customer_id, item_id):
        """PATCH /api/customers/{id}/cart/items/{item_id}/ {"quantity": 3}"""
        data = _valid(UpdateCartItemSerializer, request.data)
        return Response(CartSerializer(services.update_cart_item(customer_id, item_id, data["quantity"])).data)

    @extend_schema(responses=CartSerializer)
    def delete(self, request, customer_id, item_id):
        """DELETE /api/customers/{id}/cart/items/{item_id}/"""
        return Response(CartSerializer(services.remove_cart_item(customer_id, item_id)).data)


# ------------------------------------------------------------------ orders
class OrderViewSet(viewsets.ViewSet):
    @extend_schema(parameters=[OpenApiParameter("customer_id", int), OpenApiParameter("status", str)],
                   responses=OrderSerializer(many=True))
    def list(self, request):
        """GET /api/orders/?customer_id=1&status=CONFIRMED"""
        customer_id = request.query_params.get("customer_id")
        if customer_id is not None and not customer_id.isdigit():
            return Response({"error": {"code": "validation_error", "message": "customer_id must be a number.",
                                       "details": {}}}, status=status.HTTP_400_BAD_REQUEST)
        orders = services.list_orders(customer_id=customer_id, status=request.query_params.get("status"))
        return Response(OrderSerializer(orders, many=True).data)

    @extend_schema(responses=OrderSerializer)
    def retrieve(self, request, pk=None):
        return Response(OrderSerializer(services.get_order(pk)).data)

    @extend_schema(request=CheckoutSerializer, responses={201: OrderSerializer})
    def create(self, request):
        """POST /api/orders/ - checkout: cart -> order (PENDING) + ORDER_PLACED event to SQS."""
        data = _valid(CheckoutSerializer, request.data)
        with transaction.atomic():
            order = services.checkout(data["customer_id"], data["shipping_address"])
            publish_event(events.ORDER_PLACED, events.order_placed_payload(order))
        return Response(OrderSerializer(order).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=OrderStatusSerializer, responses=OrderSerializer)
    @action(detail=True, methods=["patch"], url_path="status")
    def change_status(self, request, pk=None):
        """PATCH /api/orders/{id}/status/ {"status": "SHIPPED"} + ORDER_STATUS_CHANGED event."""
        data = _valid(OrderStatusSerializer, request.data)
        with transaction.atomic():
            order, old_status = services.change_order_status(pk, data["status"])
            publish_event(events.ORDER_STATUS_CHANGED, events.order_status_changed_payload(order, old_status))
        return Response(OrderSerializer(order).data)


# ------------------------------------------------------------------ notifications
class NotificationsView(APIView):
    @extend_schema(responses=NotificationSerializer(many=True))
    def get(self, request, customer_id):
        """GET /api/customers/{id}/notifications/"""
        services.get_customer(customer_id)
        return Response(NotificationSerializer(services.list_notifications(customer_id), many=True).data)

    @extend_schema(request=None, responses={200: dict})
    def post(self, request, customer_id):
        """POST /api/customers/{id}/notifications/ - mark all as read"""
        services.get_customer(customer_id)
        return Response({"marked_read": services.mark_notifications_read(customer_id)})


# ------------------------------------------------------------------ messaging monitor
class MessagingStatusView(APIView):
    @extend_schema(responses={200: dict})
    def get(self, request):
        """GET /api/messaging/status/ - SQS queue depth and the latest published events."""
        try:
            queues, sqs_ok, sqs_error = queue_stats(), True, ""
        except Exception as exc:
            queues, sqs_ok, sqs_error = None, False, f"{type(exc).__name__}: {exc}"
        latest = OutboxEvent.objects.order_by("-id")[:15]
        return Response({
            "sqs_reachable": sqs_ok,
            "sqs_error": sqs_error,
            "queues": queues,
            "outbox": {
                s: OutboxEvent.objects.filter(status=s).count() for s in OutboxEvent.Status.values
            },
            "latest_events": OutboxEventSerializer(latest, many=True).data,
        })
