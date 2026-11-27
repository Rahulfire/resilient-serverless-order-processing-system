"""
Tests for services/idempotency_service.py — AFTER version.
Proves F01 (REL04-BP04): duplicate requests return the existing order,
not a new one.

Run:
    pytest after/tests/test_idempotency.py -v
"""

import sys
import os
import unittest
from unittest.mock import MagicMock, patch

from botocore.exceptions import ClientError

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from services.idempotency_service import (
    IdempotencyService, DuplicateRequestError, IdempotencyError,
)

VALID_PAYLOAD = {
    "customer_id": "CUST101",
    "product_id":  "PROD501",
    "quantity":    2,
    "amount":      1500,
}


def _client_error(code: str) -> ClientError:
    return ClientError(
        {"Error": {"Code": code, "Message": "Simulated"}},
        "PutItem",
    )


def _make_service():
    mock_table = MagicMock()
    mock_ddb = MagicMock()
    mock_ddb.Table.return_value = mock_table
    svc = IdempotencyService(dynamodb_resource=mock_ddb)
    return svc, mock_table


class TestIdempotencyRequestHash(unittest.TestCase):

    def test_same_payload_same_hash(self):
        h1 = IdempotencyService.compute_request_hash(VALID_PAYLOAD)
        h2 = IdempotencyService.compute_request_hash(VALID_PAYLOAD)
        self.assertEqual(h1, h2)

    def test_different_payload_different_hash(self):
        h1 = IdempotencyService.compute_request_hash(VALID_PAYLOAD)
        h2 = IdempotencyService.compute_request_hash({**VALID_PAYLOAD, "quantity": 99})
        self.assertNotEqual(h1, h2)

    def test_hash_is_hex_string(self):
        h = IdempotencyService.compute_request_hash(VALID_PAYLOAD)
        self.assertEqual(len(h), 64)
        int(h, 16)  # must be valid hex


class TestIdempotencyClaim(unittest.TestCase):

    def setUp(self):
        self.svc, self.mock_table = _make_service()
        self.key = "ORDER-REQUEST-101"
        self.order_id = "ord-abc-123"
        self.req_hash = IdempotencyService.compute_request_hash(VALID_PAYLOAD)

    # ------------------------------------------------------------------
    # Happy path — first request succeeds
    # ------------------------------------------------------------------

    def test_first_request_calls_put_item(self):
        self.mock_table.put_item.return_value = {}
        self.svc.claim(self.key, self.order_id, self.req_hash)
        self.mock_table.put_item.assert_called_once()

    def test_first_request_uses_condition_expression(self):
        """F01 fix: conditional write must be present to prevent race conditions."""
        self.mock_table.put_item.return_value = {}
        self.svc.claim(self.key, self.order_id, self.req_hash)
        call_kwargs = self.mock_table.put_item.call_args[1]
        self.assertIn("ConditionExpression", call_kwargs)
        self.assertIn("attribute_not_exists", str(call_kwargs["ConditionExpression"]))

    def test_first_request_stores_ttl(self):
        self.mock_table.put_item.return_value = {}
        self.svc.claim(self.key, self.order_id, self.req_hash)
        item = self.mock_table.put_item.call_args[1]["Item"]
        self.assertIn("expires_at", item)
        self.assertGreater(item["expires_at"], 0)

    # ------------------------------------------------------------------
    # F01 proof: duplicate request raises DuplicateRequestError
    # ------------------------------------------------------------------

    def test_duplicate_request_raises_duplicate_error(self):
        """
        AFTER fix for F01: a second request with the same key raises
        DuplicateRequestError instead of creating a second order.
        """
        self.mock_table.put_item.side_effect = _client_error(
            "ConditionalCheckFailedException"
        )
        self.mock_table.get_item.return_value = {
            "Item": {
                "idempotency_key": self.key,
                "order_id":        self.order_id,
                "status":          "COMPLETED",
                "request_hash":    self.req_hash,
            }
        }
        with self.assertRaises(DuplicateRequestError) as ctx:
            self.svc.claim(self.key, self.order_id, self.req_hash)

        self.assertEqual(ctx.exception.existing_order_id, self.order_id)
        self.assertEqual(ctx.exception.existing_status, "COMPLETED")

    def test_duplicate_different_payload_raises_idempotency_error(self):
        """Reusing a key with a DIFFERENT payload is a conflict, not a duplicate."""
        different_hash = IdempotencyService.compute_request_hash(
            {**VALID_PAYLOAD, "quantity": 99}
        )
        self.mock_table.put_item.side_effect = _client_error(
            "ConditionalCheckFailedException"
        )
        self.mock_table.get_item.return_value = {
            "Item": {
                "idempotency_key": self.key,
                "order_id":        self.order_id,
                "status":          "COMPLETED",
                "request_hash":    different_hash,  # stored hash differs
            }
        }
        with self.assertRaises(IdempotencyError):
            self.svc.claim(self.key, self.order_id, self.req_hash)

    def test_dynamodb_error_raises_idempotency_error(self):
        self.mock_table.put_item.side_effect = _client_error("InternalServerError")
        with self.assertRaises(IdempotencyError):
            self.svc.claim(self.key, self.order_id, self.req_hash)

    # ------------------------------------------------------------------
    # Complete / abandon
    # ------------------------------------------------------------------

    def test_complete_calls_update_item(self):
        self.mock_table.update_item.return_value = {}
        self.svc.complete(self.key)
        self.mock_table.update_item.assert_called_once()

    def test_abandon_calls_delete_item(self):
        self.mock_table.delete_item.return_value = {}
        self.svc.abandon(self.key)
        self.mock_table.delete_item.assert_called_once_with(
            Key={"idempotency_key": self.key}
        )


if __name__ == "__main__":
    unittest.main()
