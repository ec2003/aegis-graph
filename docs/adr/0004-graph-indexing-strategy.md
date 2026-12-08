# 0004. Graph indexing: vector + BM25 + PPR, with Leiden summaries opt-in

- **Status:** Accepted
- **Date:** 2026-12-07
- **Deciders:** ML, Platform Engineering
- **Affects:** [SRS.md](../SRS.md) FR-03/FR-07, [TDD.md](../TDD.md) §4.3, [WBS.md](../WBS.md) §2.3

## Context

[AegisGraph.md](../AegisGraph.md) left the graph indexing strategy open: standardise on
**HippoRAG 2 / LazyGraphRAG** (cheap triple-to-passage indexing + Personalized PageRank) or
retain full **Leiden community summaries** (expensive upfront LLM summarisation of every
cluster). [SRS.md](../SRS.md) FR-03 meanwhile promised "Global/HippoRAG retrieval" *and*
[Database Design.md](../Database%20Design.md) reserved a `CommunitySummary` node type, so both
were half-specified.

These strategies have different cost profiles: community summaries cost LLM tokens *once per
corpus mutation*, which is brutal for a system whose headline feature is frequent document
updates and O(1) cache invalidation.

## Decision

1. **Default path: dense vector + BM25, RRF-fused and cross-encoder reranked**, for
   single-hop retrieval. Unchanged.
2. **Multi-hop and global questions: PPR over the entity/passage graph with triple-to-passage
   expansion (HippoRAG-2 style).** No LLM summarisation is required at index time, so ingest
   cost scales with extraction, not with corpus size × summary depth.
3. **Leiden community summaries are an opt-in per-tenant mode**, enabled only when a tenant's
   query mix is dominated by global/thematic questions. When enabled, summaries are stored as
   `:CommunitySummary` and invalidated by `corpus_epoch` exactly like every other cache tier.
4. **LazyGraphRAG-style deferred summarisation is the implementation technique for (3)** — a
   summary is computed on first demand and cached, never eagerly for the whole graph.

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
