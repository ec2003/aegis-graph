---
trigger: glob
globs: "packages/core/security/**, packages/core/observability/**, packages/core/retrievers/duckdb_sandbox.py, packages/core/retrievers/neo4j_acl.py, packages/core/agent/nli_auditor.py, apps/api/routers/auth.py, apps/api/middleware.py"
description: "Security-critical module rules: SECURITY.md I-1..I-10, mypy --strict, and 100% branch coverage."
---

# Security-Critical Module Rules

Read [`SECURITY.md`](../../SECURITY.md) (invariants I-1..I-10) and [`docs/auth-and-access-control.md`](../../docs/auth-and-access-control.md) before modifying files matched by this rule.

- **Verification bar:** Maintain `mypy --strict` compliance and **100% branch coverage** on `security/{rls,auth,rbac,spotlighting,output_sanitizer}.py`, `observability/{redaction,audit}.py`, `retrievers/{duckdb_sandbox,neo4j_acl}.py`, and `agent/nli_auditor.py` per [`docs/TESTING.md`](../../docs/TESTING.md).
- **Tenant & identity boundaries (I-1, I-2):** Keep `SecurityContext` frozen and server-injected; keep `tenant_id` and `roles` out of LLM tool JSON schemas. Bind `SET LOCAL app.current_tenant_id` via `tenant_session(ctx)` on every `aegis_app` transaction with zero `BYPASSRLS`.
- **Access control & Neo4j projection (I-3):** Enforce 3-tier document accessibility (`private`/`restricted`/`tenant`), unconditional explicit-deny, `ltree` section-deny propagation, whole-path Neo4j authorization, and zero silent `tenant_admin` read bypass.
- **Prompt, SQL & output safety (I-4, I-5, I-6, I-7):** Wrap untrusted evidence in per-request nonce delimiters; enforce `sqlglot` single-`SELECT` AST allowlisting and `enable_external_access = false` in DuckDB; require fail-closed DeBERTa NLI (`503` on outage) and `claim_citations` FK locking; run `OutputSanitizer` before emitting **both** `event: evidence_trace` and `event: answer`.
- **PII & fail-closed telemetry (I-8, I-9):** Mask query PII via `rag-ml-inference` **before** coreference rewrite; fail closed (`503`) on NER outage for `pii_vault_enabled` tenants; emit C1-only structured logs through `redaction.py`; fail closed on `security_audit_logs` write failure.
- **Auth Redis & sessions:** Check `REDIS_AUTH_URL` (`noeviction`) fail-closed for `jti`/`sid`/`principal`/`tenant`/`global_before` revocations; bind `/v1/auth/refresh` to `auth_sessions.client_mode`; reject break-glass accounts on standard `/v1/auth/login`.
