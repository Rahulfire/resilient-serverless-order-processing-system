# Resilient Serverless Order Processing System

> A hackathon project demonstrating how the **AWS Agent Toolkit
> Well-Architected Review skill** (run inside Kiro) surfaced real
> reliability, security, and observability gaps in a serverless
> e-commerce application — and how I fixed every one of them.

---

## Project overview

Article for, Let the Agent Review you:https://builder.aws.com/project/3Mj5LWAXjL70mWWnAV2FPnR6iOS/from-basic-to-production-ready-improving-a-serverless-order-processing-system-with-aws-well-architected-review


Demo Video: https://www.youtube.com/watch?v=XZBOnyHFHZM



![alt text](before-after.png)

A customer places an order in an e-commerce application. The system
must accept the order, store it, process it reliably, prevent accidental
duplicates, recover from temporary failures, isolate permanently failed
work, and provide operational visibility.

We built two versions of the same application:

| Version | Description |
|---------|-------------|
| **BEFORE** | Basic serverless app — works for normal requests but has deliberate, documented reliability weaknesses |
| **AFTER** | Improved app built by implementing every finding the Well-Architected Review skill surfaced |

---

## The Well-Architected Review

We ran the AWS Agent Toolkit Well-Architected Review skill inside **Kiro**
using the prompt:

```
Use the Well-Architected Review skill of Agent Toolkit to review this project.
```

The skill read the live AWS Well-Architected Framework documentation, analysed
every file in `before/`, and produced a prioritised finding report across all
six pillars. It surfaced **10 findings** and an Eisenhower-prioritised
remediation plan.

### Findings summary

| ID | Pillar | Severity | Well-Architected BP | Problem found |
|----|--------|----------|---------------------|---------------|
| F01 | Reliability | **Critical** | REL04-BP04 | No idempotency — every retry creates a duplicate order |
| F02 | Reliability | **High** | REL04-BP02 | Synchronous tight coupling — DynamoDB write in HTTP path, no SQS queue |
| F03 | Operational Excellence | **High** | OPS01-BP01 | No application telemetry or business KPIs |
| F04 | Operational Excellence / Security | **High** | OPS06-BP01 / SEC04-BP02 | Zero CloudWatch alarms or dashboards |
| F05 | Reliability | **High** | REL04-BP02 | No Dead Letter Queue — permanently failed work is silently lost |
| F06 | Security | **Medium** | SEC03-BP01 | IAM policy too broad (`DynamoDBCrudPolicy` grants unused `DeleteItem` + `Scan`) |
| F07 | Operational Excellence | **Medium** | OPS01-BP03 | No DynamoDB dependency telemetry |
| F08 | Security | **Medium** | SEC04-BP01 | No log retention policy on CloudWatch log groups |
| F09 | Operational Excellence | **Low** | OPS01-BP04 | No X-Ray distributed tracing |
| F10 | Operational Excellence | **Low** | OPS06-BP02 | No automated event responses |

### Selected recommendation

The skill's top recommendation was **F01 — REL04-BP04 Make mutating operations
idempotent**, quoting the live BP outcome directly:

> *"An idempotent operation produces the same result whether it runs once or many
> times, so a client can safely retry a request. Retries and duplicate delivery
> are normal in distributed systems."*

We implemented F01 as the primary fix and all remaining findings alongside it.

---

## BEFORE — Basic serverless order processing

### Architecture

```
Customer
   │
   ▼
API Gateway  POST /orders
   │
   ▼
CreateOrder Lambda
   │
   ▼  put_item (plain — no condition expression)
DynamoDB orders table
   │
   ▼
HTTP 201 Created
```

### Deliberate weaknesses

| # | Area | Weakness |
|---|------|----------|
| 1 | Duplicate protection | No idempotency key — each retry creates a new `order_id` and a new record |
| 2 | Processing | Fully synchronous — all work in the HTTP request path |
| 3 | Failure handling | No queue-based retry — a DynamoDB error immediately returns HTTP 500 |
| 4 | DLQ | Not implemented — permanently failing work is lost |
| 5 | Monitoring | Basic service metrics only — no custom metrics, no alarms |
| 6 | Observability | No X-Ray tracing, no structured logs, no business KPIs |

### Proving the bugs exist

