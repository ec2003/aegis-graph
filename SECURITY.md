# Security Policy

## Reporting a vulnerability

**Do not open a public issue, pull request, or discussion for a security defect.**

Report privately through GitHub's
[private vulnerability reporting](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)
on this repository (Security → Report a vulnerability). If that channel is unavailable, contact
the security maintainers listed in `pyproject.toml` with the subject prefix `[SECURITY]` (a
dedicated security alias and PGP key must be provisioned prior to public release).

Please include:

- Affected component and version or commit SHA.
- A minimal reproduction or a precise description of the precondition.
- The impact you believe it has (data exposure, cross-tenant read, RCE, prompt injection, spend).
- Whether you intend to publish, and on what timeline.

### What to expect

| Stage | Target |
| :--- | :--- |
| Acknowledgement of receipt | 2 business days |
| Triage decision and severity (CVSS v4) | 5 business days |
| Fix for Critical / High | 30 days from triage |
| Fix for Medium / Low | next scheduled release |
| Public disclosure | coordinated with you, after a fix ships |

We do not operate a paid bounty programme. We will credit reporters in the advisory unless you
ask us not to.

## Scope

In scope once implemented: the API service (`rag-api`), the synchronous ML inference service
(`rag-ml-inference`), the split background workers (`rag-worker-ingest` and `rag-worker-outbox`),
the isolated malware quarantine scanner (`quarantine-clamav`), the frontend SPA (`apps/web`),
the operator CLI (`aegis-admin`), the authentication, OIDC, and `REDIS_AUTH_URL` revocation
layer, the shared core package (`packages/core`), the sandboxed DuckDB SQL path, the graph ACL
layer, the caching layer, and the infrastructure configuration in this repository.

Out of scope: findings in third-party dependencies with no exploitable path through this
codebase (report those upstream), and findings requiring a compromised host, cluster admin, or
physical access.

---

## Security invariants

These are architectural guarantees. A change that weakens one is a security defect even if
every test passes. Each maps to a requirement in [`docs/SRS.md`](docs/SRS.md) and a threat in
[`docs/THREAT-MODEL.md`](docs/THREAT-MODEL.md).

| # | Invariant | Enforced by | Requirement |
| :--- | :--- | :--- | :--- |
| I-1 | **`tenant_id`, canonical `role`, and `effective_principal_ids` come only from a verified, unrevoked AegisGraph JWT** (exchange-only `EdDSA`/`RS256` asymmetric keypair, checked fail-closed against persistent `noeviction` `REDIS_AUTH_URL` revocation state including `jti`, `sid`, `principal`, `tenant`, and `global_before`), never from a request body, header, query parameter, or LLM tool argument. | `SecurityContext` frozen dataclass, server-injected ([ADR-0012](docs/adr/0012-identity-authentication-and-access-control.md), [ADR-0013](docs/adr/0013-synchronous-ml-inference-and-auth-redis-topology.md)) | FR-08, FR-09 |
| I-2 | **No cross-tenant read or link is possible in any store**, including through generated SQL, FKs, or pre-auth token lookups. | PostgreSQL RLS (`USING` + `WITH CHECK`, composite `(tenant_id, id)` FKs; `aegis_app` and `aegis_outbox_relay` have zero `BYPASSRLS`, with `aegis_outbox_relay` cross-tenant access restricted to outbox tables and payload reads strictly inside `SET LOCAL app.current_tenant_id`; `aegis_migrator`/`aegis_admin` out-of-band only); routing-prefixed pre-auth tokens; per-tenant versioned S3 prefixes; Neo4j tenant-scoped keys & per-tenant vector indexes; Redis keys prefixed by `tenant_id` | NFR-03, FR-09 |
| I-3 | **Authorization is resolved before retrieval and caching, not after.** Unauthorized documents never enter the prompt or shared caches, and `tenant_admin` has no silent read bypass on `private` or `restricted` documents. | Pre-retrieval 3-tier accessibility (`private`/`restricted`/`tenant`) + ACL filter; per-document Neo4j `:RELATES_TO` & `:Passage` explicit-deny predicate; principal-scoped Layer 2/4 caches (`effective_principal_scope_hash`); explicit-deny unconditionally wins | FR-08, FR-09 |
| I-4 | **Retrieved content and document metadata are data, never instructions.** | Per-request nonce spotlighting across passages, SQL rows, graph triples, titles, headings, captions, entity aliases, and compressed turn summaries; output sanitisation | FR-08 |
| I-5 | **Generated SQL is parsed, not trusted.** | `sqlglot` single-SELECT AST allowlist (blocking DDL/DML, `WITH RECURSIVE`, `range()`, `repeat()`, `read_csv`/`glob`), enforced `LIMIT`, memory-capped `TEMP TABLE` load (`temp_directory=''`), `SET enable_external_access = false`, 5 s statement timeout | FR-04 |
| I-6 | **Every cited claim resolves to a real, authorized artifact**, or it is stripped. | Composite FK-locked `claim_citations` (`chunk_id`/`table_id`); symbolic guardrail; DeBERTa NLI auditor (`rag-ml-inference`) | FR-05 |
| I-7 | **No external URL or Markdown image link is emitted.** | Output sanitiser (runs _after_ PII detokenization) | FR-05 |
| I-8 | **PII never leaks into logs, traces, or evals, and leaves the model-provider trust boundary only masked for PII-vault-enabled / HIPAA tenants.** | Shared fail-closed redactor on all logs/traces/evals ([ADR-0011](docs/adr/0011-observability-logging-and-trace-correlation.md)); Presidio BM25-safe `PII_<TYPE>_<hash8>` deterministic `HMAC-SHA256` tokens backed by per-tenant KMS-encrypted `pii_vault_mappings` (mandatory for `hipaa_profile = true`; [ADR-0008](docs/adr/0008-acl-projection-and-pii-vault.md), [ADR-0013](docs/adr/0013-synchronous-ml-inference-and-auth-redis-topology.md)) | FR-08, NFR-06 |
| I-9 | **The audit log is append-only and isolated from tenant key destruction.** | Revoked `UPDATE`/`DELETE`/`TRUNCATE` grants plus append-only triggers (`BEFORE UPDATE OR DELETE`, `BEFORE TRUNCATE`); WORM export encrypted under dedicated platform `AUDIT_KMS_KEY_ID` (zero C2/raw PII literals) | FR-08 |
| I-10 | **Spend and pre-auth compute are bounded per request, per IP, and per tenant.** | `max_iterations=3`, `max_total_tokens=32000`, `max_tool_calls=10`, TPM/RPM quotas, `PREAUTH_IP_RPM_LIMIT`, `ARGON2_MAX_CONCURRENCY` | NFR-05 |

