# 0002. Celery + Redis queues with a Postgres transactional outbox

- **Status:** Accepted
- **Date:** 2026-12-07
- **Deciders:** Platform Engineering
- **Affects:** [SyRS.md](../SyRS.md), [Source Code Documentation.md](../Source%20Code%20Documentation.md), [Database Design.md](../Database%20Design.md), [TDD.md](../TDD.md)

## Context

v1.0 stated three different things at once: [SyRS.md](../SyRS.md) listed "Celery /
Procrastinate", [Source Code Documentation.md](../Source%20Code%20Documentation.md) specified
`celery_app.py` with `queue_heavy` / `queue_fast`, and [AegisGraph.md](../AegisGraph.md) listed
queue consolidation as an **open** question. Separately,
[Database Design.md](../Database%20Design.md) had no `transactional_outbox` table even though
[Architecture.md](../Architecture.md) drew an outbox relay.

The queue choice and the cross-store consistency mechanism are different problems and were
being conflated.

## Decision

1. **Long-running asynchronous work runs on Celery with Redis as broker**, split into two
   bulkheads: `queue_heavy` (Docling, VLM captioning, DeBERTa, embeddings) and `queue_fast`
   (quarantine, outbox relay, reconciler, cache warming). Workers use warm shutdown
   (`acks_late=true`, `task_reject_on_worker_lost=true`).
2. **Cross-store consistency is not a queue concern.** Any mutation of the document model
   writes `transactional_outbox` in the *same* ACID transaction as the `documents` /
   `document_versions` row. A relay drains the outbox to Neo4j and Redis and increments
   `corpus_epoch` exactly once per batch.
3. Procrastinate and Hatchet are **rejected for v1**, not deferred with an owner. Revisit only
   if Redis becomes an operational liability.

## Consequences

- **Easier:** at-least-once delivery with a real dead-letter path; the graph can always be
  rebuilt from Postgres; no distributed transaction anywhere.
- **Harder:** two moving parts (broker + relay). The relay must be idempotent — every event
  carries an `event_id` and Neo4j upserts are `MERGE`-based.
- **Forbidden:** writing to Neo4j or Redis from inside a request handler; enqueuing work
  before the transaction commits.
- **Verified by:** Tier-2 integration test that kills the relay mid-batch and asserts the
  reconciler repairs the graph; event-type coverage test for
  `DOC_INDEXED` / `DOC_SUPERSEDED` / `DOC_DELETED`.

## Alternatives considered

- **Procrastinate (Postgres-native).** Attractive: one fewer store, transactional enqueue for
  free. Rejected because the worker tier is already long-running and GPU-affine, and Redis is
  present regardless for `corpus_epoch` and the caches.
- **Hatchet.** Best feature set, but a young operational dependency for a v1 baseline.
- **Kafka.** Massively over-provisioned for a document-ingest workload at this scale.
