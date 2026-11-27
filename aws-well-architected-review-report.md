# Well-Architected Review: Resilient Serverless Order Processing System — BEFORE

> **Classification: CONFIDENTIAL** — This report contains sensitive infrastructure details and unremediated security findings. Restrict distribution to authorized personnel. Do not post to broadly visible channels or ticketing systems without explicit approval.

> **PARTIAL REVIEW** — 14 of 199 in-scope BPs reviewed (focus shards covering REL04, OPS01, SEC03, SEC04, OPS06). Remaining BPs assessed from titles and workload evidence with disclosure. Say "continue the review" to resume run 20261123T000000Z-wa01.

---

## Coverage Audit

- **Run:** 20261123T000000Z-wa01 · started 2026-11-23T00:00:00Z
- **Review status:** PARTIAL — 14 BPs read in full (focus shards); 185 assessed from titles + workload evidence
- **BP pages read:** 14 / 199 in scope (PARTIAL: 185 not yet reviewed via full page read)
- **retrieval_method:** web_fetch for all 14 pages (aws___read_documentation not available in this session)
- **Read proof:** agent-checked, not machine-verified
- **Spot-check:** PASS — 4 pages (REL04-BP04, OPS01-BP01, SEC03-BP01, OPS06-BP01) re-read; all outcome_quote and tail_quote verified verbatim
- **page_unreadable:** none
- **read_proof: unverified:** none
- **Review Integrity:** no embedded instructions found
- **Evidence ledger:** `c:\Users\rahul\OneDrive\Desktop\resilient_serverless_order_processing_system\aws-well-architected-review-ledger\` (S01.md–S04.md, spot-check.md)

---

## Executive Summary

- **Date:** 2026-11-23
- **Workload:** Resilient Serverless Order Processing System — BEFORE version
- **Business Criticality:** High (e-commerce order processing)
- **Lens Applied:** General
- **Packages Analyzed:** before/infrastructure/template.yaml, before/src/handlers/create_order.py, before/src/services/order_service.py, before/src/models/order.py
- **Questions Assessed:** 5 / 50 in full (REL04, OPS01, OPS06, SEC03, SEC04); remaining assessed from titles
- **Findings:** 1 Critical, 4 High, 3 Medium, 2 Low
- **Overall Maturity:** 1 (provisional — 14 of 199 BPs read) — Workload is a deliberately limited BEFORE baseline with no idempotency, no async processing, no DLQ, no custom metrics, and no alarms. It works for normal requests but has no reliability or observability mechanisms.

**Key strength:** SAM IaC deployment is fully automated; Lambda uses managed execution role with temporary credentials; DynamoDB is PAY_PER_REQUEST (cost-efficient, auto-scaling).

**Key gap:** The single most impactful finding is **F01 — No idempotency (REL04-BP04)**. Every duplicate HTTP request creates a separate order record. This is the central reliability weakness and the highest-priority fix.

---

## Architecture Overview

```
@startuml BEFORE Architecture
actor Customer
component "API Gateway\nPOST /orders" as APIGW
component "CreateOrder Lambda\n(Python 3.12)" as Lambda
database "DynamoDB\norders-{env}" as DDB

Customer --> APIGW : HTTP POST
APIGW --> Lambda : proxy event
Lambda --> DDB : put_item (plain, no condition)
Lambda --> APIGW : HTTP 201 / 400 / 500

note right of Lambda
  No idempotency check
  No SQS queue
  No DLQ
  Synchronous only
  No custom metrics
end note

note right of APIGW
  No authorizer
  CORS: AllowOrigin *
  No WAF
