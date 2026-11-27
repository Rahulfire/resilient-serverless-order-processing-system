"""
Order service for the BEFORE version.

Responsibilities:
  - Validate the incoming order payload.
  - Write the order record to DynamoDB.

Deliberate weaknesses in this version:
  - No idempotency check: every call creates a new order_id and a new
    DynamoDB record, so a duplicate HTTP request produces two orders.
  - No queue-based retry: if put_item raises, the error propagates
    straight to the caller with no recovery path.
  - No Dead Letter Queue: permanently failed work is simply lost.
  - No custom CloudWatch metrics: observability is limited to the
    default Lambda and DynamoDB service metrics.
"""

import logging
import os

import boto3
from boto3.dynamodb.conditions import Attr
from botocore.exceptions import ClientError

from models.order import Order

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

ORDERS_TABLE = os.environ.get("ORDERS_TABLE", "orders")


class ValidationError(Exception):
    """Raised when the request payload is missing required fields."""


class OrderServiceError(Exception):
    """Raised when DynamoDB write fails."""


class OrderService:
    def __init__(self, dynamodb_resource=None):
        self._dynamodb = dynamodb_resource or boto3.resource("dynamodb")
        self._table = self._dynamodb.Table(ORDERS_TABLE)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def create_order(self, payload: dict) -> Order:
        """
        Validate the payload, create an Order, and persist it to DynamoDB.

        WEAKNESS: Every call generates a fresh order_id via uuid.uuid4().
        If the client retries (e.g. after a timeout), a second record is
        written.  There is no idempotency key check.
        """
        self._validate(payload)

        order = Order(
            customer_id=payload["customer_id"],
            product_id=payload["product_id"],
            quantity=int(payload["quantity"]),
            amount=float(payload["amount"]),
        )

        self._save(order)
        logger.info("Order created: %s", order.order_id)
        return order

    def get_order(self, order_id: str) -> dict | None:
        """Return the raw DynamoDB item for the given order_id, or None."""
        try:
            response = self._table.get_item(Key={"order_id": order_id})
            return response.get("Item")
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
            raise ValidationError(f"Missing required fields: {', '.join(sorted(missing))}")

        if int(payload["quantity"]) <= 0:
            raise ValidationError("quantity must be greater than zero")

        if float(payload["amount"]) <= 0:
            raise ValidationError("amount must be greater than zero")

    def _save(self, order: Order) -> None:
        """
        Write the order to DynamoDB.

        WEAKNESS: A plain put_item is used with no condition expression.
        Concurrent requests with the same logical intent each write their
        own record under a different order_id.
        """
        try:
            self._table.put_item(Item=order.to_dict())
        except ClientError as exc:
            error_code = exc.response["Error"]["Code"]
            logger.error("DynamoDB put_item failed [%s]: %s", error_code,
                         exc.response["Error"]["Message"])
            raise OrderServiceError("Failed to save order") from exc
