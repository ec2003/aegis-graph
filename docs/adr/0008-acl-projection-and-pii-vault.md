# 0008. Principal-based graph ACL projection and HMAC PII vault

- **Status:** Accepted (amended by [ADR-0012](0012-identity-authentication-and-access-control.md) and [ADR-0013](0013-synchronous-ml-inference-and-auth-redis-topology.md) — adds `tenant:<tenant_id>:all_users`, per-document `:RELATES_TO` edges, and BM25-safe `PII_<TYPE>_<hash8>` tokens)
- **Date:** 2026-12-09
- **Deciders:** Platform Engineering, Security
- **Affects:** [ADR-0003](0003-schema-of-record.md), [Database Design.md](../Database%20Design.md), [TDD.md](../TDD.md), [THREAT-MODEL.md](../THREAT-MODEL.md), [DATA-PRIVACY.md](../DATA-PRIVACY.md), [SECURITY.md](../../SECURITY.md)

## Context

Two security gaps emerged from the v1.0 review:

1. **Role-only graph projection could not express explicit deny or user principals.** [Database Design.md](../Database%20Design.md) §4 defines `resource_acls` over `principals` (`user`, `group`, `role`, `service`) with `allow` and `deny` effects at document and section granularity, whereas [TDD.md](../TDD.md) §4.1B projected only `allowed_roles` onto Neo4j nodes and relationships. A role-only list cannot prevent a specific user with an explicit `deny` from traversing a relationship granted to their role, nor could the relationship between JWT `roles` and PostgreSQL `principal_memberships` drift silently.
2. **Pre-index vs. egress PII masking broke cross-document joins.** Masking PII into per-document sequential tokens (`{PERSON_01}`) before chunking breaks cross-document entity resolution and retrieval, whereas unkeyed `SHA-256` hashes over low-entropy PII (such as SSNs or common names) are vulnerable to offline dictionary reversal by external providers.

## Decision

1. **Materialize `allowed_principals` and `denied_principals` onto Neo4j nodes and relationships**, partially superseding [ADR-0003](0003-schema-of-record.md) §3 (`allowed_roles`). Every traversal enforces `ANY(p IN rel.allowed_principals WHERE p IN $user_principals) AND NONE(p IN rel.denied_principals WHERE p IN $user_principals)` on every hop.
2. **Derive `$user_principals` at runtime from verified JWT `sub` expanded via PostgreSQL `principal_memberships` plus synthetic `tenant:<tenant_id>:all_users` (never from `tenant_role`, per [ADR-0012](0012-identity-authentication-and-access-control.md))**, with PostgreSQL `resource_acls` acting as the authoritative final check before passage hydration (especially for section-level `deny` ACLs). Every `resource_acls` or `principal_memberships` mutation must emit `ACL_CHANGED` in `transactional_outbox`.
3. **Use keyed `HMAC-SHA256` deterministic tokens (`PII_<TYPE>_<hash8>`, amended by [ADR-0013](0013-synchronous-ml-inference-and-auth-redis-topology.md)) backed by `pii_vault_mappings` in PostgreSQL and a KMS-wrapped per-tenant `tenant_settings.pii_hmac_key_ciphertext` key** when `pii_vault_enabled` is active for a tenant. Chunks, graph nodes, and queries are masked before external VLM, embedding, or LLM calls (including coreference rewriting), and KMS-encrypted values in `pii_vault_mappings` are re-identified only at the authenticated API response boundary.

## Consequences

- **Easier:** Explicit-deny holds at graph traversal time; cross-document entity resolution and KV/tool caching work over deterministic `<TYPE-hash8>` tokens without leaking raw PII to external models.
- **Harder:** Any `principal_memberships` or `resource_acls` change requires draining `ACL_CHANGED` to update Neo4j projections and bump `corpus_epoch`.
- **Forbidden:** Unsalted `SHA-256` PII tokens; `allowed_roles`-only Cypher predicates; storing raw unmasked PII in chunks when `pii_vault_enabled` is true.
- **Verified by:** Tier-2 integration tests for user-level explicit-deny graph traversal, `ACL_CHANGED` epoch invalidation, and PII masking/re-identification round-trips.

## Alternatives considered

- **Keep `allowed_roles` in Neo4j and filter user-level denies post-query.** Rejected: violates security invariant I-3 (authorization must occur before retrieval).
- **Unsalted `SHA-256` PII tokens without a vault table.** Rejected: one-way hashing prevents authorized UI re-identification and exposes low-entropy PII to rainbow-table reversal.
