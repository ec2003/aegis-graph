# Operations Runbook

> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Owner:** SRE · **Last reviewed:** 2026-12-27

Runbooks for operating AegisGraph in production. Each procedure is written to be executed by an
on-call engineer who did not build the system. If a step cannot be executed exactly as written,
the runbook is wrong and must be fixed.

Deployment topology is fixed by [ADR-0006](adr/0006-deployment-baseline.md),
[ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md), and
[ADR-0014](adr/0014-frontend-spa-architecture.md); recovery targets by [SyRS.md](SyRS.md) §2.4;
thresholds by [SRS.md](SRS.md) §4.

---

## 1. Service inventory & SLOs

| Service | SLO | Alert on | First check |
| :--- | :--- | :--- | :--- |
| `web-spa` (Ingress/CDN) | 99.9% static asset availability | 4xx/5xx asset spike > 1% over 5 min | Ingress/CDN origin health |
| `rag-api` | 99.9% availability; tiered NFR-01 latency (cache < 100 ms, first SSE < 400 ms, fast P95 < 2.0 s, multi-hop P95 < 8.0 s) | Multi-window error-budget burn (14.4× 1 h / 6× 6 h) or 5xx > 1% over 5 min; any tier P95 > 1.5 × target over 10 min | `/v1/healthz`, `/v1/readyz`, gateway 429 rate |
| `rag-ml-inference` | Rerank/NLI/Presidio RPC P95 < 250 ms | 5xx > 0.5% or P95 > 400 ms over 5 min | GPU/CPU saturation, model warmup |
| `rag-worker` (heavy) | Ingest batch P95 < 15 min per 50 files | queue depth > 200 for 10 min | Docling parse failure rate, GPU utilisation |
| `rag-worker` (fast) | Outbox lag < 60 s | `corpus_epoch` lag > 5 min; `outbox_dead_letters > 0` | outbox unprocessed & DLQ count |
| PostgreSQL | RPO < 5 min | replica lag > 60 s; connection saturation > 80%; `security_audit_logs` write error > 0 | `pg_stat_activity`, WAL archive |
| Neo4j | Traversal P95 < 800 ms | page-cache hit ratio < 95%; heap > 85% | slow query log, GDS projection staleness |
| Redis Cache (`REDIS_URL`) | Epoch read P99 < 10 ms | memory > 85%; unexpected connection errors | `used_memory`, hit ratio |
| Redis Auth (`REDIS_AUTH_URL`) | 99.99% availability, `noeviction` | **any** `evicted_keys > 0`; memory > 75%; AOF fsync errors; unreachable | `INFO memory`, AOF status |
| S3 / MinIO | 99.99% durability | 5xx > 0.1%; KMS decrypt error > 0 | Bucket versioning, KMS key policy |
| ClamAV | Signature age < 24 h | `freshclam` stale > 24 h; scan error rate > 1% | `clamd` health, `freshclam` logs |
| LLM Gateway & SMTP Relay | Gateway 99.9%; SMTP delivery < 60 s | 429/5xx > 2%; SMTP permanent failures > 0 | Provider status, ZDR header checks |
| Langfuse / OTLP & Log Shipper | Trace lag < 2 min; 30-day C1 stdout retention | `log_redaction_errors_total > 0` (page); `telemetry_redaction_errors_total > 0` (page); `telemetry_export_drops_total` > 1% | Redactor logs, OTLP/log shipper buffer |
| Security & Auth Alerts | Immediate notification | Any `auth.break_glass.used`, `auth.session.reuse_detected`, `tenant_admin` self-grant/transfer on another user's `private` doc, or `auth_failures_total` spike | `security_audit_logs` + `trace_id` |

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
| PostgreSQL | WAL archiving + daily base backup; PITR (`transactional_outbox` retained 7 days for fast replay) | Monthly, into a scratch namespace |
| S3 / MinIO | Versioning on; lifecycle to cold storage; WORM audit bucket under `AUDIT_KMS_KEY_ID` | Quarterly object-restore sample |
| Neo4j | **Rebuildable** — replay the 7-day outbox (< 30 min RTO) or run a full re-index from Postgres | After every Postgres restore |
| Redis Cache (`REDIS_URL`) | Ephemeral LRU: flush and bump `corpus_epoch` high-water mark | After every Redis Cache loss |
| Redis Auth (`REDIS_AUTH_URL`) | Persistent AOF-fsync `noeviction`: on loss, set global `auth:revoked:global_before = now()` and rotate JWT `kid` so revoked tokens never resurrect | Quarterly failover drill |
| ClamAV / Langfuse / KMS | ClamAV rebuilds signatures via `freshclam`; Langfuse prompts re-sync from Git `prompts/`; KMS keys managed by cloud HSM / Vault backup | Quarterly verification |

