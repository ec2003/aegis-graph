# Glossary & Ubiquitous Language

> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Owner:** Platform Engineering · **Last reviewed:** 2026-12-14

Every domain term used normatively by the suite, defined once. If a document needs a term
that is not here, add it here first. See [README.md](README.md) for the index.

Terms marked **(ADR)** have a binding decision recorded in [adr/](adr/README.md).

---

## 1. Product & roles

| Term | Definition |
| :--- | :--- |
| **AegisGraph** | The product: an enterprise hybrid Graph RAG and agentic analytics platform. "Aegis" = shield (provenance, isolation); "graph" = the knowledge-graph retrieval channel. |
| **Business Analyst** | Primary end user. Uploads document batches, asks multi-hop questions, verifies citations. |
| **Tenant Administrator** | Manages RBAC, the entity-resolution HITL queue, glossaries, and deletion/purge requests. |
| **Platform / AI Engineer** | Owns prompt versions, eval telemetry, CI gates, canary rollout. |
| **Tenant** | The isolation boundary. Every table, cache key, S3 prefix, and graph node is keyed by `tenant_id`. |
| **HITL** | Human-in-the-loop. A human adjudicates what automation cannot (borderline entity merges, feedback triage). |

## 2. Requirements vocabulary

| Term | Definition |
| :--- | :--- |
| **FR / NFR** | Functional requirement / non-functional requirement. Numbered `FR-01`, `NFR-01` in [SRS.md](SRS.md). |
| **NR / UI** | Negative requirement (`NR-01`–`NR-05`, explicit prohibited behaviours) / user interface requirement (`UI-01`–`UI-06`, verification UI contracts). Owned by [SRS.md](SRS.md) §3 and §5.1. |
| **Acceptance criterion** | A testable condition that proves a requirement or deliverable is met. System-level `AC-FR-*` criteria are owned by [SRS.md](SRS.md) §7.2; work-package deliverable acceptance is owned by [WBS.md](WBS.md). |
| **Degradation tier** | The quality level a response was produced at after a fallback on the **degradation ladder** fired. Enum owned by [TDD.md](TDD.md) §4.3: `none` → `hybrid` → `vector_bm25` → `bm25`. |
| **Release gate** | A CI threshold that blocks merge. Thresholds owned by [SRS.md](SRS.md) NFR-02. |

## 3. Ingestion & data

| Term | Definition |
| :--- | :--- |
| **Corpus epoch** | A per-tenant monotonic integer in Redis, incremented atomically on every mutation that invalidates cache. Any cache key containing the epoch is implicitly invalidated in O(1) on bump. |
| **Write-then-retract** | The safe update order: fully index the new version, *then* remove the old version's references. Prevents a window where the document is unanswerable. |
| **Reference-counted delete** | A graph node is deleted only when its `source_version_ids` array becomes empty; several documents or versions may share an entity. |
| **Soft-delete grace** | Standard document deletion removes user access, clears Neo4j projections, and bumps `corpus_epoch` immediately while retaining S3 objects and `artifact_cache` for 30 days so byte-identical re-uploads restore without re-parsing (mitigating delete-and-reupload DDoS). **(ADR)** |
| **Tombstone erasure** | Formal single-document GDPR erasure that purges S3, Neo4j, and `pii_vault_mappings` while scrubbing chunk/quote text to `[ERASED]` in place so 7-year citation audit lineage remains intact. **(ADR)** |
| **Quarantine (`quarantined`)** | The pre-parse gate (magic-byte check, ZIP/XML decompression-ratio ceiling, ClamAV scan). `quarantined` denotes a file **rejected** by security checks; `quarantine_passed` denotes clearance for parsing. |
| **Entity relation** | A canonical bi-temporal subject–predicate–object triple stored in PostgreSQL and projected to Neo4j `:RELATES_TO`. |
| **Artifact cache (Layer 1)** | Content-addressed storage of expensive parse artifacts, keyed `sha256(content + model_version)`. Lets a re-ingest skip Docling/VLM work. |
| **Contextual Retrieval** | Prepending a short LLM-written situational prefix to each chunk so it is retrievable without its parent context. |
| **Parent-child chunking** | Retrieve a small child chunk (256 tokens) for precision, expand to its parent passage (1,024 tokens) for context. Sizing owned by [TDD.md](TDD.md) §4.2. |
| **bbox** | Bounding box. `[x0, y0, x1, y1]` page coordinates that let the UI highlight the exact source region of a citation. |
| **anchor_quote** | The verbatim source text a citation points at; the human-readable proof independent of coordinates. |
| **Bi-temporal** | Two time axes stored separately: *valid time* (`valid_from`/`valid_to`, when a fact was true in the world) and *recorded time* (`recorded_at`, when we learned it). Lets the system answer "what did we believe on date X". |
| **Entity resolution (ER)** | Deciding that "Apex Logistics", "Apex Logistics Inc." and "APEX LOGISTICS, LLC" are one entity. Two-stage: blocking, then merge/adjudicate. |
| **Ontology** | The controlled vocabulary of entity types and relationship types. Versioned by `ONTOLOGY_VERSION`; a bump triggers backfill. |
| **Parquet** | Columnar file format. Extracted tables are exported to S3 as Parquet so DuckDB can aggregate them exactly instead of estimating from text. |
| **Outbox (transactional outbox)** | A table written in the *same* ACID transaction as the state change; a relay drains it to Neo4j/Redis. Guarantees the graph never diverges from Postgres. **(ADR)** |
| **Reconciler** | A nightly job that compares Postgres manifests against Neo4j and S3 and repairs orphans left by partial failures. |

