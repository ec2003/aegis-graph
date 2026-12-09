# Security Policy

## Reporting a vulnerability

**Do not open a public issue, pull request, or discussion for a security defect.**

Report privately through GitHub's
[private vulnerability reporting](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)
on this repository (Security → Report a vulnerability). If that channel is unavailable, email
the maintainers listed in `pyproject.toml` with the subject prefix `[SECURITY]`.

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
| I-1 | **`tenant_id` and `roles` come only from a verified JWT**, never from a request body, header, query parameter, or LLM tool argument. | `SecurityContext` frozen dataclass, server-injected | FR-08 |
| I-2 | **No cross-tenant read is possible in any store**, including through generated SQL. | PostgreSQL RLS policies; per-tenant S3 prefixes; Neo4j tenant-scoped node keys; Redis keys prefixed by `tenant_id` | NFR-03 |
| I-3 | **Authorization is resolved before retrieval, not after.** Unauthorized documents never enter the prompt. | Pre-retrieval ACL filter; path-wide graph `allowed_principals`/`denied_principals` predicate; explicit-deny wins | FR-08 |
| I-4 | **Retrieved content is data, never instructions.** | Per-request nonce spotlighting; output sanitisation | FR-08 |
| I-5 | **Generated SQL is parsed, not trusted.** | `sqlglot` single-SELECT AST allowlist, enforced `LIMIT`, memory-capped `TEMP TABLE` load (`temp_directory=''`), `SET enable_external_access = false`, 5 s statement timeout | FR-04 |
| I-6 | **Every cited claim resolves to a real, authorized artifact**, or it is stripped. | FK-locked `claim_citations`; symbolic guardrail; NLI auditor | FR-05 |
| I-7 | **No external URL or Markdown image link is emitted.** | Output sanitiser | FR-05 |
| I-8 | **PII leaves the trust boundary only masked.** | Presidio `HMAC-SHA256` deterministic tokens backed by per-tenant KMS-encrypted `pii_vault_mappings` | FR-08 |
| I-9 | **The audit log is append-only.** | Revoked `UPDATE`/`DELETE` grants plus an append-only trigger | FR-08 |
| I-10 | **Spend is bounded per request and per tenant.** | `max_iterations=3`, `max_total_tokens=32000`, `max_tool_calls=10`, TPM/RPM quotas | NFR-05 |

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
