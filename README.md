# Group 11 – E-Commerce Cart and Notification Service

SENG 315 Software Architectures · Homework II · Section 1

A shopping-cart and order system with asynchronous notifications, built in three layers:

| Layer | Technology | Django app | Owner |
|---|---|---|---|
| I. API layer + UI | REST · Django REST Framework | `api/`, `frontend/` | Mariya Selin Yazıcı |
| II. Messaging layer + AWS setup | AWS SQS (boto3) | `messaging/` | Moqbel |
| III. Data layer + deployment | Django ORM · PostgreSQL · Render | `store/`, `render.yaml`, `build.sh` | Arda Türkdoğdu |

- **Live app:** `https://<your-service>.onrender.com` *(fill in after deployment)*
- **API docs (Swagger):** `/api/docs/` · **Browsable API:** `/api/` · **Admin:** `/admin/`

![Architecture](docs/architecture.png)

## How it works

1. A customer signs in in the UI, browses products and adds them to the cart (REST calls).
2. **Checkout** (`POST /api/orders/`) runs in a single database transaction: stock is locked and decremented, the order is created as `PENDING`, the cart is emptied and an `OutboxEvent` row is written.
3. After the commit, the messaging layer sends an `ORDER_PLACED` message to the **AWS SQS** queue `group11-order-events`.
4. The **SQS consumer** (long polling) receives the message, moves the order to `CONFIRMED` and saves an "order confirmed" **notification**. Then it deletes the message.
5. When an admin changes the order status (`PATCH /api/orders/{id}/status/`), an `ORDER_STATUS_CHANGED` event goes through the same path and the customer gets a "status changed" notification.

Reliability features:
- **Transactional outbox:** an order can never exist without its event. If SQS is down, the event is kept as `FAILED` and retried automatically.
- **Idempotent consumer:** notifications are unique per SQS `MessageId`, so a message delivered twice creates only one notification.
- **Dead-letter queue:** a message that fails 3 times is moved to `group11-order-events-dlq`.
- **Row locks** (`select_for_update`) keep stock correct when orders run at the same time.

## REST endpoints

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/health/` | Health check (DB) |
| GET, POST | `/api/products/` | List (`?search=`, `?in_stock=true`) / create product |
| GET, PUT, PATCH, DELETE | `/api/products/{id}/` | Product detail / update / soft delete |
| POST | `/api/customers/` | Register or sign in by email |
| GET | `/api/customers/{id}/` | Customer detail |
| GET, DELETE | `/api/customers/{id}/cart/` | View / empty cart |
| POST | `/api/customers/{id}/cart/items/` | Add product `{product_id, quantity}` |
| PATCH, DELETE | `/api/customers/{id}/cart/items/{item_id}/` | Change quantity / remove item |
| GET, POST | `/api/orders/` | List (`?customer_id=`, `?status=`) / checkout `{customer_id, shipping_address}` |
| GET | `/api/orders/{id}/` | Order detail |
| PATCH | `/api/orders/{id}/status/` | Change status `{status}` (valid transitions only) |
| GET, POST | `/api/customers/{id}/notifications/` | List notifications / mark all read |
| GET | `/api/messaging/status/` | SQS queue depth, DLQ and latest outbox events |

Errors always use the same shape:

```json
{"error": {"code": "out_of_stock", "message": "Only 3 unit(s) of 'Gaming Mouse' in stock.",
           "details": {"product_id": 8, "available": 3, "requested": 5}}}
```

| Code | HTTP | When |
|---|---|---|
| `validation_error` | 400 | Invalid or missing fields |
| `empty_cart` | 400 | Checkout with an empty cart |
| `not_found` | 404 | Unknown customer / product / order / cart item |
| `out_of_stock` | 409 | Quantity larger than stock |
| `invalid_status_transition` | 409 | e.g. `CONFIRMED → DELIVERED` |

Order status flow: `PENDING → CONFIRMED → SHIPPED → DELIVERED`, and `PENDING/CONFIRMED → CANCELLED` (stock is returned).

A Postman collection with the happy path and the error cases is in `docs/Group11.postman_collection.json`.

## Run locally

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt

# terminal 1 – local SQS emulator (same API as AWS SQS)
moto_server -p 4566

# terminal 2 – web app
export SQS_ENDPOINT_URL=http://localhost:4566 AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test
python manage.py migrate
python manage.py seed_products
python manage.py init_sqs
python manage.py runserver            # http://localhost:8000

# terminal 3 – SQS consumer (same env variables as terminal 2)
python manage.py run_sqs_consumer
```

On Windows PowerShell use `$env:SQS_ENDPOINT_URL="http://localhost:4566"` and so on.
To use real AWS SQS locally, leave `SQS_ENDPOINT_URL` unset and set your real AWS keys.

## Tests

```bash
python manage.py test -v 2
```

24 tests cover all three layers. SQS is replaced by an in-memory AWS mock (moto):
- **Data:** stock checks, checkout rollback, status transitions, cancel restores stock, idempotent notifications, DB constraints
- **Messaging:** queue + DLQ creation, publish after commit, consume and confirm, duplicate delivery, retry after SQS failure, bad messages not deleted
- **API:** endpoints, validation errors, 404/409 responses, full end-to-end flow

## Deployment (Render + AWS SQS)

**AWS (once):**
1. Create an AWS account (free tier).
2. IAM → Users → create user `group11-app` → attach an inline policy with `docs/aws-iam-policy.json`.
3. Create an access key for this user and keep it.

**Render:**
1. Sign in at render.com with GitHub → **New → Blueprint** → choose this repository (it reads `render.yaml`).
2. Enter `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` when asked.
3. Deploy. `build.sh` installs packages, runs migrations, seeds products and creates the SQS queues.

The free plan has one process, so the SQS consumer runs as a background thread inside the web service (`SQS_CONSUMER_IN_PROCESS=true`).
The free service sleeps after 15 minutes without traffic. Open the site a minute before the demo. Messages sent while it sleeps wait in SQS and are processed when it wakes up.

## Project structure

```
config/        Django settings, URLs, WSGI (starts the in-process consumer)
store/         III. Data layer   – models, migrations, services (repository), admin, seed
messaging/     II. Messaging     – SQS client, publisher (outbox), consumer, handlers, commands
api/           I. API layer      – serializers, views, URLs, error handler
frontend/      UI (HTML/CSS/JS) served by Django
docs/          architecture diagram, Postman collection, IAM policy
scripts/       commit_layer.sh – helper for committing each layer
```

## References

- Django: https://docs.djangoproject.com/
- Django REST Framework: https://www.django-rest-framework.org/
- drf-spectacular: https://drf-spectacular.readthedocs.io/
- Boto3 SQS: https://boto3.amazonaws.com/v1/documentation/api/latest/reference/services/sqs.html
- Amazon SQS Developer Guide: https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/
- Moto (AWS mock): https://docs.getmoto.org/
- Render Django deployment: https://render.com/docs/deploy-django
