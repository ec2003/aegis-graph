# Glossary & Ubiquitous Language

> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Owner:** Platform Engineering · **Last reviewed:** 2026-12-27

Every domain term used normatively by the suite, defined once. If a document needs a term
that is not here, add it here first. See [README.md](README.md) for the index.

Terms marked **(ADR)** have a binding decision recorded in [adr/](adr/README.md).

---

## 1. Product & roles

| Term | Definition |
| :--- | :--- |
| **AegisGraph** | The product: an enterprise hybrid Graph RAG and agentic analytics platform. "Aegis" = shield (provenance, isolation); "graph" = the knowledge-graph retrieval channel. |
| **Viewer** | Read-only end user (maps to the `viewer` **Tenant Role**). Queries permitted documents, inspects citations, and submits feedback without uploading or mutating documents. |
| **Business Analyst** | Primary end user (maps to the `analyst` **Tenant Role**). Uploads document batches, manages sharing on owned documents, asks multi-hop questions, and verifies citations. |
| **Tenant Administrator** | Strictly tenant-scoped administrative role (`tenant_admin`). Manages invitations, users, roles, groups, ACLs, ownership transfers, HITL entity merges, OIDC settings, and DSAR inside one **Tenant**, without silent read access to `private` or `restricted` documents. **(ADR)** |
| **Platform / AI Engineer** | Operates cluster infrastructure, operator CLI tenant provisioning (`aegis-admin`), prompt versions, eval telemetry, CI gates, and canary rollouts. |
| **Tenant Role** | One of three fixed canonical system roles (`tenant_admin`, `analyst`, `viewer`) assigned to every active user principal to govern API capabilities within a **Tenant**. **(ADR)** |
| **Group** | A tenant-managed principal (`principal_type = 'group'`) aggregating users via `principal_memberships` for document- and section-level ACL grants. **(ADR)** |
| **Document Owner** | A transferable user principal (`owner_principal_id`) accountable for a document's lifecycle, accessibility, and sharing, distinct from its immutable uploader (`created_by_principal_id`). **(ADR)** |
| **Document Accessibility** | A 3-tier document visibility setting (`private`, `restricted`, `tenant`) governing baseline access before **Explicit-deny** ACL evaluation. **(ADR)** |
| **Tenant** | The isolation boundary. Every table, cache key, S3 prefix, and graph node is keyed by `tenant_id`. |
| **HITL** | Human-in-the-loop. A human adjudicates what automation cannot (borderline entity merges, feedback triage). |

## 2. Requirements vocabulary

| Term | Definition |
| :--- | :--- |
| **FR / NFR** | Functional requirement / non-functional requirement. Numbered `FR-01`, `NFR-01` in [SRS.md](SRS.md). |
| **NR / UI** | Negative requirement (`NR-01`–`NR-06`, explicit prohibited behaviours) / user interface requirement (`UI-01`–`UI-06`, verification UI contracts). Owned by [SRS.md](SRS.md) §3 and §5.1. |
| **Acceptance criterion** | A testable condition that proves a requirement or deliverable is met. System-level `AC-FR-*` / `AC-NFR-*` criteria are owned by [SRS.md](SRS.md) §7.2; work-package deliverable acceptance is owned by [WBS.md](WBS.md). |
| **Degradation tier** | The quality level a response was produced at after a fallback on the **degradation ladder** fired. Enum owned by [TDD.md](TDD.md) §4.3: `none` → `vector_bm25` → `bm25`. |
| **Release gate** | A CI threshold that blocks merge. Thresholds owned by [SRS.md](SRS.md) NFR-02. |

## 3. Ingestion & data

