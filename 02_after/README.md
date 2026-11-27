# AFTER — Resilient Serverless Order Processing System

> **This version was built by implementing every finding surfaced by the
> AWS Agent Toolkit Well-Architected Review skill, run against the BEFORE
> baseline inside Kiro.**

---

## How we got here — the Well-Architected Review

We ran the following prompt inside Kiro:

```
Use the Well-Architected Review skill of Agent Toolkit to review this project.
```

The skill read the live AWS Well-Architected Framework documentation, analysed
every file in the `before/` codebase, and produced a prioritised finding report
across all six pillars. It surfaced **10 findings** (1 Critical, 4 High, 3 Medium,
2 Low) and an Eisenhower-prioritised remediation plan.

We then implemented every finding in this `after/` version.

---

## What the Well-Architected Review skill found

### Finding F01 — CRITICAL · Reliability · REL04-BP04
**No idempotency on order creation**

The skill cited the live BP outcome directly:

> *"An idempotent operation produces the same result whether it runs once or many
> times, so a client can safely retry a request. Retries and duplicate delivery
> are normal in distributed systems."*

**Problem in BEFORE:** Every HTTP request to `POST /orders` called `uuid4()` and
wrote a new DynamoDB record regardless of whether the same order had already been
placed. A customer double-click or a network retry created two separate orders
with no detection.

**How we fixed it:**
- Added an `Idempotency-Key` header requirement on the API.
- Created a dedicated `IdempotencyTable` in DynamoDB with TTL-based expiry.
- Used a DynamoDB **conditional write** (`attribute_not_exists(idempotency_key)`)
  to claim the key atomically — the first request wins, any repeat gets the
  existing order back.
- Stored a `request_hash` (SHA-256 of the payload) so reusing the same key
  with a different payload is rejected as a conflict, not silently accepted.
- Also added **worker-side idempotency** (`PENDING → PROCESSED` conditional
  update) so a duplicate SQS delivery cannot re-process an already completed order.

**Proven by:** `test_duplicate_request_returns_200_not_new_order` and
`test_duplicate_request_raises_duplicate_error`.

---

### Finding F02 — HIGH · Reliability · REL04-BP02
**Synchronous tight coupling — no SQS queue**

The skill cited:

> *"Components interact through published interfaces or durable intermediaries,
> not direct point-to-point calls that fail together."*

**Problem in BEFORE:** The DynamoDB write happened directly in the HTTP request
path. A transient DynamoDB error (throttle, blip) immediately returned HTTP 500
to the customer with no retry path and no recovery.

**How we fixed it:**
- Added an **Amazon SQS main queue** (`order-processing-queue`).
- The `CreateOrder` Lambda now enqueues the order and returns **HTTP 202 Accepted**
  — it no longer writes to DynamoDB in the request path.
- A new **`ProcessOrder` worker Lambda** consumes from SQS, marks the order
  `PROCESSED` in DynamoDB, and uses **partial batch failure**
  (`ReportBatchItemFailures`) so only failed records are retried.

**Proven by:** `test_new_order_returns_202` and
`test_successful_processing_returns_empty_failures`.

---

### Finding F03 — HIGH · Operational Excellence · OPS01-BP01
**No application telemetry or business KPIs**

The skill cited:

> *"Your application emits metrics, logs, and traces across every layer, from
> infrastructure to business logic. You can connect a technical signal to the
> business outcome it affects."*

**Problem in BEFORE:** Only Python `logging` calls existed. There were no custom
CloudWatch metrics, no business KPIs, and no way to know in production how many
orders were received, processed, failed, or duplicated.

**How we fixed it:**
- Both Lambda handlers emit **CloudWatch custom metrics** via `put_metric_data`
  to the `OrderProcessing` namespace:
  - `OrdersReceived` — every inbound API call
  - `OrdersAccepted` — successfully enqueued
  - `DuplicateOrdersPrevented` — idempotency key already claimed
  - `OrdersProcessed` — worker completed successfully
  - `OrdersFailed` — any error path
- All log statements use **structured JSON** format for queryability.

---

### Finding F04 — HIGH · Operational Excellence / Security · OPS06-BP01 / SEC04-BP02
**Zero CloudWatch alarms or dashboards**

The skill cited:

> *"Your alarms notify the right responders when a metric crosses a defined
> threshold."*

**Problem in BEFORE:** The SAM template had zero `AWS::CloudWatch::Alarm`
resources. A Lambda error storm or DynamoDB throttle would only be discovered
when a customer complained.