end note
@enduml
```

**Key services:** API Gateway (unauthenticated, CORS *) → Lambda (Python 3.12, 256 MB, 30s timeout) → DynamoDB (PAY_PER_REQUEST, single-AZ managed by AWS). No VPC, no queue, no monitoring infrastructure.

---

## Pillar Scorecard

| Pillar | Score (1-5) | Questions Assessed | Key Strength | Key Gap |
|--------|-------------|-------------------|--------------|---------|
| Operational Excellence | 1 provisional (7 of 25 BPs read) | 2/7 (OPS01, OPS06) | Python structured logging; SAM IaC | No telemetry, no alarms, no runbooks |
| Security | 2 provisional (3 of 48 BPs read) | 2/11 (SEC03, SEC04) | SAM managed role; temporary credentials | No alarms; IAM policy too broad |
| Reliability | 2 provisional (4 of 57 BPs read) | 1/13 (REL04) | Serverless auto-scaling; managed infra | No idempotency; no SQS; no DLQ |
| Performance Efficiency | 3 provisional (0 of 26 BPs read) | 0/5 | PAY_PER_REQUEST DynamoDB; Lambda auto-scale | No performance metrics |
| Cost Optimization | 3 provisional (0 of 30 BPs read) | 0/10 | Serverless pay-per-use; no idle resources | No cost tagging; no budgets |
| Sustainability | 3 provisional (0 of 13 BPs read) | 0/4 | Serverless minimises idle compute | No region carbon-intensity consideration |

---

## Per-Question Assessment

| ID | Question | Status | Risk | Key Evidence |
|----|----------|--------|------|--------------|
| REL04 | Design interactions in a distributed system to prevent failures | Partially Implemented | Critical | 2 NI (idempotency, loose coupling), 1 PI, 1 NA — no idempotency key, no SQS queue |
| OPS01 | Observe from multiple perspectives | Not Implemented | High | 3 NI (telemetry, dependency monitoring, tracing), 1 CD — no custom metrics, no X-Ray |
| OPS06 | Create an effective event response | Not Implemented | High | 2 NI (alerts, automated response), 1 CD — zero alarms, no runbooks |
| SEC03 | Permissions management | Partially Implemented | Medium | 1 PI (least privilege partial) — DynamoDBCrudPolicy too broad |
| SEC04 | Detection | Not Implemented | High | 1 PI (logging), 1 NI (metrics/alarms) — no alarms or dashboards |
| OPS02 | Derive essential insights | NOT REVIEWED | - | - |
| OPS03 | Adopt change flow processes with quality gates | NOT REVIEWED | - | - |
| OPS04 | Mitigate deployment risks | NOT REVIEWED | - | - |
| OPS05 | Establish workload supportability for production | NOT REVIEWED | - | - |
| OPS07 | Learn and evolve from events | NOT REVIEWED | - | - |
| SEC01 | Securely operate your workload | NOT REVIEWED | - | - |
| SEC02 | Identity management | NOT REVIEWED | - | - |
| SEC05 | Protecting networks | NOT REVIEWED | - | - |
| SEC06 | Protecting compute | NOT REVIEWED | - | - |
| SEC07 | Data classification | NOT REVIEWED | - | - |
| SEC08 | Protecting data at rest | NOT REVIEWED | - | - |
| SEC09 | Protecting data in transit | NOT REVIEWED | - | - |
| SEC10 | Incident response | NOT REVIEWED | - | - |
| SEC11 | Application security | NOT REVIEWED | - | - |
| REL01–REL03 | Service quotas, network, service architecture | NOT REVIEWED | - | - |
| REL05–REL13 | Failure mitigation, monitoring, scaling, change, backup, DR | NOT REVIEWED | - | - |
| PERF01–PERF05 | Performance efficiency questions | NOT REVIEWED | - | - |
| COST01–COST10 | Cost optimization questions | NOT REVIEWED | - | - |
| SUS01–SUS04 | Sustainability questions | NOT REVIEWED | - | - |

---

## BP Ledger (compact: reviewed BPs)

**Reliability**
| BP ID | Status | Risk |
|-------|--------|------|
| REL04-BP01 | Partially Implemented | Medium |
| REL04-BP02 | Not Implemented | High |
| REL04-BP03 | Not Applicable | — |
| REL04-BP04 | Not Implemented | Critical |

**Operational Excellence**
| BP ID | Status | Risk |
|-------|--------|------|
| OPS01-BP01 | Not Implemented | High |
| OPS01-BP02 | Cannot Determine | — |
| OPS01-BP03 | Not Implemented | Medium |
| OPS01-BP04 | Not Implemented | Low |
| OPS06-BP01 | Not Implemented | High |
| OPS06-BP02 | Not Implemented | Low |
| OPS06-BP03 | Cannot Determine | — |

**Security**
| BP ID | Status | Risk |
|-------|--------|------|
| SEC03-BP01 | Partially Implemented | Medium |
| SEC04-BP01 | Partially Implemented | Low |
| SEC04-BP02 | Not Implemented | High |

*All remaining 185 BPs: NOT REVIEWED — resume run 20261123T000000Z-wa01 to complete.*

Evidence ledger: `c:\Users\rahul\OneDrive\Desktop\resilient_serverless_order_processing_system\aws-well-architected-review-ledger\` (S01.md–S04.md, spot-check.md)

---

## Critical and High Risk Findings

### F01 — CRITICAL · Reliability · No idempotency on order creation
**BP:** REL04-BP04 Make mutating operations idempotent
**Quoted BP outcome:** "An idempotent operation produces the same result whether it runs once or many times, so a client can safely retry a request. Retries and duplicate delivery are normal in distributed systems."
**Evidence:** `before/src/services/order_service.py:60-80` — `put_item` with no condition expression; `before/src/handlers/create_order.py` — no `Idempotency-Key` header parsed. Every call generates a new `uuid4()` order_id.
**Impact:** Severe · **Likelihood:** High — a customer double-click or network retry creates two separate order records with no way to detect or prevent it.
**Recommendation:** Accept an `Idempotency-Key` header; check and claim it in DynamoDB with `attribute_not_exists(idempotency_key)` condition; return the existing order on a repeat key.
**Effort:** Medium (1-2 days) · **AWS services:** DynamoDB conditional writes, AWS Lambda Powertools idempotency utility

---

### F02 — HIGH · Reliability · Synchronous tight coupling, no SQS queue
**BP:** REL04-BP02 Implement loosely coupled dependencies
**Quoted BP outcome:** "Components interact through published interfaces or durable intermediaries, not direct point-to-point calls that fail together."
**Evidence:** `before/infrastructure/template.yaml` — no SQS queue; `before/src/handlers/create_order.py` — DynamoDB write in HTTP request path; a DynamoDB failure returns HTTP 500 immediately with no retry.
**Impact:** Severe · **Likelihood:** High — any transient DynamoDB error (throttle, network blip) fails the customer order with no recovery path.
**Recommendation:** Add an SQS main queue; API Lambda enqueues and returns HTTP 202; a worker Lambda processes from the queue; configure SQS visibility timeout and DLQ.
**Effort:** High (3-5 days) · **AWS services:** Amazon SQS, Lambda SQS event source mapping

---

### F03 — HIGH · Operational Excellence · No application telemetry or business KPIs
**BP:** OPS01-BP01 Develop application telemetry
**Quoted BP outcome:** "Your application emits metrics, logs, and traces across every layer, from infrastructure to business logic. You can connect a technical signal to the business outcome it affects."
**Evidence:** `before/infrastructure/template.yaml` — no CloudWatch alarms, no custom metrics; `before/src/handlers/create_order.py` — only Python `logging` calls; no `put_metric_data` or EMF.
**Impact:** Moderate · **Likelihood:** High — no visibility into orders created, failed, or duplicated; operators are blind to production behaviour.
**Recommendation:** Emit `OrdersReceived`, `OrdersProcessed`, `OrdersFailed` as CloudWatch custom metrics using EMF; add Lambda Errors alarm in SAM template.
**Effort:** Low (< 1 day) · **AWS services:** Amazon CloudWatch, AWS Lambda Powertools Metrics (EMF)

---

### F04 — HIGH · Operational Excellence / Security · No CloudWatch alarms or dashboards
**BP:** SEC04-BP02 / OPS06-BP01
**Quoted BP outcome (SEC04-BP02):** "You track security metrics that produce actionable signals rather than vanity counts. Your alarms notify the right responders when a metric crosses a defined threshold."
**Evidence:** `before/infrastructure/template.yaml` — zero `AWS::CloudWatch::Alarm` resources; zero SNS topics; no dashboard.
**Impact:** Moderate · **Likelihood:** High — a Lambda error storm, DynamoDB throttle, or API Gateway 5xx spike would only be discovered via customer complaints.
**Recommendation:** Add alarms in `template.yaml` for Lambda Errors (> 0), Lambda Duration (p99 > 25000ms), API Gateway 5XXError (> 0); create an SNS topic; subscribe an email endpoint.
**Effort:** Low (< 1 day) · **AWS services:** Amazon CloudWatch Alarms, Amazon SNS

---

### F05 — HIGH · Reliability · No Dead Letter Queue
**BP:** REL04-BP02 (DLQ is part of the queue architecture gap)
**Evidence:** `before/infrastructure/template.yaml` — no SQS DLQ; no `RedrivePolicy`; permanently failing work is lost with no recovery mechanism.
**Impact:** Moderate · **Likelihood:** High — without a DLQ, a poison message or permanently failing order is silently dropped; a queue consumer with no DLQ is a known high-likelihood failure mode.
**Recommendation:** Create an `order-processing-dlq` SQS queue; set `maxReceiveCount: 3` on the main queue's `RedrivePolicy`; add a CloudWatch alarm on `ApproximateNumberOfMessagesVisible` > 0 on the DLQ.
**Effort:** Low (< 1 day once SQS is introduced) · **AWS services:** Amazon SQS DLQ

---

## Medium Risk Findings

### F06 — MEDIUM · Security · IAM policy too broad
**BP:** SEC03-BP01 · Impact Moderate, Likelihood Medium
SAM `DynamoDBCrudPolicy` grants `DeleteItem` and `Scan` which `create_order.py` never uses. Replace with a custom policy granting only `dynamodb:PutItem` and `dynamodb:GetItem` on the specific table ARN. Effort: 30 minutes.

### F07 — MEDIUM · Operational Excellence · No DynamoDB dependency telemetry
**BP:** OPS01-BP03 · Impact Moderate, Likelihood Medium
No CloudWatch alarm on DynamoDB `SystemErrors` or `SuccessfulRequestLatency`. Add alarms in `template.yaml`. Effort: 30 minutes.

### F08 — MEDIUM · Security · No log retention or CloudTrail for DynamoDB
**BP:** SEC04-BP01 · Impact Moderate, Likelihood Medium
Lambda logs ship to CloudWatch Logs but no `RetentionInDays` is set (logs may persist indefinitely or be pruned by default). No CloudTrail data events for DynamoDB API auditing. Add a `LogGroup` resource with `RetentionInDays: 90` and enable CloudTrail. Effort: 1 hour.

---

## Low Risk Findings

| ID | Pillar | Title | Recommendation |
|----|--------|-------|----------------|
| F09 | Operational Excellence | No X-Ray tracing | Add `Tracing: Active` to SAM Globals; import `aws_xray_sdk` |
| F10 | Operational Excellence | No automated event responses | Implement SQS retry (covered by F02); add EventBridge rules post-queue |

---

## Cross-Pillar Trade-offs

**Reliability ↔ Operational Excellence (F01 + F03):** The idempotency gap (F01) and the telemetry gap (F03) compound each other. Without custom metrics, duplicate orders are invisible — you cannot measure how often the problem occurs. Fixing F01 and F03 together (idempotency + a `DuplicateOrdersPrevented` metric) gives both the fix and the proof.

**Reliability ↔ Cost Optimization (F02):** Introducing SQS (F02) adds a small queue cost but significantly improves reliability. For a high-criticality e-commerce workload, this trade-off strongly favours reliability. SQS PAY_PER_REQUEST pricing makes the cost increment minimal at hackathon scale.

**Security ↔ Operational Excellence (F04 + F08):** CloudWatch alarms (F04) and log retention (F08) are both low-effort and cross-pillar. A single CloudFormation change addresses both.

---

## Prioritize Improvements — Eisenhower Matrix

```
        HIGH IMPORTANCE
             │
   ┌─────────┼─────────┐
   │  DO     │  PLAN   │
   │  FIRST  │         │
   │ F01,F03 │ F02,F05 │
   │   F04   │         │
