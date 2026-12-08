"""WSGI entry point (used by gunicorn in production)."""

import encodings.idna  # noqa: F401  load the idna codec before the SQS thread starts
import os

from django.conf import settings
from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

application = get_wsgi_application()

if settings.SQS_CONSUMER_IN_PROCESS:
    # Free hosting plans give a single process, so the SQS consumer runs as a
    # background thread next to the web server.
    from messaging.consumer import start_background_consumer

    start_background_consumer()
