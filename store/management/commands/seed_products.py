"""Insert demo products (safe to run many times)."""

from decimal import Decimal

from django.core.management.base import BaseCommand

from store.models import Product

PRODUCTS = [
    ("Wireless Headphones", "Bluetooth 5.3, 30h battery, noise cancelling.", "1899.90", 25),
    ("Mechanical Keyboard", "Hot-swappable switches, RGB backlight.", "2499.00", 15),
    ("USB-C Hub 7-in-1", "HDMI 4K, 3x USB-A, SD/microSD, 100W PD.", "749.50", 40),
    ("Smart Watch", "Heart-rate, GPS, 7-day battery.", "3299.00", 10),
    ("Laptop Stand", "Aluminium, adjustable height.", "549.00", 30),
    ("Portable SSD 1TB", "USB 3.2 Gen 2, up to 1050 MB/s.", "2199.99", 20),
    ("Webcam 1080p", "Autofocus, dual microphones.", "899.00", 18),
    ("Gaming Mouse", "26K DPI sensor, 6 programmable buttons.", "1099.00", 3),
]


class Command(BaseCommand):
    help = "Create or update the demo product catalogue."

    def handle(self, *args, **options):
        for name, description, price, stock in PRODUCTS:
            _, created = Product.objects.update_or_create(
                name=name,
                defaults={"description": description, "price": Decimal(price), "stock": stock},
            )
            self.stdout.write(f"{'created' if created else 'updated'}: {name}")
        self.stdout.write(self.style.SUCCESS(f"{len(PRODUCTS)} products ready."))
