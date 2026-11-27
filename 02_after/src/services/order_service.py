"""
Order service — AFTER version.

Responsibilities:
  - Validate the incoming order payload.
  - Write the initial order record (status=PENDING) to DynamoDB.
  - Update the order to PROCESSED once the worker completes.

Fixes applied vs BEFORE:
  F01 — idempotency is enforced by the caller (IdempotencyService) before
        this service is called; the worker also uses a conditional update
        (attribute_not_exists) so an order is finalised only once (worker
        idempotency, guide section 5.3).
  F06 — IAM policy is scoped to PutItem + GetItem + UpdateItem only
        (enforced in template.yaml; reflected here by never calling
        DeleteItem or Scan).
"""

import logging
import os

import boto3
from botocore.exceptions import ClientError

from models.order import Order

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

ORDERS_TABLE = os.environ.get("ORDERS_TABLE", "orders")


class ValidationError(Exception):
    """Raised when the request payload fails validation."""


class OrderServiceError(Exception):
    """Raised when a DynamoDB operation fails."""


class OrderService:
    def __init__(self, dynamodb_resource=None):
        self._dynamodb = dynamodb_resource or boto3.resource("dynamodb")
        self._table = self._dynamodb.Table(ORDERS_TABLE)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def create_order(self, payload: dict) -> Order:
        """
        Validate the payload, create an Order with status=PENDING, and
        persist it. Called by the API Lambda after idempotency is claimed.
        """
        self._validate(payload)
        order = Order(
            customer_id=payload["customer_id"],
            product_id=payload["product_id"],
            quantity=int(payload["quantity"]),
            amount=float(payload["amount"]),
        )
        self._save(order)
        logger.info("Order created (PENDING): %s", order.order_id)
        return order

    def mark_processed(self, order_id: str) -> None:
        """
        Atomically update an order from PENDING → PROCESSED.
        Uses a condition expression so the update is idempotent —
        a duplicate SQS message delivery cannot re-process an already
        PROCESSED order (worker-side idempotency, guide section 5.3).
        """
        try:
            self._table.update_item(
                Key={"order_id": order_id},
                UpdateExpression="SET #s = :processed",
                ConditionExpression="#s = :pending",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues={
                    ":processed": "PROCESSED",
                    ":pending":   "PENDING",
                },
            )
            logger.info("Order marked PROCESSED: %s", order_id)
        except ClientError as exc:
            code = exc.response["Error"]["Code"]
            if code == "ConditionalCheckFailedException":
                # Already PROCESSED — safe to ignore (idempotent worker)
                logger.info("Order already PROCESSED (duplicate SQS delivery): %s", order_id)
                return
            logger.error("mark_processed failed [%s]: %s", code,
                         exc.response["Error"]["Message"])
            raise OrderServiceError("Failed to mark order as processed") from exc

    def get_order(self, order_id: str) -> dict | None:
        """Return the raw DynamoDB item or None."""
        try:
            resp = self._table.get_item(Key={"order_id": order_id})
            return resp.get("Item")
        except ClientError as exc:
            logger.error("get_order failed: %s", exc.response["Error"]["Message"])
            raise OrderServiceError("Could not retrieve order") from exc

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _validate(payload: dict) -> None:
        required = {"customer_id", "product_id", "quantity", "amount"}
        missing = required - payload.keys()
        if missing:
            raise ValidationError(
                f"Missing required fields: {', '.join(sorted(missing))}"
            )
        if int(payload["quantity"]) <= 0:
            raise ValidationError("quantity must be greater than zero")
        if float(payload["amount"]) <= 0:
            raise ValidationError("amount must be greater than zero")

    def _save(self, order: Order) -> None:
        try:
            self._table.put_item(Item=order.to_dict())
        except ClientError as exc:
            code = exc.response["Error"]["Code"]
            logger.error("put_item failed [%s]: %s", code,
                         exc.response["Error"]["Message"])
            raise OrderServiceError("Failed to save order") from exc
