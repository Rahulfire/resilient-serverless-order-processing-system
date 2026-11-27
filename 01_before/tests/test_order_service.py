"""
Tests for services/order_service.py — BEFORE version.

DynamoDB calls are intercepted with unittest.mock so no live AWS
resources are needed.

Run:
    pytest before/tests/test_order_service.py -v
"""

import sys
import os
import unittest
from decimal import Decimal
from unittest.mock import MagicMock, patch

from botocore.exceptions import ClientError

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from services.order_service import OrderService, ValidationError, OrderServiceError
from models.order import Order


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _client_error(code: str = "InternalServerError") -> ClientError:
    return ClientError(
        {"Error": {"Code": code, "Message": "Simulated AWS error"}},
        "PutItem",
    )


def _make_service() -> tuple[OrderService, MagicMock]:
    """Return (OrderService, mock_table)."""
    mock_table = MagicMock()
    mock_dynamodb = MagicMock()
    mock_dynamodb.Table.return_value = mock_table
    service = OrderService(dynamodb_resource=mock_dynamodb)
    return service, mock_table


VALID_PAYLOAD = {
    "customer_id": "CUST101",
    "product_id": "PROD501",
    "quantity": 2,
    "amount": 1500,
}


# ---------------------------------------------------------------------------
# Test cases
# ---------------------------------------------------------------------------

class TestOrderServiceValidation(unittest.TestCase):

    def setUp(self):
        self.service, self.mock_table = _make_service()

    def test_valid_payload_passes_validation(self):
        self.mock_table.put_item.return_value = {}
        order = self.service.create_order(VALID_PAYLOAD)
        self.assertIsInstance(order, Order)

    def test_missing_customer_id_raises(self):
        payload = {k: v for k, v in VALID_PAYLOAD.items() if k != "customer_id"}
        with self.assertRaises(ValidationError) as ctx:
            self.service.create_order(payload)
        self.assertIn("customer_id", str(ctx.exception))

    def test_missing_product_id_raises(self):
        payload = {k: v for k, v in VALID_PAYLOAD.items() if k != "product_id"}
        with self.assertRaises(ValidationError):
            self.service.create_order(payload)

    def test_missing_quantity_raises(self):
        payload = {k: v for k, v in VALID_PAYLOAD.items() if k != "quantity"}
        with self.assertRaises(ValidationError):
            self.service.create_order(payload)

    def test_missing_amount_raises(self):
        payload = {k: v for k, v in VALID_PAYLOAD.items() if k != "amount"}
        with self.assertRaises(ValidationError):
            self.service.create_order(payload)

    def test_zero_quantity_raises(self):
        payload = {**VALID_PAYLOAD, "quantity": 0}
        with self.assertRaises(ValidationError) as ctx:
            self.service.create_order(payload)
        self.assertIn("quantity", str(ctx.exception))

    def test_negative_quantity_raises(self):
        payload = {**VALID_PAYLOAD, "quantity": -1}
        with self.assertRaises(ValidationError):
            self.service.create_order(payload)

    def test_zero_amount_raises(self):
        payload = {**VALID_PAYLOAD, "amount": 0}
        with self.assertRaises(ValidationError) as ctx:
            self.service.create_order(payload)
        self.assertIn("amount", str(ctx.exception))


class TestOrderServiceCreation(unittest.TestCase):

    def setUp(self):
        self.service, self.mock_table = _make_service()
        self.mock_table.put_item.return_value = {}

    def test_create_order_returns_order_with_id(self):
        order = self.service.create_order(VALID_PAYLOAD)
        self.assertIsNotNone(order.order_id)
        self.assertTrue(len(order.order_id) > 0)

    def test_create_order_sets_status_created(self):
        order = self.service.create_order(VALID_PAYLOAD)
        self.assertEqual(order.status, "CREATED")

    def test_create_order_calls_put_item_once(self):
        self.service.create_order(VALID_PAYLOAD)
        self.mock_table.put_item.assert_called_once()

    def test_put_item_receives_correct_customer_id(self):
        self.service.create_order(VALID_PAYLOAD)
        call_kwargs = self.mock_table.put_item.call_args[1]
        self.assertEqual(call_kwargs["Item"]["customer_id"], "CUST101")

    def test_put_item_receives_correct_product_id(self):
        self.service.create_order(VALID_PAYLOAD)
        call_kwargs = self.mock_table.put_item.call_args[1]
        self.assertEqual(call_kwargs["Item"]["product_id"], "PROD501")

    # ------------------------------------------------------------------
    # WEAKNESS DEMONSTRATION: no idempotency means two calls → two records
    # ------------------------------------------------------------------

    def test_two_calls_produce_two_different_order_ids(self):
        """
        BEFORE weakness: there is no idempotency key check.
        Calling create_order twice with the same payload generates two
        distinct order_ids and calls put_item twice.
        """
        order_1 = self.service.create_order(VALID_PAYLOAD)
        order_2 = self.service.create_order(VALID_PAYLOAD)

        self.assertNotEqual(order_1.order_id, order_2.order_id)
        self.assertEqual(self.mock_table.put_item.call_count, 2)

    def test_no_condition_expression_in_put_item(self):
        """
        BEFORE weakness: put_item is called without a ConditionExpression,
        meaning no duplicate-prevention guard exists at the DynamoDB level.
        """
        self.service.create_order(VALID_PAYLOAD)
        call_kwargs = self.mock_table.put_item.call_args[1]
        self.assertNotIn("ConditionExpression", call_kwargs)


class TestOrderServiceFailureHandling(unittest.TestCase):

    def setUp(self):
        self.service, self.mock_table = _make_service()

    def test_dynamodb_error_raises_order_service_error(self):
        """
        BEFORE weakness: a DynamoDB failure immediately raises
        OrderServiceError — there is no queue-based retry path.
        """
        self.mock_table.put_item.side_effect = _client_error()

        with self.assertRaises(OrderServiceError):
            self.service.create_order(VALID_PAYLOAD)

    def test_get_order_returns_item_when_found(self):
        expected = {**VALID_PAYLOAD, "order_id": "ord-123", "status": "CREATED"}
        self.mock_table.get_item.return_value = {"Item": expected}

        result = self.service.get_order("ord-123")

        self.assertEqual(result["order_id"], "ord-123")

    def test_get_order_returns_none_when_not_found(self):
        self.mock_table.get_item.return_value = {}

        result = self.service.get_order("does-not-exist")

        self.assertIsNone(result)

    def test_get_order_raises_on_dynamodb_error(self):
        self.mock_table.get_item.side_effect = _client_error()

        with self.assertRaises(OrderServiceError):
            self.service.get_order("ord-123")


if __name__ == "__main__":
    unittest.main()