## 4. Retrieval & agent

| Term | Definition |
| :--- | :--- |
| **RAG** | Retrieval-augmented generation. |
| **Graph RAG** | RAG where a knowledge graph, not just a flat vector index, supplies the evidence — enabling multi-hop questions ("who supplies the vendor that owns X"). |
| **Hybrid retrieval** | Dense vector search + sparse lexical (BM25) search, fused by Reciprocal Rank Fusion, then cross-encoder reranked. |
| **RRF** | Reciprocal Rank Fusion. `score = Σ 1/(k + rank)` — merges ranked lists without calibrating their score scales. |
| **BM25** | A sparse lexical ranking function. Home: PostgreSQL full-text search (`search_tsv`). |
| **PPR** | Personalized PageRank. Ranks graph nodes by proximity to the seed entities; the mechanism behind graph-global questions. |
| **HippoRAG 2** | A lightweight graph-indexing approach using triple-to-passage indexing plus PPR instead of LLM-generated community summaries. **(ADR)** |
| **LazyGraphRAG** | Deferring graph summarisation until query time to cut upfront indexing token cost. |
| **Leiden community summaries** | Clustering the graph and LLM-summarising each cluster so global questions can be answered from summaries. Opt-in mode. **(ADR)** |
| **Seed entity** | A graph node resolved from the user's question that anchors traversal or PPR. |
| **Adaptive router** | The classifier that sends a query to the fast single-hop path, the multi-hop planner, or the SQL path. |
| **Fast path** | Single-hop vector + BM25 + rerank. Cheapest, fastest, most common. |
| **Planner / Verifier loop** | The multi-hop branch: decompose → retrieve → judge sufficiency → retry, bounded by `max_iterations`. |
| **Evidence sufficiency** | The judgement that the retrieved evidence is complete enough to answer, before synthesis is allowed to run. |
| **Grounding** | Producing an answer that is entailed by retrieved evidence rather than by parametric memory. |
| **Abstention** | A structured refusal that names which required facts were absent. A first-class outcome, not an error. |
| **Conflict surface** | Reporting that two documents disagree (with both dates) instead of silently picking one. |
| **CitedSentence** | The structured output unit: one sentence + its supporting `evidence_ids` + an NLI score. |
| **NLI** | Natural Language Inference. A DeBERTa model scores whether the cited evidence *entails* the sentence; low scores force revision or abstention. |
| **nli_pass_rate** | The fraction of sentences passing the entailment threshold. A canary health metric (NFR-02). |
| **Symbolic guardrail** | Non-LLM validation: cited IDs must exist in the retrieved set, numbers/dates must appear in the source span, no unauthorized document may leak. |
| **Spotlighting** | Wrapping untrusted retrieved content in per-request nonce-delimited tags so the model can distinguish instruction from data. Defeats most indirect prompt injection. |
| **KV prefix caching** | Reusing the model's attention cache for a stable prompt prefix (system rules, tool schemas, ontology) across agent iterations. |
| **Matryoshka embeddings** | Embeddings whose first *n* dimensions are themselves a valid lower-dimensional embedding, enabling cheaper coarse search. |
| **Denial of wallet** | An attack or bug that burns LLM spend. Mitigated by hard `max_iterations` / `max_total_tokens` / `max_tool_calls` ceilings. |
| **LLMGateway** | The sole internal interface for external LLM, VLM, embedding, and reranker calls, enforcing immutable pinned model roles, ZDR headers, PII masking, rate limits, and spend accounting. **(ADR)** |

