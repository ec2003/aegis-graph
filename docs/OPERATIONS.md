# Operations Runbook

> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Owner:** SRE · **Last reviewed:** 2026-12-09

Runbooks for operating AegisGraph in production. Each procedure is written to be executed by an
on-call engineer who did not build the system. If a step cannot be executed exactly as written,
the runbook is wrong and must be fixed.

Deployment topology is fixed by [ADR-0006](adr/0006-deployment-baseline.md); recovery targets by
[SyRS.md](SyRS.md) §2.4; thresholds by [SRS.md](SRS.md) §1.3.

---

## 1. Service inventory & SLOs

| Service | SLO | Alert on | First check |
| :--- | :--- | :--- | :--- |
| `rag-api` | 99.9% availability, P95 latency per NFR-01 | 5xx > 1% over 5 min; P95 > 1.5 × target over 10 min | `/healthz`, gateway 429 rate |
| `rag-worker` (heavy) | Ingest batch P95 < 15 min per 50 files | queue depth > 200 for 10 min | Docling parse failure rate, GPU utilisation |
| `rag-worker` (fast) | Outbox lag < 60 s | `corpus_epoch` lag > 5 min | outbox unprocessed count |
| PostgreSQL | RPO < 5 min | replica lag > 60 s; connection saturation > 80% | `pg_stat_activity`, WAL archive |
| Neo4j | Traversal P95 < 800 ms | page-cache hit ratio < 95%; heap > 85% | slow query log, GDS projection staleness |
| Redis | Epoch read P99 < 10 ms | eviction > 0; memory > 80% | `used_memory`, AOF fsync |
| Langfuse | Trace ingestion lag < 2 min | drop rate > 1% | redactor errors |

**Canary health** is judged on `nli_pass_rate` and P95 latency; a drop of more than 3% in
`nli_pass_rate` triggers automatic rollback (NFR-02).

---

## 2. Deploy

1. Confirm CI is green including Tier 3 ([TESTING.md](TESTING.md) §1).
2. Apply migrations **expand-only** (see §7) and wait for them to complete.
3. Deploy `rag-api` canary at 10% of traffic.
4. Watch for 15–30 minutes: `nli_pass_rate`, P95 latency, 5xx rate, gateway cost per query.
5. Promote to 100% in 25% steps, then deploy `rag-worker`.
6. Apply the contract phase of the migration only after the new code has been at 100% for one
   full deploy cycle.

**Never** deploy API and workers with a schema contract change in the same step: the old
workers would read a shape they do not understand.

## 3. Rollback

| Trigger | Action |
| :--- | :--- |
| `nli_pass_rate` drop > 3% | Automatic canary rollback; do not override without a second engineer |
| 5xx > 1% for 5 min | Roll back the API deployment |
| Latency P95 > 1.5 × target for 10 min | Check degradation tier distribution first — a ladder fallback is working as designed; roll back only if `degradation_tier=none` responses are slow |
| Data corruption | Stop workers first (see §6), then roll back code |

Rollback is code-only. **A migration is not rolled back** — it is left in place and neutralised
by the expand/contract procedure in §7. A destructive `ALTER` in the contract phase is only ever
applied after a release has been stable for one full cycle, which is what makes this safe.

## 4. Backup & restore

Targets: **RPO < 5 min, RTO < 30 min** ([SyRS.md](SyRS.md) §2.4).

| Store | Mechanism | Restore drill |
| :--- | :--- | :--- |
| PostgreSQL | WAL archiving + daily base backup; PITR | Monthly, into a scratch namespace |
| S3 / MinIO | Versioning on; lifecycle to cold storage | Quarterly object-restore sample |
| Neo4j | **Rebuildable** — replay the outbox or run a full re-index from Postgres | After every Postgres restore |
| Redis | AOF, but **treat as ephemeral**: `corpus_epoch` must be re-derivable | After every Redis loss |

> **Neo4j is not backed up as a source of truth.** Every node is derivable from PostgreSQL
> ([ADR-0001](adr/0001-hybrid-multi-store-architecture.md)). Restoring the graph from a graph
> dump instead of rebuilding it is the more dangerous choice: it can restore state that Postgres
> has already deleted.

### Restore procedure

1. Declare the incident; freeze ingest (`QUEUE_HEAVY_CONCURRENCY=0`).
2. Restore PostgreSQL to the target timestamp (PITR).
3. Restore S3 objects that the restore point references.
4. **Rebuild Neo4j** by replaying `transactional_outbox` from the restore point; if the outbox is
   also lost, run a full re-index (hours, not minutes — record this in the incident review).
5. Flush Redis cache layers and re-initialise `corpus_epoch` from the maximum value recorded in
   Postgres. A stale-low epoch would serve pre-restore cached answers, which is a data-leak
   class of bug, not a performance bug: **when in doubt, set the epoch higher, not lower.**
6. Run the reconciler in report-only mode; confirm zero orphans before unfreezing.
7. Unfreeze ingest; verify with the Tier-4 smoke suite.

---

## 5. Incident response