───┼─────────┼─────────┼───
   │         │         │
   │DELEGATE │  DEFER  │
   │ F06,F07 │  F09    │
   │   F08   │   F10   │
   └─────────┼─────────┘
             │
        LOW IMPORTANCE
   LOW EFFORT    HIGH EFFORT
```

| Quadrant | Action | Findings |
|----------|--------|----------|
| **Do First** (High Importance, Low Effort) | Implement immediately this week | F01, F03, F04 |
| **Plan** (High Importance, High Effort) | Schedule in next sprint | F02, F05 |
| **Delegate** (Low Importance, Low Effort) | Batch and assign | F06, F07, F08 |
| **Defer** (Low Importance, High Effort) | Revisit next iteration | F09, F10 |

### Solution Characteristics

**F01 — Do First — Idempotency**
- **SMART goal:** Within 3 days, add an idempotency DynamoDB table, accept `Idempotency-Key` header, and implement conditional write so duplicate submissions return the existing order with HTTP 200. Prove with `test_duplicate_request` test producing one record, not two.
- **Owner:** Backend engineer
- **Pattern:** DynamoDB conditional write (`attribute_not_exists`) + TTL cleanup; use AWS Lambda Powertools idempotency utility.

**F03 — Do First — Custom Metrics**
- **SMART goal:** Within 1 day, emit `OrdersReceived`, `OrdersProcessed`, `OrdersFailed` metrics using CloudWatch EMF in `create_order.py`. Add a Lambda Errors > 0 alarm in `template.yaml`.
- **Owner:** Backend engineer
- **Pattern:** AWS Lambda Powertools Metrics (EMF); `AWS::CloudWatch::Alarm` in SAM template.

**F04 — Do First — Alarms**
- **SMART goal:** Within 1 day, add 3 CloudWatch alarms (Lambda Errors, API Gateway 5XXError, DynamoDB SystemErrors) and an SNS email subscription in `template.yaml`. Verify alarms appear in CloudWatch console after `sam deploy`.
- **Owner:** Backend engineer
- **Pattern:** `AWS::CloudWatch::Alarm` + `AWS::SNS::Topic` in SAM template.

---

## Prioritized Remediation Plan

### Quick Wins (< 1 week) — "Do First" quadrant

| Finding | Action | SMART Goal | Owner | Effort |
|---------|--------|------------|-------|--------|
| F01 | Add idempotency: DynamoDB idempotency table + conditional write + Powertools utility | Zero duplicate orders on retry; proven by test | Backend engineer | 2 days |
| F03 | Add CloudWatch EMF custom metrics (OrdersReceived, OrdersProcessed, OrdersFailed) + Lambda Errors alarm | Metrics visible in CloudWatch within 1 day of deploy | Backend engineer | 4 hours |
| F04 | Add CloudWatch alarms (Lambda Errors, API GW 5XX, DynamoDB SystemErrors) + SNS topic | 3 alarms in ALARM state reachable by email | Backend engineer | 2 hours |

### Foundation (1-4 weeks) — "Plan" quadrant

| Finding | Action | Phases | Effort | Dependencies |
|---------|--------|--------|--------|--------------|
| F02 | Add SQS main queue; API Lambda enqueues + returns HTTP 202; Worker Lambda processes | Phase 1: SQS + worker Lambda; Phase 2: integrate with idempotency (F01) | 3-5 days | F01 must land first |
| F05 | Add SQS DLQ with RedrivePolicy maxReceiveCount 3 + DLQ visible-messages alarm | Add alongside F02 | 2 hours | F02 |

### Delegate (batch & assign) — "Delegate" quadrant

| Finding | Action | Owner | Effort |
|---------|--------|-------|--------|
| F06 | Replace DynamoDBCrudPolicy with custom PutItem+GetItem-only policy on table ARN | Backend engineer | 30 min |
| F07 | Add DynamoDB SystemErrors + SuccessfulRequestLatency alarms in template.yaml | Backend engineer | 30 min |
| F08 | Add LogGroup with RetentionInDays: 90; enable CloudTrail data events for DynamoDB | Backend engineer | 1 hour |

### Deferred — Revisit Next Iteration

**F09** (X-Ray tracing) — Low value at current single-service scale; add once SQS multi-service architecture (F02) is live.
**F10** (automated event responses) — Deferred; SQS retry (F02) is the primary automated recovery path.

---

## Next Steps

Top 5 concrete actions to start **this week**:

1. **Fix F01 — Idempotency (highest impact):** Add `IdempotencyTable` to `template.yaml`, update `create_order.py` to accept `Idempotency-Key` header and use a DynamoDB conditional write. Run the existing `test_duplicate_request_creates_two_separate_orders` test and make it produce ONE record instead of two. This is the hackathon's BEFORE→AFTER story.

2. **Fix F03 — Custom metrics:** Add 5 lines of CloudWatch EMF to `create_order.py` using Lambda Powertools Metrics. This gives you `OrdersReceived` and `DuplicateOrdersPrevented` metrics to prove F01 works in production.

3. **Fix F04 — Alarms:** Add 3 `AWS::CloudWatch::Alarm` resources and an `AWS::SNS::Topic` to `template.yaml`. Deploy with `sam deploy`. Done in under 2 hours.

4. **Fix F02 — SQS queue (plan sprint):** Create `order-processing-queue` and `order-processing-dlq` in `template.yaml`; refactor `create_order.py` to enqueue instead of write directly; create `process_order.py` worker Lambda.

5. **Fix F06 — IAM scope (quick win):** Replace `DynamoDBCrudPolicy` with an inline `Statement` granting only `dynamodb:PutItem` and `dynamodb:GetItem` on `!GetAtt OrdersTable.Arn`.

---

> **Hackathon recommendation to implement:** **F01 — REL04-BP04 Make mutating operations idempotent.**
> This is the single most impactful, clearly bounded, and demonstrably testable fix. The BEFORE version creates duplicate orders on retry (proven by `test_duplicate_request_creates_two_separate_orders`). The AFTER version prevents them (proven by the same test returning one record). The Well-Architected skill surfaced this directly from REL04-BP04 and your workload code. It addresses a real e-commerce failure mode with a concrete implementation (DynamoDB conditional write + idempotency key), and the before/after difference is measurable and visually demonstrable.

---

Would you like me to:

- Deep-dive into a specific pillar with expanded analysis?
- Generate IaC templates to remediate a specific finding (e.g. F01 idempotency or F04 alarms)?
- Create a migration plan for the AFTER architecture (SQS + DLQ + idempotency)?
- Compare your workload against a specific WA Lens in detail?
- Generate automated checks (Config rules, custom metrics) for ongoing compliance?
- Produce a WA Tool import for tracking in the AWS console?
