# 0001. Hybrid multi-store architecture and store ownership

- **Status:** Accepted (amended by [ADR-0013](0013-synchronous-ml-inference-and-auth-redis-topology.md) — splits persistent `noeviction` auth-state Redis from `volatile-lru` cache/broker Redis and specifies per-tenant Neo4j vector indexes)
- **Date:** 2026-12-07
- **Deciders:** Platform Engineering, Data
- **Affects:** [Architecture.md](../Architecture.md), [TDD.md](../TDD.md), [Database Design.md](../Database%20Design.md), [SyRS.md](../SyRS.md)

## Context

The v1.0 baseline contained two incompatible answers to "where does the graph live":
[Architecture.md](../Architecture.md) and [SyRS.md](../SyRS.md) assign entity/relationship
storage and vector indexing to **Neo4j 5.20**, while
[Database Design.md](../Database%20Design.md) defines `entities`, `entity_mentions`,
`document_links` and a `search_tsv` lexical column **in PostgreSQL**, with no Neo4j at all.
It also left dense-vector ownership ambiguous ("Neo4j vector index **or** pgvector").

Two graph implementations is not a design tension, it is an unbuildable specification: the
citation FK chain requires relational integrity, while PPR/GDS requires a graph engine.

## Decision

We will run four stores with **non-overlapping ownership**:

| Store | Owns | Never used for |
| :--- | :--- | :--- |
| **PostgreSQL 16** | System of record: registry, versions, sections, chunks, extracted tables, entities and mentions, ACLs, sessions, traces, claims, citations, evals, outbox, audit log | Traversal, PPR, similarity search |
| **Neo4j 5.20** | Traversal, path-wide ACL filtering, PPR, the passage/entity projection built by the outbox relay | The system of record — every node is derivable from Postgres |
| **Redis Stack / Valkey** | `corpus_epoch` counters, Layer-2 tool cache, Layer-4 HNSW semantic cache | Durable state |
| **S3 / MinIO** | Raw objects, cropped assets, exported Parquet | Queryable metadata |

Consequently:

- **Dense passage vectors are indexed in Neo4j** (`:Passage.embedding`) using per-tenant vector indexes (`passage_vec_<tenant_short_id>` provisioned per tenant with bounded `3×` oversampling and PostgreSQL BM25 fallback to prevent multi-tenant recall starvation), addressed from
  Postgres by `document_chunks.vector_store_id`. `pgvector` is **not** used.
- **BM25 lexical search is PostgreSQL full-text search** (`document_chunks.search_tsv`,
  GIN-indexed). Neo4j holds no lexical index.
- **Postgres `entities` / `entity_mentions` / `entity_relations` / `document_links` are canonical** while `claim_citations` FK-locks directly to `document_chunks`, `extracted_tables`, and `document_versions` ([ADR-0009](0009-citation-locking-and-erasure-lifecycle.md)). Neo4j mirrors entities and relations as `:Entity` / `:RELATES_TO` for traversal.
  The reconciler treats Postgres as truth and repairs Neo4j, never the reverse.

## Consequences

- **Easier:** every citation is FK-locked in Postgres; every unanswerable traversal is
  recoverable by replaying the outbox or the reconciler.
- **Harder:** a dual write. Mitigated by the transactional outbox ([ADR-0002](0002-queue-and-cross-store-propagation.md)),
  not by dual-write-in-application-code.
- **Forbidden:** any query that treats Neo4j as authoritative; any vector column in Postgres.
- **Verified by:** the reconciler drift check ([OPERATIONS.md](../OPERATIONS.md)) must report
  zero orphaned nodes; the integration suite asserts a deleted document leaves no reachable
  Neo4j node.

## Alternatives considered

- **pgvector only, no Neo4j.** Simpler operationally, but recursive path-wide ACL filtering
  and PPR over 2-4 hops are painful and slow in SQL; the product's differentiator is multi-hop.
- **Neo4j as system of record.** No native FK-locked citation chain, and versioned immutable
  documents are awkward; would weaken the anti-hallucination guarantee.
- **Postgres as the only graph (adjacency tables).** Rejected: no GDS/PPR, and every hop is a
  multi-way self-join.
