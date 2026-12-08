#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# Copies ONE layer from the complete project into your clone of the GitHub
# repository and commits it in several small, meaningful commits under YOUR
# own git identity. Then you push.
#
# Usage (run inside your cloned repository folder):
#   bash /path/to/project/scripts/commit_layer.sh <data|messaging|api> /path/to/project
#
# Order (each person pulls before running):
#   1) data       -> Data layer owner   (Django ORM)       creates the project skeleton
#   2) messaging  -> Messaging owner    (AWS SQS)
#   3) api        -> API layer owner    (DRF + UI)
# ---------------------------------------------------------------------------
set -euo pipefail

LAYER="${1:-}"; SRC="${2:-}"
if [[ -z "$LAYER" || -z "$SRC" || ! -f "$SRC/manage.py" ]]; then
  echo "Usage: bash commit_layer.sh <data|messaging|api> /path/to/complete/project"; exit 1
fi
if [[ ! -d .git ]]; then echo "Run this inside your cloned repository (folder with .git)"; exit 1; fi
echo "Committing as: $(git config user.name) <$(git config user.email)>"
git pull --rebase || true

step() {  # step "commit message" file1 file2 ...
  local msg="$1"; shift
  for f in "$@"; do
    if [[ -d "$SRC/$f" ]]; then
      mkdir -p "$f"; cp -R "$SRC/$f/." "$f/"
    else
      mkdir -p "$(dirname "$f")"; cp "$SRC/$f" "$f"
    fi
    git add "$f"
  done
  if git diff --cached --quiet; then echo "  (nothing new for: $msg)"; else git commit -q -m "$msg"; echo "  ✔ $msg"; fi
}

case "$LAYER" in
  data)
    step "chore: initialise Django project and settings" \
      manage.py config/__init__.py config/settings.py config/asgi.py .gitignore .env.example requirements.txt requirements-dev.txt
    step "feat(data): add ORM entities Customer, Product, Cart, Order, Notification, OutboxEvent" \
      store/__init__.py store/apps.py store/models.py store/migrations
    step "feat(data): add repository/service functions with transactions and row locks" \
      store/services.py store/exceptions.py
    step "feat(data): register models in Django admin and add product seed command" \
      store/admin.py store/management
    step "test(data): add data layer tests (stock, checkout rollback, idempotency, constraints)" \
      store/tests
    step "chore(deploy): add Render blueprint with PostgreSQL and build script" \
      render.yaml build.sh
    ;;
  messaging)
    step "feat(messaging): add AWS SQS client with main queue and dead-letter queue" \
      messaging/__init__.py messaging/apps.py messaging/models.py messaging/sqs_client.py
    step "feat(messaging): add event contracts and transactional outbox publisher" \
      messaging/events.py messaging/publisher.py
    step "feat(messaging): add long-polling consumer and order event handlers" \
      messaging/consumer.py messaging/handlers.py
    step "feat(messaging): add management commands init_sqs, run_sqs_consumer, flush_outbox" \
      messaging/management
    step "feat(messaging): run SQS consumer inside web process on free hosting" \
      config/wsgi.py docs/aws-iam-policy.json
    step "test(messaging): add SQS tests with moto (publish, consume, retry, DLQ)" \
      messaging/tests
    ;;
  api)
    step "feat(api): add DRF serializers with input validation" \
      api/__init__.py api/apps.py api/serializers.py
    step "feat(api): add uniform JSON error handler" \
      api/exceptions.py
    step "feat(api): add REST endpoints for products, customers, cart, orders, notifications" \
      api/views.py api/urls.py config/urls.py
    step "feat(ui): add shop user interface (cart, checkout, orders, notifications, monitor)" \
      frontend
    step "test(api): add API layer and end-to-end tests" \
      api/tests
    step "docs: add README, architecture diagram and Postman collection" \
      README.md docs scripts
    ;;
  *) echo "Unknown layer '$LAYER' (use data, messaging or api)"; exit 1 ;;
esac

echo
echo "Done. Check with 'git log --oneline' and then run:  git push"
