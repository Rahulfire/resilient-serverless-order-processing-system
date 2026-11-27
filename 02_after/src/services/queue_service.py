"""
Queue service — AFTER version. Fixes F02 (REL04-BP02) and F05.

Sends order messages to the SQS main queue so order acceptance is
decoupled from order processing. The API Lambda returns HTTP 202 as
soon as the message is enqueued — the worker Lambda handles the rest.
"""

import json
import logging
import os

import boto3
from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

ORDER_QUEUE_URL = os.environ.get("ORDER_QUEUE_URL", "")


class QueueServiceError(Exception):
    """Raised when SQS send fails."""


class QueueService:
    def __init__(self, sqs_client=None):
        self._sqs = sqs_client or boto3.client("sqs")

    def send_order(self, order_id: str, payload: dict) -> str:
        """
        Enqueue an order message on the SQS main queue.
        Returns the SQS MessageId on success.
        Raises QueueServiceError on failure.
        """
        message = {
            "order_id":    order_id,
            "customer_id": payload["customer_id"],
            "product_id":  payload["product_id"],
            "quantity":    payload["quantity"],
            "amount":      payload["amount"],
        }
        try:
            resp = self._sqs.send_message(
                QueueUrl=ORDER_QUEUE_URL,
                MessageBody=json.dumps(message),
                MessageAttributes={
                    "order_id": {
                        "DataType":    "String",
                        "StringValue": order_id,
                    }
                },
            )
            message_id = resp["MessageId"]
            logger.info("Order enqueued: order=%s sqs_message=%s", order_id, message_id)
            return message_id
        except ClientError as exc:
            logger.error("SQS send_message failed: %s",
                         exc.response["Error"]["Message"])
            raise QueueServiceError("Failed to enqueue order") from exc