```bash
# Two requests with the same payload → two separate order records (the bug)
for i in 1 2; do
  curl -s -X POST <BeforeApiEndpoint> \
    -H "Content-Type: application/json" \
    -d '{"customer_id":"CUST101","product_id":"PROD501","quantity":2,"amount":1500}'
  echo ""
done
# Both return HTTP 201 with DIFFERENT order_ids — duplicate created
```

---

## AFTER — Resilient serverless order processing

Built by implementing every finding from the Well-Architected Review.

### Architecture

```
Customer
   │
   ▼  POST /orders  (Idempotency-Key header required)
API Gateway
   │
   ▼
CreateOrder Lambda
   ├──► IdempotencyTable  (attribute_not_exists conditional write)   [F01]
   ├──► OrdersTable       (status = PENDING)
   └──► SQS Main Queue    (enqueue → return HTTP 202 Accepted)        [F02]
              │
              ▼
        ProcessOrder Lambda
              ├──► OrdersTable  (conditional PENDING → PROCESSED)    [F01 worker]
              │
              ▼ after 3 failed retries
        SQS Dead Letter Queue                                         [F05]

CloudWatch Alarms (6) → SNS Topic → Email                            [F04, F07]
X-Ray active tracing on both Lambdas                                 [F09]
Custom metrics in OrderProcessing namespace                           [F03]
Log retention 90 days on both log groups                             [F08]
Least-privilege IAM on both Lambdas                                  [F06]
```

### How each finding was resolved

**F01 — CRITICAL — Idempotency (REL04-BP04)**
Added `Idempotency-Key` header requirement. Created a DynamoDB
`IdempotencyTable` with TTL. Used `attribute_not_exists` conditional write to
claim the key atomically — first request wins, any repeat gets the existing
order back with HTTP 200. Worker also uses a conditional `PENDING → PROCESSED`
update so a duplicate SQS delivery cannot re-process a completed order.

**F02 — HIGH — SQS queue (REL04-BP02)**
Added `order-processing-queue` SQS queue. `CreateOrder` Lambda enqueues the
order and returns HTTP 202. New `ProcessOrder` worker Lambda consumes from SQS
with partial batch failure (`ReportBatchItemFailures`).

**F03 — HIGH — Custom metrics (OPS01-BP01)**
Both Lambda handlers emit CloudWatch custom metrics via `put_metric_data`:
`OrdersReceived`, `OrdersAccepted`, `DuplicateOrdersPrevented`,
`OrdersProcessed`, `OrdersFailed`.

**F04 — HIGH — Alarms (OPS06-BP01 / SEC04-BP02)**
Added 6 `AWS::CloudWatch::Alarm` resources and an SNS topic in `template.yaml`:
Lambda errors (×2), API GW 5XX, DLQ messages, DynamoDB errors, queue depth.

**F05 — HIGH — Dead Letter Queue**
Added `order-processing-dlq` with `RedrivePolicy: maxReceiveCount: 3` and a
CloudWatch alarm on `ApproximateNumberOfMessagesVisible > 0`.

**F06 — MEDIUM — Least-privilege IAM (SEC03-BP01)**
Replaced `DynamoDBCrudPolicy` with custom inline policies granting only the
actions each Lambda actually calls (`PutItem`, `GetItem`, `UpdateItem`,
`SendMessage`).

**F07 — MEDIUM — DynamoDB telemetry (OPS01-BP03)**
Added `DynamoDBErrorAlarm` and `QueueDepthAlarm` in `template.yaml`.

**F08 — MEDIUM — Log retention (SEC04-BP01)**
Added `AWS::Logs::LogGroup` with `RetentionInDays: 90` for both Lambdas.

**F09 — LOW — X-Ray tracing (OPS01-BP04)**
Added `Tracing: Active` to SAM Globals.

**F10 — LOW — Automated responses (OPS06-BP02)**
SQS retry (F02) is the automated recovery path.

### Proving the fixes work

```bash
KEY="ORDER-REQ-FIXED-001"

# First call → HTTP 202 (new order, enqueued)
curl -s -X POST <AfterApiEndpoint> \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: $KEY" \
  -d '{"customer_id":"CUST101","product_id":"PROD501","quantity":2,"amount":1500}'

# Second call (same key) → HTTP 200 (same order_id — no duplicate)
curl -s -X POST <AfterApiEndpoint> \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: $KEY" \
  -d '{"customer_id":"CUST101","product_id":"PROD501","quantity":2,"amount":1500}'
```

---

## BEFORE vs AFTER — complete comparison

