# Architecture Decision Records

> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Owner:** Platform Engineering · **Last reviewed:** 2026-12-28

An ADR records **one binding decision, its context, and its consequences**. Decisions are never
rewritten: to change one, add a new ADR that supersedes it and update the `Status` line here.

The v1.0 baseline left four architectural questions open inside the cover page
([AegisGraph.md](../AegisGraph.md)). Those questions are now closed by ADR-0004 through
ADR-0007, which is what allows the rest of the suite to be internally consistent.

| ADR | Title | Status | Supersedes | Closes |
| :--- | :--- | :--- | :--- | :--- |
| [0001](0001-hybrid-multi-store-architecture.md) | Hybrid multi-store architecture and store ownership | Accepted (amended by [0013](0013-synchronous-ml-inference-and-auth-redis-topology.md)) | — | v1.0 contradiction: Neo4j vs Postgres graph |
| [0002](0002-queue-and-cross-store-propagation.md) | Celery + Redis queues with a Postgres transactional outbox | Accepted (amended by [0013](0013-synchronous-ml-inference-and-auth-redis-topology.md)) | — | AegisGraph.md open question 2 |
| [0003](0003-schema-of-record.md) | `Database Design.md` is the single schema of record | Accepted (partially superseded by [0008](0008-acl-projection-and-pii-vault.md) §3) | TDD.md §4.1A | v1.0 contradiction: two `documents` tables |
| [0004](0004-graph-indexing-strategy.md) | Graph indexing: vector + BM25 + PPR; Leiden summaries opt-in | Accepted (amended by [0013](0013-synchronous-ml-inference-and-auth-redis-topology.md)) | — | AegisGraph.md open question 3 |
| [0005](0005-model-pinning-and-provider-policy.md) | Model pinning policy and provider abstraction | Accepted | — | AegisGraph.md open question 4 (partly) |
| [0006](0006-deployment-baseline.md) | Deployment baseline: Compose (dev) + single-cluster Kubernetes (prod v1) | Accepted (amended by [0013](0013-synchronous-ml-inference-and-auth-redis-topology.md), [0014](0014-frontend-spa-architecture.md)) | — | AegisGraph.md open question 1 |
| [0007](0007-compliance-baseline.md) | Compliance baseline: GDPR + SOC 2 at v1; HIPAA and air-gap as tenant profiles | Accepted (amended by [0009](0009-citation-locking-and-erasure-lifecycle.md), [0013](0013-synchronous-ml-inference-and-auth-redis-topology.md)) | — | AegisGraph.md open question 4 (partly) |
| [0008](0008-acl-projection-and-pii-vault.md) | Principal-based graph ACL projection and HMAC PII vault | Accepted (amended by [0012](0012-identity-authentication-and-access-control.md), [0013](0013-synchronous-ml-inference-and-auth-redis-topology.md)) | [0003](0003-schema-of-record.md) §3 (partial) | v1.0 review: explicit-deny graph projection + deterministic PII vault |
| [0009](0009-citation-locking-and-erasure-lifecycle.md) | Citation locking and two-tier document deletion lifecycle | Accepted (amended by [0013](0013-synchronous-ml-inference-and-auth-redis-topology.md)) | — | v1.0 review: SQL/graph provenance + 30-day soft-delete grace vs GDPR erasure |
| [0010](0010-python-sandbox-and-duckdb-isolation.md) | DuckDB TEMP TABLE materialization and v1 Python sandbox deferral | Accepted | — | v1.0 review: DuckDB memory-capped isolation + no in-process Python fallback |
| [0011](0011-observability-logging-and-trace-correlation.md) | Structured application logging, W3C trace correlation, and fail-closed audit/redaction | Accepted | — | v1.0 review: 4 observability planes, W3C `trace_id`, `structlog` + fail-closed redaction/audit |
| [0012](0012-identity-authentication-and-access-control.md) | Hybrid identity authentication, canonical tenant roles, and document ownership/accessibility governance | Accepted (amended by [0013](0013-synchronous-ml-inference-and-auth-redis-topology.md)) | [0008](0008-acl-projection-and-pii-vault.md) (partial) | First-party auth, invite-only registration, canonical Tenant Roles, Document Owner & 3-tier Accessibility |
| [0013](0013-synchronous-ml-inference-and-auth-redis-topology.md) | Synchronous ML inference tier, split auth-state Redis, per-document graph ACLs, and BM25-safe PII vaulting | Accepted | [0001](0001-hybrid-multi-store-architecture.md), [0002](0002-queue-and-cross-store-propagation.md), [0004](0004-graph-indexing-strategy.md), [0006](0006-deployment-baseline.md), [0007](0007-compliance-baseline.md), [0008](0008-acl-projection-and-pii-vault.md), [0009](0009-citation-locking-and-erasure-lifecycle.md), [0012](0012-identity-authentication-and-access-control.md) (partial) | Audit remediation: `rag-ml-inference`, `REDIS_AUTH_URL`, per-doc `:RELATES_TO`, `PII_<TYPE>_<hash8>`, exchange-only JWTs, email adapter |
| [0014](0014-frontend-spa-architecture.md) | Frontend SPA architecture (React 19 + TypeScript + Vite) and UI verification tier | Accepted | [0006](0006-deployment-baseline.md) (partial) | Audit remediation: `apps/web/` SPA stack, static hosting, WBS UI ownership, Playwright + axe WCAG 2.1 AA tests |

## Template

```markdown
# NNNN. <Short imperative title>

- **Status:** Proposed | Accepted | Superseded by [NNNN](...)
- **Date:** YYYY-MM-DD
- **Deciders:** <roles>
- **Affects:** <documents / modules>

## Context
The forces at play. What is ambiguous or contested, and why a decision is needed now.

## Decision
One sentence, in the imperative: "We will ...".

## Consequences
What becomes easier, what becomes harder, what is now forbidden, and how it is verified.

## Alternatives considered
Each with the reason it was rejected.
```
