"""
CreateOrder Lambda handler — AFTER version.

Fixes applied:
  F01 (REL04-BP04) — Idempotency-Key header accepted; DynamoDB conditional
                     write prevents duplicate orders on retry.
  F02 (REL04-BP02) — Order enqueued to SQS; returns HTTP 202 Accepted;
                     decoupled from processing.
  F03 (OPS01-BP01) — CloudWatch custom metrics: OrdersReceived,
                     OrdersProcessed, DuplicateOrdersPrevented, OrdersFailed.
  F05              — SQS send failure abandons the idempotency key so the
                     client can retry with the same key safely.
  F08 (SEC04-BP01) — Structured JSON logs; no sensitive fields logged.
  F09 (OPS01-BP04) — X-Ray active tracing enabled via SAM template.

Request:
  POST /orders
  Header: Idempotency-Key: <client-generated UUID>
  Body:   { customer_id, product_id, quantity, amount }

Responses:
  202 — order accepted for async processing (new order)
  200 — duplicate request; returns existing order
  400 — validation error or missing Idempotency-Key
  500 — internal error
"""

import json
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import boto3

from services.idempotency_service import (
    IdempotencyService, DuplicateRequestError, IdempotencyError,
)
from services.order_service import OrderService, ValidationError, OrderServiceError
from services.queue_service import QueueService, QueueServiceError

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

# Module-level singletons — reused across warm starts
_order_service      = OrderService()
_idempotency_service = IdempotencyService()
_queue_service      = QueueService()

# CloudWatch custom metrics via put_metric_data (no Powertools dependency)
_cw = boto3.client("cloudwatch")
_METRIC_NS = os.environ.get("METRICS_NAMESPACE", "OrderProcessing")


def _put_metric(name: str, value: float = 1.0) -> None:
    """Emit a CloudWatch custom metric. Non-fatal if it fails."""
    try:
        _cw.put_metric_data(
            Namespace=_METRIC_NS,
            MetricData=[{
                "MetricName": name,
                "Value":      value,
                "Unit":       "Count",
            }],
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to emit metric %s: %s", name, exc)


def handler(event: dict, context) -> dict:
    logger.info(
        '{"event": "CreateOrderInvoked", "request_id": "%s"}',
        context.aws_request_id,
    )

    # ------------------------------------------------------------------ #
    # 1. Parse and validate Idempotency-Key header  (F01)
    # ------------------------------------------------------------------ #
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    idempotency_key = headers.get("idempotency-key", "").strip()
    if not idempotency_key:
        return _response(400, {"error": "Idempotency-Key header is required"})

    # ------------------------------------------------------------------ #
    # 2. Parse body
    # ------------------------------------------------------------------ #
    try:
        body = json.loads(event.get("body") or "{}")
    except (json.JSONDecodeError, TypeError):
        return _response(400, {"error": "Invalid JSON in request body"})

    _put_metric("OrdersReceived")  # F03

    # ------------------------------------------------------------------ #
    # 3. Validate payload
    # ------------------------------------------------------------------ #
    try:
        OrderService._validate(body)  # static — does not touch DynamoDB
    except ValidationError as exc:
        logger.warning('{"event": "ValidationFailed", "reason": "%s"}', exc)
        return _response(400, {"error": str(exc)})

    # ------------------------------------------------------------------ #
    # 4. Check / claim idempotency key  (F01)
    # ------------------------------------------------------------------ #
    request_hash = IdempotencyService.compute_request_hash(body)
    try:
        _idempotency_service.claim(idempotency_key, "", request_hash)
        # We'll get the real order_id after create_order below; claim with
        # a placeholder and update immediately.
    except DuplicateRequestError as exc:
        logger.info(
            '{"event": "DuplicateOrderPrevented", "existing_order": "%s"}',
            exc.existing_order_id,
        )
        _put_metric("DuplicateOrdersPrevented")  # F03
        return _response(200, {
            "order_id": exc.existing_order_id,
            "status":   exc.existing_status,
            "message":  "Duplicate request — existing order returned",
        })
    except IdempotencyError as exc:
        logger.error('{"event": "IdempotencyError", "detail": "%s"}', exc)
        _put_metric("OrdersFailed")
        return _response(500, {"error": "Internal server error"})

    # ------------------------------------------------------------------ #
    # 5. Create order record in DynamoDB (status = PENDING)
    # ------------------------------------------------------------------ #
    try:
        order = _order_service.create_order(body)
    except ValidationError as exc:
        _idempotency_service.abandon(idempotency_key)
        return _response(400, {"error": str(exc)})
    except OrderServiceError as exc:
        logger.error('{"event": "OrderCreateFailed", "detail": "%s"}', exc)
        _idempotency_service.abandon(idempotency_key)
        _put_metric("OrdersFailed")
        return _response(500, {"error": "Internal server error — order not created"})

    # Update the idempotency record with the real order_id
    _idempotency_service._table.update_item(
        Key={"idempotency_key": idempotency_key},
        UpdateExpression="SET order_id = :oid",
        ExpressionAttributeValues={":oid": order.order_id},
    )

    # ------------------------------------------------------------------ #
    # 6. Enqueue to SQS  (F02 — loose coupling)
    # ------------------------------------------------------------------ #
    try:
        _queue_service.send_order(order.order_id, body)
    except QueueServiceError as exc:
        logger.error('{"event": "SQSSendFailed", "order": "%s", "detail": "%s"}',
                     order.order_id, exc)
        _idempotency_service.abandon(idempotency_key)
        _put_metric("OrdersFailed")
        return _response(500, {"error": "Internal server error — order not queued"})

    # Mark idempotency as COMPLETED
    _idempotency_service.complete(idempotency_key)
    _put_metric("OrdersAccepted")  # F03

    logger.info(
        '{"event": "OrderAccepted", "order_id": "%s"}', order.order_id
    )

    # HTTP 202 — accepted for async processing  (F02)
    return _response(202, {
        "order_id": order.order_id,
        "status":   "PENDING",
        "message":  "Order accepted for processing",
    })


def _response(status_code: int, body: dict) -> dict:
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }
