from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("products", views.ProductViewSet, basename="product")
router.register("customers", views.CustomerViewSet, basename="customer")
router.register("orders", views.OrderViewSet, basename="order")

urlpatterns = [
    path("health/", views.health, name="health"),
    path("customers/<int:customer_id>/cart/", views.CartView.as_view(), name="cart"),
    path("customers/<int:customer_id>/cart/items/", views.CartItemsView.as_view(), name="cart-items"),
    path("customers/<int:customer_id>/cart/items/<int:item_id>/", views.CartItemDetailView.as_view(),
         name="cart-item-detail"),
    path("customers/<int:customer_id>/notifications/", views.NotificationsView.as_view(), name="notifications"),
    path("messaging/status/", views.MessagingStatusView.as_view(), name="messaging-status"),
    path("", include(router.urls)),
]