> **Neo4j is not backed up as a source of truth.** Every node is derivable from PostgreSQL
> ([ADR-0001](adr/0001-hybrid-multi-store-architecture.md)). Restoring the graph from a graph
> dump instead of rebuilding it is the more dangerous choice: it can restore state that Postgres
> has already deleted.

### Restore procedure

1. Declare the incident; **place `rag-api` in maintenance mode** (stop serving user queries) and
   freeze ingest (`QUEUE_HEAVY_CONCURRENCY=0`).
2. Restore PostgreSQL to the target timestamp (PITR).
3. **Replay the durable GDPR erasure manifest** ([DATA-PRIVACY.md](DATA-PRIVACY.md) §4) against
   restored PostgreSQL so no previously erased document or user is resurrected by PITR.
4. Restore S3 objects (`raw/`, `assets/`, `parquet/`) referenced by the restore point.
5. **Rebuild Neo4j** by replaying `transactional_outbox` from the restore point (within the
   7-day outbox window to meet RTO < 30 min); if the outbox is also lost, run a full re-index
   (hours, not minutes — record this in the incident review).
6. Flush **Redis Cache (`REDIS_URL`)** and re-initialise `corpus_epoch` strictly **above** the
   maximum value previously observed (when in doubt, set higher, never lower).
7. If **Redis Auth (`REDIS_AUTH_URL`)** lost state or rolled back, set
   `auth:revoked:global_before = now()` and perform an emergency local JWT `kid` rotation so no
   previously revoked 15-minute access token can resurrect.
8. Run the reconciler in report-only mode; confirm zero orphans before lifting maintenance mode.
9. Lift maintenance mode, unfreeze ingest, and verify with the **Tier-3 smoke suite**
   ([TESTING.md](TESTING.md) §1).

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
| All authenticated API calls return `503 DEGRADED_SERVICE` | `REDIS_AUTH_URL` unreachable during fail-closed JWT revocation check ([ADR-0012](adr/0012-identity-authentication-and-access-control.md), [ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md)) | Restore `REDIS_AUTH_URL` health first; if state was lost, set `auth:revoked:global_before = now()` and rotate JWT `kid`; **never** bypass or disable the revocation check to restore traffic. |
| Cost per query spikes with flat traffic | An agent loop exhausting `max_iterations` | Check router distribution; verify the sufficiency check terminates the loop. |

## 7. Schema migration procedure

Mandatory expand/contract executed via `scripts/run_migrations.sh` using `DATABASE_MIGRATION_URL`
(`aegis_migrator` role, never `aegis_app`). **A single-step destructive migration is never
acceptable**, because API and worker versions overlap during every rollout.

1. **Expand** — add the new column/table/index; backfill in batches; keep both shapes readable.
2. **Dual-write** — new code writes both shapes.
3. **Migrate reads** — switch reads, deploy, observe for one full cycle.
4. **Contract** — drop the old shape in a later release, after a search confirms no reader remains.

Rules:

- Every migration is idempotent and has a tested reverse path _except_ the contract step, which is
  irreversible by design — which is exactly why it is deferred.
- **Failed migration recovery:** If `scripts/run_migrations.sh` fails mid-expand, halt the
  deployment immediately (do not roll `rag-api`/`rag-worker`), inspect `alembic_version` and
  PostgreSQL locks (`pg_stat_activity`), run the tested expand downgrade only if no partial
  writes occurred, or fix forward in a new idempotent revision.
- Never take an exclusive lock on a hot table in business hours: use
  `CREATE INDEX CONCURRENTLY`, and add columns as `NULL`-able with no default rewrite.
- A change to `document_versions`, `document_chunks` or `claim_citations` requires a re-index plan
  and a note in `eval_runs.pipeline_config_jsonb`, because it invalidates embeddings.
- Cypher migrations are additive: add the constraint or index, never delete a label in place.

## 8. Routine operations

| Cadence | Task | Owner |
| :--- | :--- | :--- |
| Hourly | Scheduled ACL expiry sweeper (`resource_acls.expires_at` → `ACL_CHANGED`) | Automated / SRE |
| Daily | Reconciler report reviewed (orphaned nodes = 0); 30-day soft-delete grace expiry; retention-purge jobs (`auth_sessions`, `user_invitations`, `password_reset_tokens`, 7-day `transactional_outbox`, 90-day `batches`/`ingestion_jobs`/`agent_trace_steps`/`evidence_items` cold archive, 2-year `eval_runs`) | SRE |
| Daily | Queue depth, `outbox_dead_letters`, and outbox lag trend | SRE |
| Weekly | Cost per tenant vs quota; top-10 expensive queries | FinOps |
| Weekly | HITL entity-merge and feedback queues triaged | Tenant admin |
| Monthly | Restore drill (Postgres PITR + erasure-manifest replay into scratch); access review of `principals` and `is_break_glass` admins | SRE / Security |
| Monthly | Full golden set re-run against pinned models, compared to baseline | QA/Eval |
| Quarterly | Embedding/index migration rehearsal; dependency and model-pin upgrade review; routine local JWT `kid` and datastore/gateway credential rotation | ML / Platform |
| Per release | Canary metrics review and sign-off | Release owner |

