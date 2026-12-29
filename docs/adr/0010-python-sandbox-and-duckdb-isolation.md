# 0010. DuckDB TEMP TABLE materialization and v1 Python sandbox deferral

- **Status:** Accepted
- **Date:** 2026-12-09
- **Deciders:** Platform Engineering, Security
- **Affects:** [SRS.md](../SRS.md), [SyRS.md](../SyRS.md), [TDD.md](../TDD.md), [Source Code Documentation.md](../Source%20Code%20Documentation.md), [THREAT-MODEL.md](../THREAT-MODEL.md), [WBS.md](../WBS.md), [.env.example](../../.env.example)

## Context

The v1.0 specification contained two execution-sandbox contradictions under FR-04 and NFR-03:

1. [TDD.md](../TDD.md) §4.3 mounted presigned S3 Parquet `VIEW`s and then ran `SET enable_external_access = false` before executing the generated `SELECT`. Because DuckDB evaluates `VIEW`s lazily at `SELECT` time, disabling external access blocks the view's own `httpfs` read.
2. [SRS.md](../SRS.md) FR-04 listed optional Python analytics as a `Must` under NFR-03 (`--network=none`, `--cap-drop=ALL`), while [THREAT-MODEL.md](../THREAT-MODEL.md) §5 accepted "in-process at first" and [Source Code Documentation.md](../Source%20Code%20Documentation.md) defined no Python execution module.

## Decision

1. **Materialize authorized Parquet presigned URLs into bounded `TEMP TABLE`s before disabling external access.** `duckdb_sandbox.py` validates every presigned URL's scheme, host, and bucket against the configured S3/MinIO endpoint, disables extension auto-loading (`SET autoinstall_known_extensions = false; SET autoload_known_extensions = false;`), enforces a `128 MB` max per materialized table (`DUCKDB_MAX_TABLE_BYTES`, capping two tables at `<= 256 MB` inside the `DUCKDB_MEMORY_LIMIT_MB = 512 MB` engine budget) with disk spill disabled (`temp_directory=''`), returns `422 TABLE_TOO_LARGE` if exceeded, runs `SET enable_external_access = false`, and executes the `sqlglot`-validated single `SELECT` in an isolated worker thread/subprocess with a watchdog calling `conn.interrupt()` at `DUCKDB_STATEMENT_TIMEOUT_MS = 5000` so FastAPI's event loop is never blocked.
2. **Make DuckDB SQL the sole analytics runtime in v1.** Optional Python code execution is deferred out of v1 by default and, if enabled in a later profile, must run exclusively in an `e2b` or `gvisor` microVM (`--network=none`, `--cap-drop=ALL`). In-process Python execution of LLM-generated code is unconditionally forbidden.

## Consequences

- **Easier:** `enable_external_access = false` holds reliably during untrusted SQL execution with zero network/filesystem egress and bounded RAM; NFR-03 is not weakened by an unisolated Python fallback.
- **Harder:** Queries over Parquet tables larger than `DUCKDB_MAX_TABLE_BYTES` fail with `422 TABLE_TOO_LARGE` and require narrower table selection or pre-aggregation.
- **Forbidden:** Lazy presigned S3 `VIEW`s after `enable_external_access = false`; spilling unencrypted C2 table data to local worker disk; any in-process Python sandbox fallback.
- **Verified by:** Tier-1 unit tests on `sqlglot` AST rejection and memory-cap failure; Tier-2 Testcontainers DuckDB isolation tests verifying `enable_external_access = false` and `5 s` statement timeout.

## Alternatives considered

- **Allow DuckDB `httpfs` to remain enabled for S3 endpoints only.** Rejected: expands SSRF and credential-leak surface compared to locking all external access prior to LLM-generated SQL execution.
- **Ship in-process `RestrictedPython` / `exec()` in v1.** Rejected: cannot guarantee memory/CPU/syscall isolation equivalent to NFR-03.