| Term | Definition |
| :--- | :--- |
| **Corpus epoch** | A per-tenant monotonic integer in Redis, incremented atomically on every mutation that invalidates cache. Any cache key containing the epoch is implicitly invalidated in O(1) on bump. |
| **Write-then-retract** | The safe update order: fully index the new version, _then_ remove the old version's references. Prevents a window where the document is unanswerable. |
| **Reference-counted delete** | A graph node or shared vault/cache entry is deleted only when its referencing version set becomes empty; several documents or versions may share an entity or token. |
| **Soft-delete grace** | Standard document deletion removes user access, clears Neo4j projections, and bumps `corpus_epoch` immediately while retaining S3 objects and `artifact_cache` for 30 days so authorized byte-identical re-uploads restore without re-parsing (mitigating delete-and-reupload DDoS). **(ADR)** |
| **Tombstone erasure** | Formal single-document GDPR erasure that purges S3 `VersionId`s, Neo4j, and unreferenced `pii_vault_mappings`/`artifact_cache` while scrubbing chunk/table/quote text to `[ERASED]` in place so 7-year citation audit lineage remains intact. **(ADR)** |
| **Quarantine (`quarantined`)** | The pre-parse gate (magic-byte check, ZIP/XML decompression-ratio ceiling, ClamAV scan). `quarantined` denotes a file **rejected** by security checks; `quarantine_passed` denotes clearance for parsing. |
| **Entity relation** | A canonical bi-temporal subject–predicate–object triple stored in PostgreSQL and projected per-document to Neo4j `:RELATES_TO`. |
| **Artifact cache (Layer 1)** | Content-addressed storage of expensive parse artifacts, keyed `sha256(content + model_version)` within `tenant_id`. Lets a re-ingest skip Docling/VLM work. |
| **Contextual Retrieval** | Prepending a short LLM-written situational prefix to each chunk so it is retrievable without its parent context. |
| **Parent-child chunking** | Retrieve a small child chunk for precision, expand to its section-bounded parent passage for context (sizing owned by [TDD.md](TDD.md) §4.2). |
| **bbox** | Bounding box. `[x0, y0, x1, y1]` page coordinates that let the UI highlight the exact source region of a citation. |
| **anchor_quote** | The verbatim source text a citation points at; the human-readable proof independent of coordinates. |
| **Bi-temporal** | Two time axes stored separately: _valid time_ (`valid_from`/`valid_to`, when a fact was true in the world) and _recorded time_ (`recorded_at`, when we learned it). Lets the system answer "what did we believe on date X". |
| **Entity resolution (ER)** | Deciding that "Apex Logistics", "Apex Logistics Inc." and "APEX LOGISTICS, LLC" are one entity. Two-stage: blocking, then merge/adjudicate. |
| **Ontology** | The controlled vocabulary of entity types and relationship types. Versioned by `ONTOLOGY_VERSION`; a bump triggers backfill. |
| **Parquet** | Columnar file format. Extracted tables are exported to S3 as Parquet so DuckDB can aggregate them exactly instead of estimating from text. |
| **Outbox (transactional outbox)** | A table written in the _same_ ACID transaction as the state change; a relay drains it to Neo4j/Redis Cache. Guarantees the graph never diverges from Postgres. **(ADR)** |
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
| **EvidenceItem** | A globally unique UUID provenance payload (`evidence_items`) backing a citation (`pdf_passage`, `image_region`, `sql`, or `graph_path`), addressable via `GET /v1/evidence/{evidence_id}`. **(ADR)** |
| **NLI** | Natural Language Inference. A DeBERTa model hosted on `rag-ml-inference` scores whether the cited evidence _entails_ the sentence; low scores force revision or abstention. |
| **nli_pass_rate** | The fraction of sentences passing the entailment threshold. A canary health metric (NFR-02). |
| **Symbolic guardrail** | Non-LLM validation: cited IDs must exist in the retrieved set, numbers/dates must appear in the source span, no unauthorized document may leak. |
| **Spotlighting** | Wrapping untrusted retrieved content and document metadata in per-request nonce-delimited tags so the model can distinguish instruction from data. Defeats most indirect prompt injection. |
| **KV prefix caching** | Reusing the model's attention cache for a stable prompt prefix (system rules, tool schemas, ontology) across agent iterations. |
| **Matryoshka embeddings** | Embeddings whose first _n_ dimensions are themselves a valid lower-dimensional embedding (truncated to 1,024 dims per [ADR-0005](adr/0005-model-pinning-and-provider-policy.md)). |
| **Denial of wallet** | An attack or bug that burns LLM spend. Mitigated by hard `max_iterations` / `max_total_tokens` / `max_tool_calls` ceilings. |
| **LLMGateway** | The sole internal interface for external LLM, VLM, embedding, and reranker calls, enforcing immutable pinned model roles, ZDR headers, PII masking, rate limits, and spend accounting. **(ADR)** |
| **Inference service (`rag-ml-inference`)** | Dedicated stateless internal ML RPC tier hosting DeBERTa NLI, `bge-reranker-v2-m3`, and Presidio NER so `rag-api` stays lightweight with zero ML weights. **(ADR)** |

## 5. Security & compliance

