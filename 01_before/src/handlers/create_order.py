"""
CreateOrder Lambda handler — BEFORE version.

Entry point: handler(event, context)

Request (HTTP POST via API Gateway proxy integration):
  Body (JSON):
    {
      "customer_id": "CUST101",
      "product_id":  "PROD501",
      "quantity":    2,
      "amount":      1500
    }

Successful response:
  HTTP 201
  {
    "order_id":    "<uuid>",
    "customer_id": "CUST101",
    "product_id":  "PROD501",
    "quantity":    2,
    "amount":      1500,
    "status":      "CREATED",
    "created_at":  "<iso8601>"
  }

Deliberate weaknesses in this version:
  1. Duplicate requests — no idempotency key is accepted or checked.
     Each invocation creates a brand-new order_id, so retries produce
     duplicate records.
  2. Synchronous processing — the full order-creation work happens
     inside the HTTP request path.  No queue decoupling.
  3. No retry/recovery — if DynamoDB fails mid-write, the error
     surfaces immediately to the client with no retry mechanism.
  4. No DLQ — permanently failing requests are simply lost.
  5. No custom CloudWatch metrics — only default service metrics exist.
"""

import json
import logging
import sys
import os

# Allow imports from sibling packages when running inside the Lambda
# runtime (where /var/task is on the path but sub-packages may not be).
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.order_service import OrderService, ValidationError, OrderServiceError

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

# Module-level service instance so the object is reused across warm starts.
_order_service = OrderService()


def handler(event: dict, context) -> dict:
    """
    API Gateway Lambda proxy handler.

    Returns a dict that API Gateway converts to an HTTP response.
    """
    logger.info("CreateOrder invoked | request_id=%s", context.aws_request_id)

    # ------------------------------------------------------------------ #
    # 1. Parse body
    # ------------------------------------------------------------------ #
    try:
        body = json.loads(event.get("body") or "{}")
    except (json.JSONDecodeError, TypeError) as exc:
        logger.warning("Invalid JSON body: %s", exc)
        return _response(400, {"error": "Invalid JSON in request body"})

    # ------------------------------------------------------------------ #
    # 2. Create order  (no idempotency check — deliberate weakness)
    # ------------------------------------------------------------------ #
    try:
        order = _order_service.create_order(body)
    except ValidationError as exc:
        logger.warning("Validation failed: %s", exc)
        return _response(400, {"error": str(exc)})
    except OrderServiceError as exc:
        logger.error("Order creation failed: %s", exc)
        return _response(500, {"error": "Internal server error — order not created"})

    # ------------------------------------------------------------------ #
    # 3. Return success
    # ------------------------------------------------------------------ #
    logger.info("Order created successfully: %s", order.order_id)
    return _response(201, order.to_dict())


# ---------------------------------------------------------------------- #
# Helpers
# ---------------------------------------------------------------------- #

def _response(status_code: int, body: dict) -> dict:
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
        },
        "body": json.dumps(body),
    }
