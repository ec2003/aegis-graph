# 0003. `Database Design.md` is the single schema of record

- **Status:** Accepted (partially superseded by [ADR-0008](0008-acl-projection-and-pii-vault.md) §3 — `allowed_roles` replaced by `allowed_principals`/`denied_principals`)
- **Date:** 2026-12-07
- **Deciders:** Platform Engineering, Data
- **Affects:** [TDD.md](../TDD.md) §4.1, [Database Design.md](../Database%20Design.md), [API Documentation.md](../API%20Documentation.md)

## Context

Two documents defined the `documents` table, incompatibly:

| | [TDD.md](../TDD.md) §4.1A | [Database Design.md](../Database%20Design.md) |
| :--- | :--- | :--- |
| Primary key | `doc_id` | `document_id` |
| Content address | `sha256_hash` on the document | `content_sha256` on `document_versions` |
| Versioning | `version INT` column | separate `document_versions` table + `superseded_by_version_id` |
| ACL | `allowed_roles TEXT[]` | `principals` + `resource_acls` (allow/deny, section-level) |
| Status | `QUARANTINED…DELETED` (6 values) | `active / archived / deleted` (3 values) |
| Tabular data | `document_tables.s3_parquet_key` | `extracted_tables.rows_jsonb` |

An implementer could not build either. Every downstream document (API, WBS, tests) inherited
the ambiguity.

## Decision

1. **[Database Design.md](../Database%20Design.md) is the only place table DDL is defined.**
   [TDD.md](../TDD.md) §4.1 is reduced to a pointer plus the invariants that motivate the
   schema; it must not contain `CREATE TABLE`.
2. **`document_id` and `session_id` are the canonical identifier names.** The API wire field is
   `document_id` (not `doc_id`) and `session_id` (not `thread_id`); `thread_id` remains a
   LangGraph checkpoint concept and is a documented 1:1 alias of `session_id`, not a rename.
3. **The ACL model is principals + explicit-deny `resource_acls`.** `allowed_roles` survives
   only as a _denormalised projection_ materialised onto Neo4j nodes at index time (role names
   resolved from `principal_memberships` + `resource_acls`) so the path-wide predicate
   `ALL(rel IN rels WHERE ANY(r IN rel.allowed_roles WHERE r IN $user_roles))` can run in one
   hop. Postgres is authoritative; the projection is rebuilt by the relay.
4. **Status vocabulary is owned by [Database Design.md](../Database%20Design.md)** and mapped
   there to the external lifecycle names used by the API. There is exactly one enum per state
   machine.
5. **Tabular data is stored once**: canonical rows in `extracted_tables` and exported Parquet
   addressed by `extracted_tables.parquet_key`. DuckDB reads Parquet; Postgres is the audit
   copy. `document_tables` from TDD §4.1A does not exist.

## Consequences

- **Easier:** one file to change when the schema changes; the API and tests reference it.
- **Harder:** [TDD.md](../TDD.md) loses its self-contained DDL, which some readers expect. The
  link is added at the top of §4.1 and in the ownership matrix.
- **Forbidden:** a `CREATE TABLE` outside [Database Design.md](../Database%20Design.md);
  introducing a new status enum value without updating the mapping table.
- **Verified by:** `scripts/check-docs.ps1` enforces the invariant by failing CI if `CREATE TABLE` appears in any other doc outside [Database Design.md](../Database%20Design.md). A schema-conformance test compares the SQLAlchemy models against the DDL.

## Alternatives considered

- **Merge both into TDD.** Rejected: DDL inside a design narrative is exactly what caused the
  duplication, and TDD is the longer, more volatile document.
- **Generate DDL from models.** Correct end state, deferred: it requires the models to exist
  first, and the DDL is currently the only precise artifact.