| Term | Definition |
| :--- | :--- |
| **SecurityContext** | A frozen, server-injected `(tenant_id, user_principal_id, role, effective_principal_ids, auth_session_id, auth_method)` object derived from a verified, unrevoked AegisGraph JWT. Never derived from a request body and never exposed to LLM tool schemas. **(ADR)** |
| **Authentication Mode** | Per-tenant setting (`local_only`, `hybrid`, `oidc_only`) controlling whether users authenticate via first-party local credentials, federated OIDC SSO, or both. **(ADR)** |
| **Refresh Token Family** | A lineage of rotating single-use refresh tokens (`auth_sessions.family_id`) issued from one login; replaying an already-rotated token revokes the entire family. **(ADR)** |
| **Routing-prefixed token** | A pre-auth opaque token (`ag_rt_<tenant_hex>_<secret>`, `ag_inv_...`, `ag_rst_...`) whose non-secret tenant prefix lets `rag-api` bind `SET LOCAL app.current_tenant_id` before querying `SHA-256(full_token)` under RLS with zero `BYPASSRLS`. **(ADR)** |
| **Bootstrap Admin Token** | A single-use, 24-hour invitation token minted by the out-of-band operator CLI (`aegis-admin`) so a newly provisioned tenant's first **Tenant Administrator** can register without plaintext secrets in manifests. **(ADR)** |
| **Break-glass admin** | An operator-flagged `tenant_admin` (`is_break_glass = true`, bounded by `break_glass_expires_at`) authorized to authenticate via `POST /v1/auth/break-glass/login` for a non-renewable 1-hour audited session during an OIDC IdP outage. **(ADR)** |
| **JIT provisioning** | Just-in-time OIDC user creation and group/role synchronization at `/v1/auth/oidc/{tenant_slug}/callback` (requiring `email_verified == true` for linking and never silently auto-linking to a local `tenant_admin`). **(ADR)** |
| **Last-admin protection** | A database-locked guard preventing deactivation or role demotion of the final active `tenant_admin` in a tenant (`409 LAST_ADMIN_PROTECTED`). **(ADR)** |
| **RLS** | Row-Level Security. PostgreSQL policies (`USING` + `WITH CHECK`) scoped to `current_setting('app.current_tenant_id')` plus composite tenant FKs so no application query can cross tenant boundaries. |
| **ACL / RBAC** | Access control list (per-document/section `read`/`write`/`admin` allow/deny grants) / role-based access control. AegisGraph separates canonical **Tenant Roles** for API capabilities from **Groups**, **Document Accessibility**, and **Explicit-deny** ACLs projected per-document to Neo4j as `allowed_principals` / `denied_principals`; see [auth-and-access-control.md](auth-and-access-control.md) and [Database Design.md](Database%20Design.md) §4. **(ADR)** |
| **Explicit-deny** | A deny rule always wins over any allow. The resolution order is owned by [auth-and-access-control.md](auth-and-access-control.md) §4. |
| **Path-wide authorization** | A graph traversal is permitted only if _every_ per-document relationship on the path satisfies `allowed_principals` and `denied_principals` for the caller's `effective_principal_ids` (explicit-deny wins unconditionally). **(ADR)** |
| **Presigned URL** | A time-limited, signature-bearing object-store URL used for versioned uploads and Parquet mounts (TTLs owned by [.env.example](../.env.example)). |
| **SSE-KMS** | S3 server-side encryption with a KMS-managed key. Per-tenant keys enable crypto-shredding. |
| **Crypto-shredding** | Destroying the encryption key to render ciphertext unrecoverable — erasure without touching every backup. |
| **ZDR** | Zero Data Retention. A provider setting/header asserting the prompt is not stored or trained on. |
| **SSRF** | Server-Side Request Forgery. Mitigated by egress allowlisting, OIDC URL validation, and DuckDB `enable_external_access = false`. |
| **PII vault** | Presidio masks PII locally into BM25-safe deterministic per-tenant `HMAC-SHA256` tokens (`PII_<TYPE>_<hash8>`) and stores the KMS-encrypted mapping per tenant in PostgreSQL (`pii_vault_mappings`), so raw PII never leaves the trust boundary for PII-vault-enabled / HIPAA tenants. **(ADR)** |
| **W3C `trace_id`** | Canonical 32-lowercase-hex W3C Trace Context identifier minted at `rag-api` and propagated across HTTP responses, Application Logs, `security_audit_logs`, Celery, `transactional_outbox`, OTel, and Langfuse. **(ADR)** |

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