**How we fixed it:** Added **6 CloudWatch alarms** in `template.yaml`:

| Alarm | Condition |
|-------|-----------|
| `create-order-errors` | CreateOrder Lambda Errors > 0 |
| `process-order-errors` | ProcessOrder Lambda Errors > 0 |
| `api-gateway-5xx` | API Gateway 5XXError > 0 |
| `order-dlq-messages` | DLQ visible messages > 0 |
| `dynamodb-system-errors` | DynamoDB SystemErrors > 0 |
| `order-queue-depth` | Queue depth > 100 |

All alarms publish to an **SNS topic** with an email subscription.

---

### Finding F05 — HIGH · Reliability · REL04-BP02
**No Dead Letter Queue**

**Problem in BEFORE:** No SQS DLQ existed. A permanently failing order message
would be silently lost with no recovery path.

**How we fixed it:**
- Added `order-processing-dlq` SQS queue.
- Set `RedrivePolicy: maxReceiveCount: 3` on the main queue — after 3 failed
  attempts the message moves to the DLQ automatically.
- Added a CloudWatch alarm on the DLQ (`ApproximateNumberOfMessagesVisible > 0`)
  so the team is notified immediately when any message lands there.
- Messages in the DLQ are retained for 14 days for inspection and redrive.

**Proven by:** `test_failed_record_returned_in_batch_item_failures`.

---

### Finding F06 — MEDIUM · Security · SEC03-BP01
**IAM policy too broad**

The skill cited:

> *"Each of your workload components or services runs under a distinct identity
> scoped to the permissions its function requires."*

**Problem in BEFORE:** SAM's `DynamoDBCrudPolicy` granted `DeleteItem` and `Scan`
— actions the `create_order` handler never calls.

**How we fixed it:** Replaced `DynamoDBCrudPolicy` with **custom inline IAM
statements** granting only what each Lambda actually needs:

- `CreateOrder`: `PutItem`, `GetItem`, `UpdateItem` on the Orders table;
  `PutItem`, `GetItem`, `UpdateItem`, `DeleteItem` on the Idempotency table;
  `SendMessage` on the SQS queue only.
- `ProcessOrder`: `UpdateItem`, `GetItem` on the Orders table;
  `ReceiveMessage`, `DeleteMessage`, `GetQueueAttributes` on the queue only.

---

### Finding F07 — MEDIUM · Operational Excellence · OPS01-BP03
**No DynamoDB dependency telemetry**

**Problem in BEFORE:** No alarm existed for DynamoDB errors or latency. A
DynamoDB throttle would surface only as a Lambda error with no prior warning.

**How we fixed it:** Added `DynamoDBErrorAlarm` (`SystemErrors > 0`) and
`QueueDepthAlarm` (queue depth > 100) in `template.yaml`.

---

### Finding F08 — MEDIUM · Security · SEC04-BP01
**No log retention policy**

**Problem in BEFORE:** Lambda logs shipped to CloudWatch Logs but no
`RetentionInDays` was set — logs could accumulate indefinitely or be pruned
unpredictably.

**How we fixed it:** Added explicit `AWS::Logs::LogGroup` resources with
`RetentionInDays: 90` for both Lambda functions in `template.yaml`.

---

### Finding F09 — LOW · Operational Excellence · OPS01-BP04
**No X-Ray distributed tracing**

**Problem in BEFORE:** No `Tracing: Active` setting; debugging latency required
log correlation only.

**How we fixed it:** Added `Tracing: Active` to the SAM `Globals` section — both
Lambda functions now emit X-Ray traces automatically.

---

### Finding F10 — LOW · Operational Excellence · OPS06-BP02
**No automated event responses**

**How we fixed it:** The SQS retry mechanism (F02) is the automated recovery
path — no manual resubmission required. After 3 retries the DLQ alarm (F05)
fires automatically.

---

## BEFORE vs AFTER — complete comparison