### Identity, tenant lifecycle & secret-rotation runbooks ([ADR-0012](adr/0012-identity-authentication-and-access-control.md), [ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md))

1. **Tenant creation & initial `tenant_admin` bootstrap:** Run `aegis-admin tenant create --slug <slug> --name "<Name>" --kms-key-id <kms_arn> --admin-email <email>` (via `DATABASE_ADMIN_URL`). The CLI creates `tenants` (`status = 'active'`), `tenant_settings` (`auth_mode = 'local_only'`), and a single-use 24-hour `user_invitations` row (`is_bootstrap = true`), printing the `ag_inv_*` token once for secure out-of-band delivery. Never place plaintext admin passwords in Kubernetes manifests or `.env` files in staging/production (`DEV_SEED_ADMIN_ENABLED` aborts startup outside `ENVIRONMENT=development`).
2. **Tenant suspension & crypto-shredding offboarding:** To suspend a tenant immediately, run `aegis-admin tenant suspend --slug <slug> --ticket <id>` (sets `tenants.status = 'suspended'`, revokes all tenant `auth_sessions`, and bumps `REDIS_AUTH_URL` revocation for every tenant principal). For permanent offboarding, execute the ordered deletion and tenant KMS key destruction procedure in [DATA-PRIVACY.md](DATA-PRIVACY.md) §4 (leaving WORM `security_audit_logs` intact under `AUDIT_KMS_KEY_ID`).
3. **HIPAA / `pii_vault_enabled` upgrade backfill:** Enabling `hipaa_profile = true` / `pii_vault_enabled = true` on an existing tenant requires (a) confirming provider BAA + ZDR, (b) setting `tenant_settings.pii_vault_enabled = TRUE`, and (c) triggering a full tenant re-index backfill so existing unmasked chunks, Parquet tables, and Neo4j nodes are re-masked into `PII_<TYPE>_<hash8>` tokens and `corpus_epoch` increments.
4. **Time-boxed break-glass admin recovery (IdP outage):** After ticket approval, run `aegis-admin tenant enable-break-glass --slug <slug> --email <admin_email> --ttl-hours 4 --ticket <id>`. The CLI sets `is_break_glass = TRUE` and `break_glass_expires_at = now() + ttl` on the named `tenant_admin`, writing an operator audit entry. The admin logs in exclusively at `POST /v1/auth/break-glass/login` (non-renewable 1 h session); access automatically expires at `break_glass_expires_at` (and should be cleared early via `aegis-admin tenant disable-break-glass` once the IdP recovers).
5. **Routine zero-downtime local JWT key rotation:** (a) Generate a new `EdDSA`/`RS256` keypair with a new `kid`; (b) append the new public key to `JWT_LOCAL_PUBLIC_JWKS_JSON` alongside the current key and roll `rag-api`; (c) switch `JWT_LOCAL_PRIVATE_KEY_PEM` and `JWT_LOCAL_KEY_ID` to the new key and roll `rag-api`; (d) wait at least `2 × JWT_ACCESS_TTL_SECONDS` (30 min) before removing the previous public key.
6. **Emergency compromised JWT signing key revocation:** Immediately replace `JWT_LOCAL_PRIVATE_KEY_PEM`, `JWT_LOCAL_KEY_ID`, and `JWT_LOCAL_PUBLIC_JWKS_JSON` (removing the compromised public key outright — no dual-publish overlap), set `auth:revoked:global_before = now()` on `REDIS_AUTH_URL`, roll `rag-api`, and force all users to re-authenticate via refresh or login.
7. **Datastore, OIDC, KMS & PII-vault HMAC credential rotation:**
   - **PostgreSQL / Neo4j / Redis / S3 / LLM Gateway / SMTP / Langfuse credentials:** Rotate via dual-credential or secret-manager sync + rolling pod restart; verify `/v1/readyz` before retiring the old credential.
   - **Per-tenant OIDC `client_secret`:** Tenant admin submits new secret via `PUT /v1/admin/auth-provider` (re-encrypted with tenant KMS key).
   - **Per-tenant KMS envelope keys:** Use KMS automatic key-version rotation (old versions decrypt existing ciphertext; background job re-wraps `pii_vault_mappings` and `tenant_auth_providers` to the new key version).
   - **PII-vault HMAC key:** Changing a tenant's HMAC key changes deterministic `PII_<TYPE>_<hash8>` tokens; treat as a planned re-index migration (re-mask all active versions under the new key before retiring the old key).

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
