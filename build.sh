#!/usr/bin/env bash
# Render build script
set -o errexit
pip install -r requirements.txt
python manage.py collectstatic --no-input
python manage.py migrate --no-input
python manage.py seed_products
# Create the SQS queues (main + dead-letter) if they do not exist yet.
python manage.py init_sqs || echo "WARNING: SQS not reachable during build - check AWS credentials"
# Optional admin user (set DJANGO_SUPERUSER_USERNAME / _EMAIL / _PASSWORD in Render)
if [ -n "$DJANGO_SUPERUSER_USERNAME" ]; then
  python manage.py createsuperuser --no-input || true
fi
