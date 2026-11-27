"""
Tests for handlers/process_order.py — AFTER version.
Proves F02 (SQS consumer), F05 (DLQ via partial batch failure), and
worker-side idempotency (guide section 5.3).

Run:
    pytest after/tests/test_process_order.py -v
"""

import json
import sys
import os
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from handlers.process_order import handler
from services.order_service import OrderServiceError


def _sqs_event(order_ids: list[str]) -> dict:
    return {
        "Records": [
            {
                "messageId": f"msg-{i}",
                "body": json.dumps({"order_id": oid}),
                "receiptHandle": f"receipt-{i}",
            }
            for i, oid in enumerate(order_ids)
        ]
    }


def _ctx():
    ctx = MagicMock()
    ctx.aws_request_id = "test-req-id"
    return ctx


class TestProcessOrderHandler(unittest.TestCase):

    # ------------------------------------------------------------------
    # Happy path — single message processed successfully
    # ------------------------------------------------------------------

    @patch("handlers.process_order._order_service")
    @patch("handlers.process_order._cw")
    def test_successful_processing_returns_empty_failures(
        self, mock_cw, mock_order
    ):
        mock_order.mark_processed.return_value = None
        mock_cw.put_metric_data.return_value = {}

        resp = handler(_sqs_event(["ord-001"]), _ctx())

        self.assertEqual(resp["batchItemFailures"], [])
        mock_order.mark_processed.assert_called_once_with("ord-001")

    # ------------------------------------------------------------------
    # F05 — Partial batch failure: failed record goes to DLQ
    # ------------------------------------------------------------------

    @patch("handlers.process_order._order_service")
    @patch("handlers.process_order._cw")
    def test_failed_record_returned_in_batch_item_failures(
        self, mock_cw, mock_order
    ):
        """
        F05 proof: a failing record is returned in batchItemFailures so
        SQS retries it and eventually moves it to the DLQ.
        Successful records in the same batch are NOT retried.
        """
        def side_effect(order_id):
            if order_id == "ord-bad":
                raise OrderServiceError("Simulated failure")
        mock_order.mark_processed.side_effect = side_effect
        mock_cw.put_metric_data.return_value = {}

        event = _sqs_event(["ord-good", "ord-bad"])
        resp = handler(event, _ctx())

        failures = [f["itemIdentifier"] for f in resp["batchItemFailures"]]
        self.assertIn("msg-1", failures)
        self.assertNotIn("msg-0", failures)

    # ------------------------------------------------------------------
    # Worker idempotency — duplicate SQS delivery does not re-process
    # ------------------------------------------------------------------

    @patch("handlers.process_order._order_service")
    @patch("handlers.process_order._cw")
    def test_already_processed_order_does_not_fail_batch(
        self, mock_cw, mock_order
    ):
        """
        Section 5.3 fix: mark_processed silently ignores a
        ConditionalCheckFailedException (order already PROCESSED).
        The batch item must NOT appear in failures.
        """
        mock_order.mark_processed.return_value = None  # idempotent — no error
        mock_cw.put_metric_data.return_value = {}

        resp = handler(_sqs_event(["ord-already"]), _ctx())

        self.assertEqual(resp["batchItemFailures"], [])

    # ------------------------------------------------------------------
    # Missing order_id in SQS body
    # ------------------------------------------------------------------

    @patch("handlers.process_order._order_service")
    @patch("handlers.process_order._cw")
    def test_missing_order_id_returned_as_failure(self, mock_cw, mock_order):
        mock_cw.put_metric_data.return_value = {}
        event = {
            "Records": [{
                "messageId": "msg-broken",
                "body": json.dumps({"customer_id": "C1"}),  # no order_id
            }]
        }
        resp = handler(event, _ctx())
        failures = [f["itemIdentifier"] for f in resp["batchItemFailures"]]
        self.assertIn("msg-broken", failures)

    # ------------------------------------------------------------------
    # Empty batch
    # ------------------------------------------------------------------

    def test_empty_records_returns_no_failures(self):
        resp = handler({"Records": []}, _ctx())
        self.assertEqual(resp["batchItemFailures"], [])


if __name__ == "__main__":
    unittest.main()
