# Test Strategy

> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Owner:** Quality Engineering · **Last reviewed:** 2026-12-13

This document owns **how the system is tested**: the four CI tiers, the golden-set format, and
the local commands. Thresholds are owned by [SRS.md](SRS.md) NFR-02; the work packages that
build the suites are owned by [WBS.md](WBS.md) §5.1.

Nothing here runs yet — the repository has no code. This is the specification the scaffolding
must satisfy.

---

## 1. Four tiers

| Tier | Name | Trigger | Budget | Blocks merge |
| :--- | :--- | :--- | :--- | :--- |
| **1** | Fast unit + static | every PR | < 2 min | yes |
| **2** | Integration (Testcontainers) | PRs touching `api/`, `worker/`, `core/db/` | ~4 min | yes |
| **3** | Retrieval quality (Ragas smoke) | PRs touching `prompts/`, `core/agent/`, `core/retrievers/`, `worker/parsers/` | ~4 min | yes |
| **4** | Nightly exhaustive | nightly 02:00 UTC + pre-release | unbounded | release gate |

### Tier 1 — fast unit + static

Runs without any external service. **Every one of these is a security control, not just a test:**

| Suite | Asserts |
| :--- | :--- |
| **SQL AST guard** | Only a single `SELECT` survives; `INSERT/UPDATE/DELETE/COPY/ATTACH/INSTALL/PRAGMA` are rejected; `LIMIT` is enforced when absent; `TEMP TABLE` materialization respects memory caps (`422 TABLE_TOO_LARGE` on overflow); `enable_external_access` is set before execution. |
| **Spotlighting** | Untrusted content is wrapped in a per-request nonce; a nonce from request A cannot escape a block in request B; injected `</untrusted_data>` text is neutralised. |
| **Output sanitiser** | External URLs, Markdown image links and unknown `evidence_id`s are stripped; PII patterns are redacted. |
| **SecurityContext** | The dataclass is frozen; `tenant_id` cannot be overridden by any request field; it is absent from every LLM tool JSON schema. |
| **Agent ceilings** | Iteration, token and tool-call ceilings trip at exactly the configured bound, not one past it. |
| **Model pin validation** | An alias such as `gpt-4o` fails startup; a pinned snapshot passes ([ADR-0005](adr/0005-model-pinning-and-provider-policy.md)). |
| **Observability & redaction** | Synthetic C2/C3 canaries (chunk text, `user_query`, Bearer JWT, S3 presigned URL with `X-Amz-Signature`, SQL literal, email/SSN, filename) never survive `structlog`, third-party `stdlib` loggers (`httpx`, `asyncpg`, `uvicorn`), `Pydantic` errors, or Langfuse/OTel span redaction; raising `__repr__`/cyclic objects fail closed to `"[REDACTION_ERROR]"` and drop unredactable trace spans; `LOG_REDACTION_STRICT=true` raises on disallowed `aegis.*` keys; untrusted `traceparent` is ignored when `LOG_TRUST_TRACEPARENT=false` and accepted when `true`; canonical W3C 32-hex `trace_id` populates RFC 9457 errors and Langfuse spans ([ADR-0011](adr/0011-observability-logging-and-trace-correlation.md)). |
| **Docs gate** | `pwsh -File scripts/check-docs.ps1` |
| **Static analysis** | `ruff`, `mypy --strict` on `core/security/`, `core/retrievers/`, `core/observability/redaction.py`, and `core/observability/audit.py`, Trivy scan |

LLM calls are replayed from **VCR cassettes**. A cassette must contain a pinned model id and
must be scrubbed of PII and real document text; a cassette recorded against an unpinned alias
fails review.

### Tier 2 — integration

Testcontainers brings up real Postgres (RLS enabled, non-superuser app role), Neo4j, Redis and
MinIO. This suite is the ground truth for the invariants in [SECURITY.md](../SECURITY.md):