## 5. Security & compliance

| Term | Definition |
| :--- | :--- |
| **SecurityContext** | A frozen, server-injected `(tenant_id, user_id, roles)` object. Never derived from a request body and never exposed to the LLM's tool schemas. |
| **RLS** | Row-Level Security. PostgreSQL policies scoped to `current_setting('app.current_tenant_id')` so an injection bug in generated SQL still cannot cross tenants. |
| **ACL / RBAC** | Access control list (per-resource allow/deny grants) / role-based access control. This system uses principals (`user`, `group`, `role`, `service`) + explicit-deny ACLs projected to Neo4j as `allowed_principals` / `denied_principals`; see [Database Design.md](Database%20Design.md) §4. |
| **Explicit-deny** | A deny rule always wins over any allow. The resolution order is owned by [Database Design.md](Database%20Design.md). |
| **Path-wide authorization** | A graph traversal is permitted only if *every* relationship on the path is readable by the user's roles. |
| **Presigned URL** | A time-limited, signature-bearing object-store URL. Used for uploads (5 min) and Parquet mounts (60 s). |
| **SSE-KMS** | S3 server-side encryption with a KMS-managed key. Per-tenant keys enable crypto-shredding. |
| **Crypto-shredding** | Destroying the encryption key to render ciphertext unrecoverable — erasure without touching every backup. |
| **ZDR** | Zero Data Retention. A provider setting/header asserting the prompt is not stored or trained on. |
| **SSRF** | Server-Side Request Forgery. Mitigated by egress allowlisting and DuckDB `enable_external_access = false`. |
| **PII vault** | Presidio masks PII locally into deterministic per-tenant `HMAC-SHA256` tokens (`<TYPE-hash8>`) and stores the KMS-encrypted mapping per tenant in PostgreSQL, so raw PII never leaves the trust boundary. **(ADR)** |

## 6. Operations

| Term | Definition |
| :--- | :--- |
| **RPO / RTO** | Recovery Point Objective (max tolerable data loss) / Recovery Time Objective (max tolerable downtime). Values owned by [SyRS.md](SyRS.md) §2.4. |
| **Bulkhead** | Separate worker queues/pools so one tenant's heavy batch cannot starve another's. |
| **Warm shutdown** | On SIGTERM, stop accepting work but finish in-flight tasks before exiting, so no job is half-applied. |
| **Canary** | A small-percentage rollout monitored against live metrics with automatic rollback. |
| **Ragas** | The RAG evaluation framework supplying faithfulness / answer-relevance / context-precision metrics. |
| **Golden set** | A curated, labelled question set with expected evidence, used as the regression benchmark. Schema owned by [TESTING.md](TESTING.md). |
| **Langfuse** | LLMOps platform: prompt registry, redacted traces, cost, eval runs, canary health. |
| **Application Log** | Ephemeral, C1-only operational diagnostics emitted by `rag-api` and `rag-worker` as structured JSON to `stdout`, using static dotted event names, `tenant_id`, and W3C `trace_id` with zero C2/C3 or user-identity fields. **(ADR)** |
| **Security Audit Record** | An append-only, tenant-RLS-enforced compliance row in PostgreSQL `security_audit_logs` (invariant I-9, 7-year retention + WORM export) recording authenticated security and governance actions fail-closed. **(ADR)** |
| **Agent Trajectory** | Domain reasoning records persisted in PostgreSQL `qa_turns` and `agent_trace_steps` (plans, hops, tool calls, verification verdicts), subject to DSAR export and GDPR tombstoning. |
| **Telemetry Trace** | Distributed OpenTelemetry spans and redacted Langfuse LLMOps traces unified under canonical W3C `trace_id`, exported asynchronously fail-open and dropped fail-closed on redactor failure. **(ADR)** |
