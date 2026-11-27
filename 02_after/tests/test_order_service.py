"""
Tests for services/order_service.py — AFTER version.
Worker-side idempotency: mark_processed is idempotent.

Run:
    pytest after/tests/test_order_service.py -v
"""

import sys
import os
import unittest
from unittest.mock import MagicMock

from botocore.exceptions import ClientError

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from services.order_service import OrderService, ValidationError, OrderServiceError
from models.order import Order

VALID_PAYLOAD = {
    "customer_id": "CUST101",
    "product_id":  "PROD501",
    "quantity":    2,
    "amount":      1500,
}


def _client_error(code: str) -> ClientError:
    return ClientError(
        {"Error": {"Code": code, "Message": "Simulated"}},
        "Operation",
    )


def _make_service():
    mock_table = MagicMock()
    mock_ddb = MagicMock()
    mock_ddb.Table.return_value = mock_table
    return OrderService(dynamodb_resource=mock_ddb), mock_table


class TestOrderServiceValidation(unittest.TestCase):

    def setUp(self):
        self.svc, self.mock_table = _make_service()
        self.mock_table.put_item.return_value = {}

    def test_valid_payload_creates_order(self):
        order = self.svc.create_order(VALID_PAYLOAD)
        self.assertIsInstance(order, Order)
        self.assertEqual(order.status, "PENDING")

    def test_missing_customer_id_raises(self):
        with self.assertRaises(ValidationError):
            self.svc.create_order({k: v for k, v in VALID_PAYLOAD.items() if k != "customer_id"})

    def test_zero_quantity_raises(self):
        with self.assertRaises(ValidationError):
            self.svc.create_order({**VALID_PAYLOAD, "quantity": 0})

    def test_zero_amount_raises(self):
        with self.assertRaises(ValidationError):
            self.svc.create_order({**VALID_PAYLOAD, "amount": 0})


class TestMarkProcessed(unittest.TestCase):

    def setUp(self):
        self.svc, self.mock_table = _make_service()

    def test_mark_processed_calls_update_item(self):
        self.mock_table.update_item.return_value = {}
        self.svc.mark_processed("ord-123")
        self.mock_table.update_item.assert_called_once()

    def test_mark_processed_uses_condition_expression(self):
        """Worker idempotency: conditional expression must be present."""
        self.mock_table.update_item.return_value = {}
        self.svc.mark_processed("ord-123")
        kwargs = self.mock_table.update_item.call_args[1]
        self.assertIn("ConditionExpression", kwargs)

    def test_already_processed_does_not_raise(self):
        """
        Section 5.3 fix: a ConditionalCheckFailedException on mark_processed
        means the order is already PROCESSED — this must NOT raise an error.
        """
        self.mock_table.update_item.side_effect = _client_error(
            "ConditionalCheckFailedException"
        )
        # Must not raise
        self.svc.mark_processed("ord-already-done")

    def test_dynamodb_error_raises_order_service_error(self):
        self.mock_table.update_item.side_effect = _client_error("InternalServerError")
        with self.assertRaises(OrderServiceError):
            self.svc.mark_processed("ord-err")


if __name__ == "__main__":
    unittest.main()