| Capability | BEFORE | AFTER |
|------------|--------|-------|
| Duplicate protection | ❌ None — every retry creates a new order | ✅ Idempotency-Key + DynamoDB conditional write |
| Processing model | ❌ Synchronous in HTTP path | ✅ Async via SQS — HTTP 202 Accepted |
| Failure recovery | ❌ Manual resubmission | ✅ SQS automatic retry |
| Dead Letter Queue | ❌ Not implemented | ✅ DLQ + 14-day retention + alarm |
| IAM permissions | ❌ DynamoDBCrudPolicy (too broad) | ✅ Least-privilege custom policies |
| CloudWatch alarms | ❌ Zero | ✅ 6 alarms covering Lambda, API GW, DynamoDB, DLQ |
| Custom metrics | ❌ None | ✅ OrdersReceived, Processed, Failed, DuplicatesPrevented |
| Log retention | ❌ Not configured | ✅ 90 days on both log groups |
| X-Ray tracing | ❌ Disabled | ✅ Active on both Lambdas |
| Automated responses | ❌ None | ✅ SQS retry + DLQ alarm |

---

## Architecture

```
Customer
   │
   ▼  POST /orders  (Idempotency-Key header required)
API Gateway
   │
   ▼
CreateOrder Lambda
   ├──► IdempotencyTable  (conditional write — claim key)   [F01]
   ├──► OrdersTable       (status = PENDING)
   └──► SQS Main Queue    (enqueue + return HTTP 202)        [F02]
              │
              ▼
        ProcessOrder Lambda
              ├──► OrdersTable  (conditional PENDING → PROCESSED)  [F01 worker]
              │
              ▼ (after 3 failed retries)
        SQS Dead Letter Queue                                 [F05]

CloudWatch Alarms (6) → SNS Topic → Email                    [F04, F07]
X-Ray active tracing on both Lambdas                         [F09]
Custom metrics: OrderProcessing namespace                     [F03]
Log retention: 90 days on both log groups                    [F08]
Least-privilege IAM on both Lambdas                          [F06]
```

---

## AWS services used and why

| Service | Why |
|---------|-----|
| **API Gateway** | HTTP entry point for order requests |
| **AWS Lambda** | Serverless compute — CreateOrder (API) + ProcessOrder (worker) |
| **Amazon DynamoDB** | Orders table (order state) + Idempotency table (duplicate prevention) |
| **Amazon SQS** | Decouples API from processing; provides retry, DLQ, and back-pressure |
| **Amazon CloudWatch** | Custom metrics, alarms, log groups, X-Ray traces |
| **Amazon SNS** | Alarm notifications via email |
| **AWS SAM** | Infrastructure as code — reproducible, versioned deployments |
| **AWS X-Ray** | Distributed tracing across both Lambdas |

---

## Running tests

```bash
# From the repository root
pytest after/tests/ -v --tb=short
```

**31 tests, 31 passed.** Key tests that prove the BEFORE→AFTER story:

| Test | What it proves |
|------|---------------|
| `test_duplicate_request_returns_200_not_new_order` | F01 — same key returns existing order, no duplicate created |
| `test_first_request_uses_condition_expression` | F01 — DynamoDB conditional write is present |
| `test_sqs_failure_abandons_idempotency_key` | F05 — SQS failure releases the key so the client can safely retry |
| `test_new_order_returns_202` | F02 — API returns 202 Accepted (async) |
| `test_failed_record_returned_in_batch_item_failures` | F05 — failed SQS records go to DLQ, not silently dropped |
| `test_already_processed_does_not_raise` | Worker idempotency — duplicate SQS delivery is a no-op |

---

## Deployment

```bash
cd after/infrastructure

sam build --template template.yaml

# First deploy
sam deploy --guided --template template.yaml \
  --stack-name order-processing-after-dev \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides Environment=dev AlertEmail=your@email.com

# Subsequent deploys
sam deploy --config-file samconfig.toml
```

## Manual test — prove the BEFORE→AFTER difference

**New order → HTTP 202:**
```bash
curl -X POST <ApiEndpoint> \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: ORDER-REQ-$(uuidgen)" \
  -d '{"customer_id":"CUST101","product_id":"PROD501","quantity":2,"amount":1500}'
# → HTTP 202  {"order_id": "...", "status": "PENDING", "message": "Order accepted for processing"}
```

**Duplicate request → HTTP 200, same order_id, no new record:**
```bash
KEY="ORDER-REQ-FIXED-001"
for i in 1 2; do
  curl -s -X POST <ApiEndpoint> \
    -H "Content-Type: application/json" \
    -H "Idempotency-Key: $KEY" \
    -d '{"customer_id":"CUST101","product_id":"PROD501","quantity":2,"amount":1500}'
  echo ""
done
# Call 1 → HTTP 202  (new order created)
# Call 2 → HTTP 200  (same order_id returned — duplicate prevented)
```

## Cleanup

```bash
sam delete --stack-name order-processing-after-dev
```
