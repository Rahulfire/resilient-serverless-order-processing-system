"""
ProcessOrder Lambda handler — AFTER version.

Fixes applied:
  F02 (REL04-BP02) — SQS consumer; decoupled from API path.
  F03 (OPS01-BP01) — CloudWatch custom metrics: OrdersProcessed, OrdersFailed,
                     OrdersSentToDLQ.
  F05              — DLQ configured in template.yaml; this handler raises on
                     permanent failure so SQS retries and eventually moves to DLQ.
  F08 (SEC04-BP01) — Structured JSON logs.
  F09 (OPS01-BP04) — X-Ray active tracing via SAM template.

Worker idempotency (guide section 5.3):
  mark_processed uses a conditional DynamoDB update (status = PENDING → PROCESSED)
  so a duplicate SQS message delivery cannot re-process an already PROCESSED order.

SQS event source:
  One Lambda invocation per batch. Each record is processed independently.
  Partial batch response (ReportBatchItemFailures) lets successfully processed
  messages be deleted while failed ones are retried.
"""

import json
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import boto3

from services.order_service import OrderService, OrderServiceError

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

_order_service = OrderService()
_cw = boto3.client("cloudwatch")
_METRIC_NS = os.environ.get("METRICS_NAMESPACE", "OrderProcessing")


def _put_metric(name: str, value: float = 1.0) -> None:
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
    """
    SQS batch handler with partial batch failure support.
    Returns {"batchItemFailures": [...]} for any record that fails,
    so only failed messages are retried / sent to DLQ.
    """
    batch_item_failures = []

    for record in event.get("Records", []):
        message_id = record.get("messageId", "unknown")
        try:
            _process_record(record)
        except Exception as exc:  # noqa: BLE001
            logger.error(
                '{"event": "RecordProcessingFailed", "message_id": "%s", "detail": "%s"}',
                message_id, exc,
            )
            _put_metric("OrdersFailed")
            batch_item_failures.append({"itemIdentifier": message_id})

    return {"batchItemFailures": batch_item_failures}


def _process_record(record: dict) -> None:
    body = json.loads(record["body"])
    order_id = body.get("order_id")

    if not order_id:
        logger.error('{"event": "MissingOrderId", "body": %s}', record["body"])
        raise ValueError("Missing order_id in SQS message body")

    logger.info('{"event": "ProcessingOrder", "order_id": "%s"}', order_id)

    try:
        # Worker idempotency: conditional PENDING → PROCESSED update
        _order_service.mark_processed(order_id)
        _put_metric("OrdersProcessed")
        logger.info('{"event": "OrderProcessed", "order_id": "%s"}', order_id)
    except OrderServiceError as exc:
        logger.error(
            '{"event": "MarkProcessedFailed", "order_id": "%s", "detail": "%s"}',
            order_id, exc,
        )
        raise