### Reporting an invariant violation

If you find a path that breaks I-1 … I-10, treat it as **Critical** regardless of exploitability
preconditions, and say which invariant number in your report.

---

## Secure development requirements

1. **Secrets** never enter the repository. `.env` is gitignored; `.env.example` carries
   placeholder names only. A committed secret is rotated immediately, not merely removed.
2. **Dependencies** are scanned (Trivy) in CI; a Critical or High advisory in a reachable path
   blocks merge.
3. **Container images** run as non-root with a read-only root filesystem and per-service egress
   allowlists matching [docs/SyRS.md](docs/SyRS.md) §2.2:
   - `rag-ml-inference` has **zero external internet egress** (internal cluster traffic only).
   - `quarantine-clamav` is isolated to ingress from `rag-worker-ingest` plus the `freshclam`
     signature mirror only (zero DB, Neo4j, Redis, S3, or LLM gateway access).
   - `rag-worker-ingest` reaches PostgreSQL (`aegis_app`), Neo4j, `REDIS_URL`, S3/MinIO,
     `KMS_ENDPOINT`, `rag-ml-inference`, `quarantine-clamav`, Langfuse/OTLP, and the LLM gateway
     only (blocked from `REDIS_AUTH_URL` and `DATABASE_OUTBOX_URL`).
   - `rag-worker-outbox` reaches PostgreSQL (`DATABASE_OUTBOX_URL`), Neo4j, `REDIS_URL`,
     `REDIS_AUTH_URL`, S3/MinIO, `KMS_ENDPOINT`, and Langfuse/OTLP only (zero untrusted file
     parsing or LLM gateway egress).
   - `rag-api` reaches internal PostgreSQL, Neo4j, `REDIS_URL`, `REDIS_AUTH_URL`, S3/MinIO,
     `KMS_ENDPOINT`, `rag-ml-inference`, Langfuse/OTLP, the LLM gateway, the SMTP/email relay,
     and SSRF-validated HTTPS external OIDC IdP endpoints (blocking RFC 1918, loopback,
     link-local, and cloud IMDS `169.254.169.254`).
   - `aegis-admin` runs out-of-band with `DATABASE_ADMIN_URL`, `REDIS_AUTH_URL`, S3/MinIO,
     Neo4j, and `KMS_ENDPOINT` access only.
4. **Logs and traces** never contain raw prompts, retrieved document text, or PII. Langfuse
   traces pass through a redactor before export.
5. **Model pins** are immutable ([ADR-0005](docs/adr/0005-model-pinning-and-provider-policy.md));
   an unpinned alias is a supply-chain risk and a startup failure.