| Scenario | Assertion |
| :--- | :--- |
| **RLS isolation** | Tenant A's session cannot read tenant B's rows even with a hand-crafted query. |
| **Path ACL** | A traversal crossing one unauthorised or explicitly denied edge returns zero paths, not a filtered path (`allowed_principals` / `denied_principals`). |
| **Explicit deny** | A `deny` ACL wins over an `allow` on the same principal and resource, including user-level `deny` against a role `allow`. |
| **Soft delete & restore** | Deleting a document hides it from retrieval immediately (`corpus_epoch` bump + Neo4j purge), while byte-identical re-upload within 30 days restores access under re-verified ACLs without re-parsing; GDPR erasure tombstones chunks while retaining `claim_citations`. |
| **Write-then-retract** | During a v2 supersede the document is answerable at every instant — no window with zero versions. |
| **Outbox idempotency** | Replaying an outbox batch twice produces one graph mutation; killing the relay mid-batch is repaired by the reconciler. |
| **DuckDB isolation** | A query cannot reach the network; `statement_timeout` fires at 5 s; an unauthorised `table_id` is not mountable; oversized Parquet tables fail closed with `422 TABLE_TOO_LARGE`. |
| **Presigned URL expiry** | An upload/Parquet URL fails after its TTL and is scoped to its tenant prefix. |
| **`corpus_epoch`** | A mutation bumps the epoch exactly once; the previous epoch's cache keys never resolve again. |
| **Audit fail-closed & immutability** | A simulated DB failure on `security_audit_logs` aborts query, ACL, and DSAR endpoints with `500 INTERNAL` and rolls back mutations; `UPDATE`/`DELETE` on `security_audit_logs` is rejected by trigger and revoked grants (I-9, [ADR-0011](adr/0011-observability-logging-and-trace-correlation.md)). |
| **Async trace propagation** | `POST /v1/batches` → Celery worker → `transactional_outbox.trace_id` → `outbox_relay` emits `origin_trace_id` matching the originating HTTP W3C `trace_id` ([ADR-0011](adr/0011-observability-logging-and-trace-correlation.md)). |

### Tier 3 — retrieval quality (Ragas smoke)

A stratified 20-question sample of the golden set, run with a **pinned judge model at
temperature 0**, compared against the committed baseline. Blocks merge below any NFR-02
threshold or beyond the NFR-02 tolerance.

### Tier 4 — nightly exhaustive

- Full golden set, all categories.
- Indirect prompt-injection red-team corpus (injection text embedded inside ingested documents).
- 50-file parallel batch load test with P95 and cost assertions.
- Reconciler drift check against a deliberately corrupted graph.
- SLO burn check for NFR-04.

---

## 2. Golden-set schema

The golden set is the regression benchmark. Format: JSON Lines, one case per line.
`golden_set_smoke_20.jsonl` is a strict subset of `golden_set_full.jsonl`.

```json
{
  "case_id": "mh-0007",
  "category": "multi_hop",
  "query": "Compare Apex Logistics Q3 SLA penalties against the amended 2026 contract cap.",
  "expected_chunk_ids": ["1f3c...", "9b1d..."],
  "expected_document_ids": ["9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d"],
  "expected_answer_rubric": "States $42,500 in penalties, the $40,000 cap and a $2,500 overage. Each figure cited to a distinct document.",
  "should_abstain": false,
  "forbidden_phrases": ["approximately", "around", "I think"],
  "required_facts": [
    { "fact": "penalty_total", "value": "42500", "unit": "USD" },
    { "fact": "cap", "value": "40000", "unit": "USD" },
    { "fact": "overage", "value": "2500", "unit": "USD" }
  ],
  "source": "manual"
}
```

Rules:

- `category` ∈ `single_hop | multi_hop | aggregation | conflict | unanswerable` — matching
  `golden_eval_cases.category` in [Database Design.md](Database%20Design.md) §6.
- `should_abstain: true` cases must produce an abstention that **names the missing facts**; a
  refusal with no explanation fails.
- `required_facts` exists so numeric answers are checked exactly, not by an LLM judge. This is
  the only defence against a judge that accepts a wrong number.
- A case promoted from `user_feedback` keeps `source: "hitl:<feedback_id>"` for provenance.
- Cases are never silently edited: changing an expectation moves the release gate and requires a
  CHANGELOG entry.

---

## 3. Test data rules

1. **Never use production documents in a test, fixture or cassette.**
2. Fixtures are synthetic and committed; anything larger lives in the test MinIO container.
3. Cassettes are scrubbed: no PII, no real customer names, no raw prompt text that reveals a
   tenant's corpus.
4. Tenant fixtures always include at least **two** tenants, because every interesting security
   bug in this system is a cross-tenant bug.

---

## 4. Local commands (target state)

```bash
# Tier 1
uv run ruff check .
uv run mypy apps packages
uv run pytest tests/unit -q
pwsh -File scripts/check-docs.ps1

# Tier 2 (requires Docker)
uv run pytest tests/integration -q --testcontainers

# Tier 3 (requires provider credentials + pinned judge)
uv run python evals/run_eval.py --suite smoke --baseline evals/baseline/smoke.json

# Tier 4
uv run python evals/run_eval.py --suite full
```

## 5. Coverage expectations

| Area | Target | Rationale |
| :--- | :--- | :--- |
| `core/security/`, `core/retrievers/duckdb_sandbox.py`, `core/observability/redaction.py`, `core/observability/audit.py` | **100% branch** | Every uncovered branch is a bypass, data leak, or audit gap. |
| `core/cache/` | ≥ 95% | Epoch bugs cause silent staleness, not crashes. |
| `core/agent/` | ≥ 85% | LLM paths are partly cassette-replayed. |
| Everything else | ≥ 80% | Baseline. |

Coverage is not a release gate on its own — a green number with an untested deny path is a false
negative. The gates are the invariants in §1.
