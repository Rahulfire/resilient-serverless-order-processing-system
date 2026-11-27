"""
Idempotency service — AFTER version. Fixes F01 (REL04-BP04).

Implements DynamoDB conditional-write idempotency so repeated submissions
of the same Idempotency-Key return the existing result instead of creating
a new order. Uses attribute_not_exists to claim the key atomically,
preventing race conditions on simultaneous duplicate requests.

TTL-based expiry keeps the table lean (default 24 h).
"""

import hashlib
import json
import logging
import os
import time

import boto3
from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

IDEMPOTENCY_TABLE = os.environ.get("IDEMPOTENCY_TABLE", "idempotency")
TTL_SECONDS = int(os.environ.get("IDEMPOTENCY_TTL_SECONDS", str(24 * 3600)))


class IdempotencyError(Exception):
    """Raised on unexpected DynamoDB errors during idempotency operations."""


class DuplicateRequestError(Exception):
    """Raised when the idempotency key was already claimed (duplicate request)."""

    def __init__(self, existing_order_id: str, existing_status: str):
        self.existing_order_id = existing_order_id
        self.existing_status = existing_status
        super().__init__(
            f"Duplicate request: order {existing_order_id} already {existing_status}"
        )


class IdempotencyService:
    def __init__(self, dynamodb_resource=None):
        self._dynamodb = dynamodb_resource or boto3.resource("dynamodb")
        self._table = self._dynamodb.Table(IDEMPOTENCY_TABLE)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @staticmethod
    def compute_request_hash(payload: dict) -> str:
        """Return a stable SHA-256 hex digest of the request payload."""
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()

    def claim(self, idempotency_key: str, order_id: str, request_hash: str) -> None:
        """
        Atomically claim the idempotency key for a new order.

        Uses attribute_not_exists so only the first caller succeeds.
        Raises DuplicateRequestError when the key is already claimed.
        Raises IdempotencyError on unexpected DynamoDB failures.
        """
        expires_at = int(time.time()) + TTL_SECONDS
        try:
            self._table.put_item(
                Item={
                    "idempotency_key": idempotency_key,
                    "order_id":        order_id,
                    "status":          "IN_PROGRESS",
                    "request_hash":    request_hash,
                    "expires_at":      expires_at,
                },
                ConditionExpression="attribute_not_exists(idempotency_key)",
            )
            logger.info("Idempotency key claimed: key=%s order=%s", idempotency_key, order_id)
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                existing = self._get(idempotency_key)
                if existing:
                    # Same payload → safe duplicate; different payload → conflict
                    if existing.get("request_hash") != request_hash:
                        raise IdempotencyError(
                            "Idempotency key reused with a different payload"
                        ) from exc
                    raise DuplicateRequestError(
                        existing_order_id=existing["order_id"],
                        existing_status=existing.get("status", "IN_PROGRESS"),
                    ) from exc
                raise IdempotencyError("Idempotency check failed") from exc
            logger.error("DynamoDB error during claim: %s", exc.response["Error"]["Message"])
            raise IdempotencyError("Failed to claim idempotency key") from exc

    def complete(self, idempotency_key: str) -> None:
        """Mark the idempotency record as COMPLETED after the order is enqueued."""
        try:
            self._table.update_item(
                Key={"idempotency_key": idempotency_key},
                UpdateExpression="SET #s = :completed",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues={":completed": "COMPLETED"},
            )
        except ClientError as exc:
            # Non-fatal — the order was already enqueued; log and continue.
            logger.warning(
                "Could not mark idempotency key as COMPLETED: %s",
                exc.response["Error"]["Message"],
            )

    def abandon(self, idempotency_key: str) -> None:
        """
        Delete an IN_PROGRESS record when SQS send fails so the client
        can retry with the same key. Fixes the gap described in section 5.2
        of the project guide.
        """
        try:
            self._table.delete_item(Key={"idempotency_key": idempotency_key})
            logger.info("Idempotency key abandoned (SQS failed): %s", idempotency_key)
        except ClientError as exc:
            logger.warning("Could not abandon idempotency key: %s",
                           exc.response["Error"]["Message"])

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _get(self, idempotency_key: str) -> dict | None:
        try:
            resp = self._table.get_item(Key={"idempotency_key": idempotency_key})
            return resp.get("Item")
        except ClientError:
            return None
