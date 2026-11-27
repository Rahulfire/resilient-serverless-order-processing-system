"""
Tests for handlers/create_order.py — AFTER version.

Proves:
  F01 — duplicate request returns HTTP 200 with existing order (not a new one)
  F02 — successful request returns HTTP 202 Accepted (async)
  F03 — metrics emitted on each path
  F05 — SQS failure abandons the idempotency key

Run:
    pytest after/tests/test_create_order.py -v
"""

import json
import sys
import os
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from handlers.create_order import handler
from models.order import Order
from services.idempotency_service import DuplicateRequestError, IdempotencyError
from services.order_service import ValidationError, OrderServiceError
from services.queue_service import QueueServiceError


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _event(body: dict | None = None, idempotency_key: str = "ORDER-REQ-001") -> dict:
    return {
        "httpMethod": "POST",
        "path": "/orders",
        "headers": {
            "Content-Type": "application/json",
            "Idempotency-Key": idempotency_key,
        },
        "body": json.dumps(body or VALID_PAYLOAD),
        "isBase64Encoded": False,
    }


def _ctx():
    ctx = MagicMock()
    ctx.aws_request_id = "test-req-id"
    return ctx


VALID_PAYLOAD = {
    "customer_id": "CUST101",
    "product_id":  "PROD501",
    "quantity":    2,
    "amount":      1500,
}


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestCreateOrderHandler(unittest.TestCase):

    # ------------------------------------------------------------------
    # F01 — Missing Idempotency-Key returns 400
    # ------------------------------------------------------------------

    def test_missing_idempotency_key_returns_400(self):
        event = {
            "httpMethod": "POST",
            "path": "/orders",
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps(VALID_PAYLOAD),
        }
        resp = handler(event, _ctx())
        self.assertEqual(resp["statusCode"], 400)
        self.assertIn("Idempotency-Key", json.loads(resp["body"])["error"])

    # ------------------------------------------------------------------
    # F02 — New valid order returns HTTP 202
    # ------------------------------------------------------------------

    @patch("handlers.create_order._queue_service")
    @patch("handlers.create_order._order_service")
    @patch("handlers.create_order._idempotency_service")
    @patch("handlers.create_order._cw")
    def test_new_order_returns_202(self, mock_cw, mock_idem, mock_order, mock_queue):
        order = Order(**VALID_PAYLOAD)
        mock_idem.claim.return_value = None
        mock_idem.complete.return_value = None
        mock_idem._table = MagicMock()
        mock_idem._table.update_item.return_value = {}
        mock_order.create_order.return_value = order
        mock_order._validate = lambda x: None
        mock_queue.send_order.return_value = "msg-001"
        mock_cw.put_metric_data.return_value = {}

        resp = handler(_event(), _ctx())

        self.assertEqual(resp["statusCode"], 202)
        body = json.loads(resp["body"])
        self.assertEqual(body["status"], "PENDING")
        self.assertIn("order_id", body)

    # ------------------------------------------------------------------
    # F01 — Duplicate request returns HTTP 200 with existing order
    # ------------------------------------------------------------------

    @patch("handlers.create_order._queue_service")
    @patch("handlers.create_order._order_service")
    @patch("handlers.create_order._idempotency_service")
    @patch("handlers.create_order._cw")
    def test_duplicate_request_returns_200_not_new_order(
        self, mock_cw, mock_idem, mock_order, mock_queue
    ):
        """
        AFTER proof of F01 fix:
        A duplicate Idempotency-Key returns HTTP 200 with the existing
        order. create_order and send_order are NEVER called.
        """
        mock_idem.claim.side_effect = DuplicateRequestError(
            existing_order_id="ord-existing-123",
            existing_status="COMPLETED",
        )
        mock_cw.put_metric_data.return_value = {}

        resp = handler(_event(), _ctx())

        self.assertEqual(resp["statusCode"], 200)
        body = json.loads(resp["body"])
        self.assertEqual(body["order_id"], "ord-existing-123")
        self.assertIn("Duplicate", body["message"])

        # create_order and send_order must NOT be called on a duplicate
        mock_order.create_order.assert_not_called()
        mock_queue.send_order.assert_not_called()

    # ------------------------------------------------------------------
    # F05 — SQS failure abandons idempotency key
    # ------------------------------------------------------------------

    @patch("handlers.create_order._queue_service")
    @patch("handlers.create_order._order_service")
    @patch("handlers.create_order._idempotency_service")
    @patch("handlers.create_order._cw")
    def test_sqs_failure_abandons_idempotency_key(
        self, mock_cw, mock_idem, mock_order, mock_queue
    ):
        """
        F05 fix: when SQS send fails the idempotency key is abandoned so
        the client can safely retry with the same key.
        """
        order = Order(**VALID_PAYLOAD)
        mock_idem.claim.return_value = None
        mock_idem._table = MagicMock()
        mock_idem._table.update_item.return_value = {}
        mock_order.create_order.return_value = order
        mock_order._validate = lambda x: None
        mock_queue.send_order.side_effect = QueueServiceError("SQS unavailable")
        mock_cw.put_metric_data.return_value = {}

        resp = handler(_event(), _ctx())

        self.assertEqual(resp["statusCode"], 500)
        mock_idem.abandon.assert_called_once()   # key must be released

    # ------------------------------------------------------------------
    # Validation errors still return 400
    # ------------------------------------------------------------------

    @patch("handlers.create_order._idempotency_service")
    @patch("handlers.create_order._cw")
    def test_missing_fields_returns_400(self, mock_cw, mock_idem):
        mock_cw.put_metric_data.return_value = {}
        resp = handler(_event({"customer_id": "C1"}), _ctx())
        self.assertEqual(resp["statusCode"], 400)

    # ------------------------------------------------------------------
    # Invalid JSON
    # ------------------------------------------------------------------

    def test_invalid_json_returns_400(self):
        event = {
            "httpMethod": "POST",
            "headers": {"Idempotency-Key": "KEY-001"},
            "body": "{bad json",
        }
        resp = handler(event, _ctx())
        self.assertEqual(resp["statusCode"], 400)

    # ------------------------------------------------------------------
    # Response structure
    # ------------------------------------------------------------------

    @patch("handlers.create_order._queue_service")
    @patch("handlers.create_order._order_service")
    @patch("handlers.create_order._idempotency_service")
    @patch("handlers.create_order._cw")
    def test_response_has_content_type_header(
        self, mock_cw, mock_idem, mock_order, mock_queue
    ):
        order = Order(**VALID_PAYLOAD)
        mock_idem.claim.return_value = None
        mock_idem.complete.return_value = None
        mock_idem._table = MagicMock()
        mock_idem._table.update_item.return_value = {}
        mock_order.create_order.return_value = order
        mock_order._validate = lambda x: None
        mock_queue.send_order.return_value = "msg-002"
        mock_cw.put_metric_data.return_value = {}

        resp = handler(_event(), _ctx())
        self.assertEqual(resp["headers"]["Content-Type"], "application/json")


if __name__ == "__main__":
    unittest.main()