| Severity | Definition | Response |
| :--- | :--- | :--- |
| **SEV-1** | Cross-tenant data exposure, unauthorized access, corrupted provenance, total outage | Page immediately; freeze ingest; [SECURITY.md](../SECURITY.md) disclosure process starts |
| **SEV-2** | Retrieval quality collapse, sustained 5xx, outbox stalled > 30 min | Page; roll back or fail over |
| **SEV-3** | Single-tenant degradation, elevated cost, one queue stalled | Ticket within business hours |

**First five minutes for any SEV-1:**

1. Freeze ingest (`QUEUE_HEAVY_CONCURRENCY=0`) and disable the semantic cache
   (`CACHE_SEMANTIC_TTL_SECONDS=0`) so no further cached answer is served.
2. Capture `trace_id`s and the audit window from `security_audit_logs`.
3. Do **not** delete evidence: snapshot the affected tables and the Langfuse trace range.
4. Notify the security contact before the customer, unless a contractual notification clock
   requires otherwise.
5. Record the timeline in the incident document as you go, not after.

**A cross-tenant read is always SEV-1**, even if the data returned was trivial, because it proves
invariant I-2 in [SECURITY.md](../SECURITY.md) is broken.

## 6. Known failure modes

| Symptom | Likely cause | Action |
| :--- | :--- | :--- |
| Answers cite documents a user should not see | ACL projection in Neo4j is stale (`allowed_principals` / `denied_principals`) | Take the API out of service (there is no safe "insecure mode"), rebuild the principal projection from `resource_acls` + `principal_memberships`, then investigate the relay. Consult the audit log: who saw what, and when? |
| `degradation_tier` stuck at `bm25` | Neo4j circuit breaker open | Check Neo4j health and heap/pagecache. The ladder is working as intended, so fix the graph — do not disable the ladder. |
| Outbox lag grows monotonically | Relay crashing on one poison event | Inspect the oldest unprocessed row; move it to the dead-letter table with a reason; never skip silently. |
| Ingest batch stuck in `parsing` | Docling OOM on one large file | Reproduce inside the quarantine boundary first — a parser OOM is one bad file, not a memory leak; bounded by `QUARANTINE_MAX_UPLOAD_BYTES`. |
| Duplicate entities after a re-ingest | Entity resolution ran before the new version was fully indexed, breaking write-then-retract | Requeue the ER stage; the HITL merge queue is the safety net. |
| Cache hit rate collapses | `corpus_epoch` bumped repeatedly (e.g. a reconciler bumping on a no-op) | Check what writes the outbox; a no-op mutation must not emit an event. |
| Cost per query spikes with flat traffic | An agent loop exhausting `max_iterations` | Check router distribution; verify the sufficiency check terminates the loop. |

## 7. Schema migration procedure

Mandatory expand/contract. **A single-step destructive migration is never acceptable**, because
API and worker versions overlap during every rollout.

1. **Expand** — add the new column/table/index; backfill in batches; keep both shapes readable.
2. **Dual-write** — new code writes both shapes.
3. **Migrate reads** — switch reads, deploy, observe for one full cycle.
4. **Contract** — drop the old shape in a later release, after a search confirms no reader remains.

Rules:

- Every migration is idempotent and has a tested reverse path *except* the contract step, which is
  irreversible by design — which is exactly why it is deferred.
- Never take an exclusive lock on a hot table in business hours: use
  `CREATE INDEX CONCURRENTLY`, and add columns as `NULL`-able with no default rewrite.
- A change to `document_versions`, `document_chunks` or `claim_citations` requires a re-index plan
  and a note in `eval_runs.pipeline_config_jsonb`, because it invalidates embeddings.
- Cypher migrations are additive: add the constraint or index, never delete a label in place.

## 8. Routine operations

| Cadence | Task | Owner |
| :--- | :--- | :--- |
| Daily | Reconciler report reviewed (orphaned nodes must be 0) & 30-day soft-delete grace expiry job verified | SRE |
| Daily | Queue depth and outbox lag trend | SRE |
| Weekly | Cost per tenant vs quota; top-10 expensive queries | FinOps |
| Weekly | HITL entity-merge and feedback queues triaged | Tenant admin |
| Monthly | Restore drill (Postgres PITR into scratch); access review of `principals` | SRE / Security |
| Monthly | Full golden set re-run against pinned models, compared to baseline | QA/Eval |
| Quarterly | Embedding/index migration rehearsal; dependency and model-pin upgrade review | ML / Platform |
| Per release | Canary metrics review and sign-off | Release owner |

## 9. Capacity review triggers

The v1 sizing in [SyRS.md](SyRS.md) §2.1 and the scale envelope in
[ADR-0006](adr/0006-deployment-baseline.md) (50 tenants, 50 concurrent sessions,
10,000 documents/tenant) are what the cluster was sized against. Re-run the capacity exercise when
**any** of these is crossed:

- More than 50 concurrent interactive sessions at P95 peak.
- More than 10,000 documents in any single tenant.
- API P95 sustained above target for a week despite a healthy cache hit rate.
- Neo4j page-cache hit ratio below 95% at steady state — the graph outgrew RAM.
- PostgreSQL `document_chunks` above 100 M rows (revisit partitioning; the schema currently
  hardens `qa_turns` and `agent_trace_steps` first).