| Capability | BEFORE | AFTER |
|------------|--------|-------|
| Duplicate protection | ❌ None | ✅ Idempotency-Key + conditional write |
| Processing model | ❌ Synchronous, HTTP 201 | ✅ Async via SQS, HTTP 202 |
| Failure recovery | ❌ Manual resubmission | ✅ SQS automatic retry |
| Dead Letter Queue | ❌ Not implemented | ✅ DLQ + 14-day retention + alarm |
| IAM permissions | ❌ DynamoDBCrudPolicy (too broad) | ✅ Least-privilege custom policies |
| CloudWatch alarms | ❌ Zero | ✅ 6 alarms |
| Custom metrics | ❌ None | ✅ 5 business metrics |
| Log retention | ❌ Not configured | ✅ 90 days |
| X-Ray tracing | ❌ Disabled | ✅ Active on both Lambdas |
| Automated responses | ❌ None | ✅ SQS retry + DLQ alarm |

---

## Repository structure

```
resilient-serverless-order-processing-system/
├── before/                          # BEFORE baseline
│   ├── src/
│   │   ├── handlers/create_order.py
│   │   ├── services/order_service.py
│   │   └── models/order.py
│   ├── infrastructure/template.yaml
│   └── tests/
│       ├── test_create_order.py
│       └── test_order_service.py
│
├── after/                           # AFTER — all findings fixed
│   ├── src/
│   │   ├── handlers/
│   │   │   ├── create_order.py      # F01 idempotency + F02 SQS + F03 metrics
│   │   │   └── process_order.py     # F02 worker + F05 partial batch failure
│   │   ├── services/
│   │   │   ├── idempotency_service.py   # F01 conditional write
│   │   │   ├── order_service.py         # F01 worker idempotency
│   │   │   └── queue_service.py         # F02 SQS send
│   │   └── models/order.py
│   ├── infrastructure/template.yaml # F04–F09 alarms, DLQ, log groups, IAM
│   └── tests/
│       ├── test_create_order.py     # Proves F01, F02, F05
│       ├── test_idempotency.py      # Proves F01 conditional write
│       ├── test_order_service.py    # Proves worker idempotency
│       └── test_process_order.py    # Proves F02, F05 partial batch failure
│
├── aws-well-architected-review-report.md   # Full review output
├── aws-well-architected-review-report.pdf  # PDF version
├── aws-well-architected-review-ledger/     # Evidence ledger (BP-level detail)
├── requirements.txt
├── requirements-dev.txt
├── pytest.ini
└── README.md
```

---

## AWS Well-Architected pillars demonstrated

| Pillar | How the AFTER version addresses it |
|--------|------------------------------------|
| **Reliability** | Idempotency (F01), SQS retry (F02), DLQ (F05) |
| **Operational Excellence** | Custom metrics (F03), CloudWatch alarms (F04), X-Ray (F09) |
| **Security** | Least-privilege IAM (F06), log retention (F08) |
| **Performance Efficiency** | Async processing via SQS decouples API latency from order processing |
| **Cost Optimization** | Serverless PAY_PER_REQUEST throughout; no idle resources |

---

## Running tests

```bash
# BEFORE tests (29 tests — prove the bugs exist)
pytest before/tests/ -v

# AFTER tests (31 tests — prove the fixes work)
pytest after/tests/ -v
```

---

## Deployment

```bash
# Deploy BEFORE
cd before/infrastructure
sam build --template template.yaml
sam deploy --guided --stack-name order-processing-before-dev --capabilities CAPABILITY_IAM

# Deploy AFTER
cd after/infrastructure
sam build --template template.yaml
sam deploy --guided --stack-name order-processing-after-dev \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides Environment=dev AlertEmail=your@email.com
```

---

## AWS services used

| Service | BEFORE | AFTER |
|---------|--------|-------|
| API Gateway | ✅ | ✅ |
| AWS Lambda | ✅ (1 function) | ✅ (2 functions) |
| Amazon DynamoDB | ✅ (orders table) | ✅ (orders + idempotency tables) |
| Amazon SQS | ❌ | ✅ (main queue + DLQ) |
| Amazon CloudWatch | Basic metrics only | ✅ Custom metrics + 6 alarms |
| Amazon SNS | ❌ | ✅ Alarm notifications |
| AWS X-Ray | ❌ | ✅ Active tracing |
| AWS SAM | ✅ | ✅ |
