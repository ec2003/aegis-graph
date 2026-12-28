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

In scope once implemented: the API service, the ingestion worker, the shared core package, the
sandboxed SQL path, the graph ACL layer, the caching layer, and the infrastructure
configuration in this repository.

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
| I-1 | **`tenant_id`, canonical `role`, and `effective_principal_ids` come only from a verified, unrevoked AegisGraph JWT** (exchange-only `EdDSA`/`RS256` asymmetric keypair, checked fail-closed against persistent `noeviction` `REDIS_AUTH_URL` revocation state), never from a request body, header, query parameter, or LLM tool argument. | `SecurityContext` frozen dataclass, server-injected ([ADR-0012](docs/adr/0012-identity-authentication-and-access-control.md), [ADR-0013](docs/adr/0013-synchronous-ml-inference-and-auth-redis-topology.md)) | FR-08, FR-09 |
| I-2 | **No cross-tenant read or link is possible in any store**, including through generated SQL, FKs, or pre-auth token lookups. | PostgreSQL RLS (`USING` + `WITH CHECK`, composite `(tenant_id, id)` FKs; `aegis_app` has zero `BYPASSRLS`, `aegis_outbox_relay` restricted to outbox tables, `aegis_migrator`/`aegis_admin` out-of-band only); routing-prefixed pre-auth tokens; per-tenant versioned S3 prefixes; Neo4j tenant-scoped keys; Redis keys prefixed by `tenant_id` | NFR-03, FR-09 |
| I-3 | **Authorization is resolved before retrieval and caching, not after.** Unauthorized documents never enter the prompt or shared caches, and `tenant_admin` has no silent read bypass on `private` or `restricted` documents. | Pre-retrieval 3-tier accessibility (`private`/`restricted`/`tenant`) + ACL filter; per-document Neo4j `:RELATES_TO` & `:Passage` explicit-deny predicate; principal-scoped Layer 2/4 caches (`effective_principal_scope_hash`); explicit-deny unconditionally wins | FR-08, FR-09 |
| I-4 | **Retrieved content and document metadata are data, never instructions.** | Per-request nonce spotlighting across passages, SQL rows, graph triples, titles, headings, captions, entity aliases, and compressed turn summaries; output sanitisation | FR-08 |
| I-5 | **Generated SQL is parsed, not trusted.** | `sqlglot` single-SELECT AST allowlist (blocking DDL/DML, `WITH RECURSIVE`, `range()`, `repeat()`, `read_csv`/`glob`), enforced `LIMIT`, memory-capped `TEMP TABLE` load (`temp_directory=''`), `SET enable_external_access = false`, 5 s statement timeout | FR-04 |
| I-6 | **Every cited claim resolves to a real, authorized artifact**, or it is stripped. | Composite FK-locked `claim_citations` (`chunk_id`/`table_id`); symbolic guardrail; DeBERTa NLI auditor (`rag-ml-inference`) | FR-05 |
| I-7 | **No external URL or Markdown image link is emitted.** | Output sanitiser (runs _after_ PII detokenization) | FR-05 |
| I-8 | **PII never leaks into logs, traces, or evals, and leaves the model-provider trust boundary only masked for PII-vault-enabled / HIPAA tenants.** | Shared fail-closed redactor on all logs/traces/evals ([ADR-0011](docs/adr/0011-observability-logging-and-trace-correlation.md)); Presidio BM25-safe `PII_<TYPE>_<hash8>` deterministic `HMAC-SHA256` tokens backed by per-tenant KMS-encrypted `pii_vault_mappings` (mandatory for `hipaa_profile = true`; [ADR-0008](docs/adr/0008-acl-projection-and-pii-vault.md), [ADR-0013](docs/adr/0013-synchronous-ml-inference-and-auth-redis-topology.md)) | FR-08, NFR-06 |
| I-9 | **The audit log is append-only and isolated from tenant key destruction.** | Revoked `UPDATE`/`DELETE` grants plus an append-only trigger; WORM export encrypted under dedicated platform `AUDIT_KMS_KEY_ID` (zero C2/raw PII literals) | FR-08 |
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
3. **Container images** run as non-root with a read-only root filesystem; egress is allowlisted
   to the datastores and the LLM gateway only.
4. **Logs and traces** never contain raw prompts, retrieved document text, or PII. Langfuse
   traces pass through a redactor before export.
5. **Model pins** are immutable ([ADR-0005](docs/adr/0005-model-pinning-and-provider-policy.md));
   an unpinned alias is a supply-chain risk and a startup failure.
