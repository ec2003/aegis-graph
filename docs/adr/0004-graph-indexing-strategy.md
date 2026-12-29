# 0004. Graph indexing: vector + BM25 + PPR, with Leiden summaries opt-in

- **Status:** Accepted (amended by [ADR-0013](0013-synchronous-ml-inference-and-auth-redis-topology.md) — async `queue_fast` `:CommunitySummary` builds + `corpus_epoch` & caller `$denied_doc_ids` filtering)
- **Date:** 2026-12-07
- **Deciders:** ML, Platform Engineering
- **Affects:** [SRS.md](../SRS.md) FR-03/FR-07, [TDD.md](../TDD.md) §4.3, [WBS.md](../WBS.md) 2.3

## Context

[AegisGraph.md](../AegisGraph.md) left the graph indexing strategy open: standardise on
**HippoRAG 2 / LazyGraphRAG** (cheap triple-to-passage indexing + Personalized PageRank) or
retain full **Leiden community summaries** (expensive upfront LLM summarisation of every
cluster). [SRS.md](../SRS.md) FR-03 meanwhile promised "Global/HippoRAG retrieval" _and_
[Database Design.md](../Database%20Design.md) reserved a `CommunitySummary` node type, so both
were half-specified.

These strategies have different cost profiles: community summaries cost LLM tokens _once per
corpus mutation_, which is brutal for a system whose headline feature is frequent document
updates and O(1) cache invalidation.

## Decision

1. **Default path: dense vector + BM25, RRF-fused and cross-encoder reranked**, for
   single-hop retrieval. Unchanged.
2. **Multi-hop and global questions: PPR over the entity/passage graph with triple-to-passage
   expansion (HippoRAG-2 style).** No LLM summarisation is required at index time, so ingest
   cost scales with extraction, not with corpus size × summary depth.
3. **Leiden community summaries are an opt-in per-tenant mode**, enabled only when a tenant's
   query mix is dominated by global/thematic questions. When enabled, summaries are stored as
   `:CommunitySummary` nodes carrying `corpus_epoch` and `source_doc_ids`, invalidated by
   `corpus_epoch` exactly like every other cache tier, and excluded at query time whenever any
   `source_doc_id` is explicitly denied for the caller (`NONE(d IN cs.source_doc_ids WHERE d IN $denied_doc_ids)`).
4. **LazyGraphRAG-style deferred summarisation runs asynchronously on Celery `queue_fast`** —
   on a `global_thematic` cache miss, `rag-api` enqueues a background `queue_fast` summary build
   and falls back to live ACL-filtered PPR/multi-hop for the current turn, preserving
   [ADR-0002](0002-queue-and-cross-store-propagation.md)'s ban on request-handler Neo4j writes.

## Consequences

- **Easier:** ingest cost is predictable and independent of tenant size; `corpus_epoch`
  invalidation keeps working uniformly; no new table is required for the default path.
- **Harder:** global questions on the default path need PPR seed selection to be good, and
  PPR quality is bounded by entity-resolution quality — which is why FR-02's two-stage ER and
  the HITL merge queue are load-bearing, not optional.
- **Forbidden:** eager whole-graph summarisation at ingest time.
- **Verified by:** the golden set contains a `multi_hop` and a `aggregation`/global category
  ([TESTING.md](../TESTING.md)); multi-hop recall is a merge gate (NFR-02).

## Alternatives considered

- **Full Leiden summaries always on.** Best global-question quality, but multiplies ingest
  cost by roughly the LLM summary cost per cluster and re-runs on every version change.
- **Community summaries only, no PPR.** Loses cheap local multi-hop; the dominant query shape.
- **Pure vector RAG.** Fails the product's core differentiator (counting and multi-hop).
