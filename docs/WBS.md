> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Doc ID:** AG-WBS-008 (8 of 8) · **Owner:** Platform Engineering · **Last reviewed:** 2026-12-09 · **Index:** [docs/README.md](README.md)
>
> This document specifies a target design. No part of it is implemented in this repository yet; see the [roadmap](../README.md#roadmap) for current state.

This Work Breakdown Structure (WBS) applies a **deliverable-oriented, 4-level hierarchy** structured under the **100% Rule**—capturing every engineering, data, evaluation, and release deliverable required to ship a reliability-first, multi-document AI Agent Q&A platform. To fit the **Agile/Scrum framework**, Level 1–2 elements serve as your stable Product Epics and release scope, while Level 3–4 work packages act as a rolling-wave Product Backlog decomposed into Sprint Backlogs across an indicative 7-sprint cadence (Sprint 0 through Sprint 6).

## **WBS Architecture & Agile Governance**

Each work package is scoped so a single Scrum cross-functional squad (AI/ML Engineer, Data/Backend Engineer, Frontend Engineer, QA/Eval Engineer) can estimate, execute, and verify it within a standard 2-week sprint.

| WBS Level | Scrum Equivalent | Purpose | Granularity |
| :---- | :---- | :---- | :---- |
| **Level 0** | Product Vision | Complete Multi-Document AI Agent Q&A System | Release-level outcome |
| **Level 1** | Epics / Workstreams | 6 core architectural & delivery pillars (1.0–6.0) | Multi-sprint capability |
| **Level 2** | Features / Sub-Deliverables | Independently testable system components (1.1, 2.3) | 1–2 sprints |
| **Level 3** | Work Packages / User Stories | Assignable deliverables with strict acceptance criteria (1.1.1) | 8–40 effort hours |

## **Granular Work Breakdown Structure**

### **1.0 Discovery, Architecture & Scrum Foundation**

Establishes measurable reliability baselines, hybrid storage blueprints, and sprint governance before model or pipeline engineering begins.

* **1.1 Product Scope & Reliability Baselines**  
  * 1.1.1 **Corpus Audit & Failure-Mode Taxonomy:** Catalog target document formats, average length, update frequency, cross-document references, and high-risk query types (multi-hop synthesis, conflicting versions, unanswerable queries).  
  * 1.1.2 **Accuracy & Hallucination KPI Charter:** Define quantitative release gates for Faithfulness, Context Adherence, Citation Precision, Multi-Hop Recall, and Abstention Accuracy.  
  * 1.1.3 **Scrum Setup & Backlog Calibration:** Establish Definition of Ready (DoR), Definition of Done (DoD) tied to evaluation gates, story-point reference baselines, and initial prioritized Product Backlog.  
* **1.2 Target System Architecture & DevOps Foundation**  
  * 1.2.1 **Hybrid Data Architecture Blueprint:** Finalize schemas connecting the Relational Database (RDB) for document metadata/lineage/structured tables with the Vector Store and entity/relationship index.  
  * 1.2.2 **Agent Orchestration & Tool Contract Spec:** Define typed, parameterized read-only retrieval tools rather than free-form query generation to eliminate syntax errors and injection risks.  
  * 1.2.3 **Environment & LLM Gateway Provisioning:** Stand up Dev, Staging, and Prod environments via Infrastructure as Code (IaC), centralized secrets management, and an LLM router with rate limiting and cost tracking.
  * 1.2.4 **Tenant Provisioning & Quota Setup:** Operator runbook and automation for creating a tenant, its `tenant_settings` profile, KMS key, cache namespace, and TPM/RPM quota. Acceptance: a new tenant is usable end to end without a manual database session. (ADR-0006)
  * **Definition-of-Ready prerequisite contracts (before Sprints 1–5):** Author machine-readable `openapi.yaml` (Sprint 1), `ontology.yaml` / `ONTOLOGY_VERSION` schema (Sprint 1), `prompts/` YAML-to-Langfuse sync contract (Sprint 2), and verification UI wireframe specification (Sprint 5).

### **2.0 Multi-Document Ingestion & Hybrid Indexing Pipeline**

Transforms heterogeneous source files into structured, traceable, and access-controlled knowledge optimized for cross-document retrieval.

* **2.1 Layout-Aware Parsing & Sync Pipeline**
  * 2.1.1 **Multi-Format Document Connectors:** Ingestion workers for the FR-01 format set (PDF, DOCX, XLSX, PPTX, CSV, PNG/JPEG) with OCR fallback for scanned pages.
  * 2.1.2 **Structural & Bounding-Box Extraction:** Preserve tables, section hierarchies, headers, footnotes and page/character coordinates required for exact UI citation highlighting.
  * 2.1.3 **Deduplication & Incremental Delta Sync:** Content hashing, document versioning, soft deletes and incremental re-indexing to avoid stale-document contradictions.
  * 2.1.4 **Quarantine & Structural Cleaning:** Magic-byte verification, ZIP/XML decompression-ratio ceiling, ClamAV scan, external-entity resolution disabled. Nothing untrusted reaches a parser. Acceptance: a spoofed extension and a zip bomb are both rejected pre-parse. (FR-01)
* **2.2 Chunking, Enrichment & Access Control**
  * 2.2.1 **Hierarchical Parent-Child Chunking:** Parent-section and child-paragraph indexing so the agent can expand context without flooding the prompt. Sizing owned by [TDD.md](TDD.md) §4.2.
  * 2.2.2 **Metadata & Cross-Reference Extraction:** Extract dates, authors, version tags, named entities and explicit inter-document citations during ingestion.
  * 2.2.3 **ACL & Security Tagging:** Bind document- and section-level ACL metadata to every indexed record, denying by default where no allow exists.
  * 2.2.4 **4-Layer Cache & corpus_epoch Invalidation:** Content-addressed artifact cache, deterministic tool micro-cache, KV-prefix-ordered prompts, ACL-partitioned semantic cache, and the per-tenant monotonic epoch that invalidates all of it in O(1). Acceptance: any document mutation makes every prior cache key unresolvable. (FR-07)
  * 2.2.5 **PII Vault (Presidio + HMAC-SHA256):** Local deterministic masking (`<TYPE-hash8>`) backed by KMS-encrypted `pii_vault_mappings`, applied before any external VLM/embedding/LLM call and re-identified only at the authenticated API boundary. Mandatory for HIPAA-profile tenants. (FR-08, ADR-0008)
* **2.3 Hybrid Storage & Retrieval Layer (PostgreSQL + Neo4j + S3)**
  * 2.3.1 **RDB Metadata & Structured Table Store:** Deploy the relational tables of record — registry, version lineage, sections, chunks, extracted tables, ACLs, traces and citations. Schema owned by [Database Design.md](Database%20Design.md).
  * 2.3.2 **Hybrid Dense + Sparse Vector Index:** Dense embeddings in Neo4j, BM25 lexical search in PostgreSQL full-text search, fused by Reciprocal Rank Fusion and a cross-encoder reranker. (ADR-0001, ADR-0004)
  * 2.3.3 **Cross-Document Relationship Index:** Build the entity/relationship graph in Neo4j with its canonical PostgreSQL mirror, enabling precise counting, conflict surfacing and multi-hop traversal. Acceptance: a two-hop question returns only paths authorized end to end. (ADR-0001)
  * 2.3.4 **Transactional Outbox, Relay & Nightly Reconciler:** Write the outbox in the same transaction as the state change; drain it to Neo4j/Redis; reconcile Postgres against Neo4j and S3 nightly and repair orphans. Acceptance: killing the relay mid-batch is repaired to zero drift. (ADR-0002)



### **3.0 Multi-Hop Agentic Reasoning & Orchestration Engine**

Drives iterative planning, tool selection, cross-document traversal, and autonomous error recovery so the agent gathers complete evidence before answering.

* **3.1 Query Understanding & Routing**
  * 3.1.1 **Query Complexity Classifier & Router:** Route queries across distinct paths — single-hop lookup, multi-hop cross-document synthesis, structured aggregation, or out-of-domain rejection.
  * 3.1.2 **Multi-Hop Query Decomposer:** Break compound questions into an ordered plan of atomic sub-questions with explicit dependency resolution between hops.
  * 3.1.3 **Ambiguity Detection & Clarification Gate:** Detect underspecified terms or conflicting entity references and ask the user, instead of making silent assumptions.
* **3.2 Parameterized Tooling & Stateful Execution**
  * 3.2.1 **Specialized Retrieval Toolset:** Modular agent tools for hybrid chunk search, structured metadata/table lookup, section-window expansion, and cross-document link traversal.
  * 3.2.2 **Semantic Tool Selection & Schema Enforcement:** Filter candidate tools per sub-task and enforce strict typed parameter validation to prevent tool-calling hallucinations.
  * 3.2.3 **Stateful Orchestration Graph:** Multi-step execution state machine with deterministic hop budgets, cycle detection, token-window pruning and parallel sub-query execution.
  * 3.2.4 **Python Analytics Sandbox (Deferred / MicroVM-Only):** Post-v1 optional extension (`e2b` / `gvisor` microVM only — `--network=none`, read-only rootfs, zero host mounts; in-process fallback forbidden). DuckDB SQL handles all v1 tabular analytics. (FR-04, ADR-0010)
* **3.3 Reflective Retry & Autonomous Recovery**
  * 3.3.1 **Evidence Sufficiency Evaluator:** Score retrieved chunks after each hop for relevance, completeness and cross-document coverage before advancing to synthesis.
  * 3.3.2 **Reflective Retry Loop:** Catch empty retrievals, schema/join mismatches or weak matches and reformulate or switch strategy instead of guessing.
  * 3.3.3 **Graceful Abstention Protocol:** Structured refusal naming exactly which required facts were absent when the evidence threshold is not met.

### **4.0 Grounding, Citation Enforcement & Anti-Hallucination Guardrails**

Contains model fabrication at synthesis time through closed-world prompting, verifiable claim attribution, and automated post-generation verification.

* **4.1 Grounded Synthesis & Provenance**
  * 4.1.1 **Closed-World Synthesis Prompting:** Context-highlighting prompts that prohibit reliance on pretrained knowledge and require step-by-step evidence linkage.
  * 4.1.2 **Claim-Level Inline Citation Binding:** Map every factual assertion to numbered source chunk IDs, document versions and page spans.
  * 4.1.3 **Cross-Document Conflict Surface Logic:** Detect contradictory claims across documents or dates and report both sources with version timestamps rather than silently reconciling them.
* **4.2 Post-Generation Verification & Runtime Guardrails**
  * 4.2.1 **Fact-Verification Critique Loop:** A secondary pass (DeBERTa NLI auditor) that matches each draft claim against quoted source spans and revises or abstains on unsupported assertions.
  * 4.2.2 **Symbolic Guardrails & Citation FK Lock:** Deterministic validator asserting every cited `evidence_id` exists in the retrieved authorized set (`claim_citations` FK lock to `document_chunks`/`extracted_tables`), numeric values match source spans, and `allowed_principals`/`denied_principals` hold. (FR-05, FR-08, ADR-0009)
  * 4.2.3 **Output Sanitization & Abstention Enforcement:** Strip external URLs and Markdown image links (`NR-01`), re-identify authorized PII vault tokens at the trusted boundary, and enforce structured `abstained: true` payloads with `missing_facts` (`UI-06`). (FR-05, NR-01)
### **5.0 Evaluation Harness, Observability & Quality Assurance**

Runs continuously alongside development sprints to prove empirically that every architectural iteration lowers hallucination rates without breaking latency.

* **5.1 Golden Benchmark & Automated Evals**
  * 5.1.1 **Multi-Category Golden Q&A Dataset:** Labelled test sets spanning single-hop facts, 2-to-4-hop synthesis, conflicting-document edge cases and unanswerable adversarial questions. Schema owned by [TESTING.md](TESTING.md) §2.
  * 5.1.2 **Automated RAG & Agent Eval Pipeline:** Repeatable scoring for context adherence, groundedness, citation precision/recall, multi-hop accuracy and abstention rate, using a pinned LLM judge plus deterministic numeric checks.
  * 5.1.3 **CI/CD Quality Regression Gate:** Benchmark runs on every pull request so a prompt, model or chunking change that degrades a hallucination metric fails build promotion. Thresholds owned by [SRS.md](SRS.md) NFR-02.
* **5.2 Telemetry, Load & Security QA**
  * 5.2.1 **End-to-End Trajectory Tracing:** Log every query plan, hop, datastore query, retrieved chunk, verification verdict, p95 latency and token cost.
  * 5.2.2 **Latency & Concurrency Stress Testing:** Benchmark multi-hop p95 and token consumption under peak concurrency; tune caching and parallelism.
  * 5.2.3 **Security & Prompt-Injection Red-Teaming:** Test indirect injection embedded in ingested documents, SQL/tool parameter tampering and cross-tenant ACL isolation. Threat catalogue owned by [THREAT-MODEL.md](THREAT-MODEL.md).

### **6.0 Q&A Application Interface, Deployment & Release Operations**

Delivers the user-facing experience that makes agent reasoning and document provenance transparent, verifiable and continuously improvable in production.

* **6.1 Backend API & Interactive Q&A UI**
  * 6.1.1 **Streaming Q&A Orchestration API:** Authenticated REST/SSE endpoints streaming multi-hop status, grounded answers, structured citation payloads and conversation state. Contract owned by [API Documentation.md](API%20Documentation.md).
  * 6.1.2 **Interactive Citation & Reasoning Viewer UI:** Chat workspace with clickable inline citations, side-by-side source preview highlighting the exact passage, and an expandable multi-hop trace panel.
  * 6.1.3 **Corpus Admin Console & User Feedback UI:** Document upload, ingestion status and error tracking, manual re-index controls, and granular feedback ("Inaccurate", "Unsupported claim", "Wrong source").
* **6.2 Production Rollout & Continuous Learning Loop**
  * 6.2.1 **Canary Release & Production Alerting:** Feature-flagged rollout with dashboards for hallucination-flag spikes, refusal rates, ingestion failures and gateway errors. Procedures owned by [OPERATIONS.md](OPERATIONS.md).
  * 6.2.2 **Human-in-the-Loop (HITL) Eval Flywheel:** Triage workflow converting user-flagged production hallucinations into curated regression cases.
  * 6.2.3 **Operational Runbooks & Release Sign-Off:** Incident response playbooks, model-upgrade guides, final Sprint Review acceptance and handover. Delivered as [OPERATIONS.md](OPERATIONS.md).

## **Agile/Scrum Sprint Mapping**

Timeline and team size are fixed by [ADR-0006](adr/0006-deployment-baseline.md) (single cluster,
one cross-functional squad). The roadmap below maps the WBS packages into a 7-sprint sequence
(Sprint 0 plus 6 delivery sprints) that produces a demonstrable vertical slice by Sprint 2 and
layers multi-hop reliability iteratively.

| Sprint | Sprint goal | Mapped WBS packages | Sprint increment (demo deliverable) |
| :---- | :---- | :---- | :---- |
| **Sprint 0** | Architecture, KPIs & infrastructure ready | 1.1.1–1.2.4 | Provisioned dev/staging infra, schema applied, KPI charter, prioritized backlog |
| **Sprint 1** | End-to-end ingestion with quarantine and caching floor | 2.1.1–2.1.4, 2.2.1–2.2.5, 2.3.1, 2.3.4 | Quarantined multi-format ingestion populating Postgres + Neo4j projection with ACLs, epoch invalidation working |
| **Sprint 2** | Baseline single-hop agent with citations | 2.3.2, 2.3.3, 3.1.1, 3.2.1, 4.1.1, 5.1.1 | Grounded Q&A prototype with initial golden set and baseline metrics |
| **Sprint 3** | Multi-hop planning, SQL sandbox, reflective retry | 3.1.2, 3.1.3, 3.2.2–3.2.4, 3.3.1–3.3.3, 5.2.1 | Multi-hop answers with autonomous retry, sandboxed SQL proofs, trajectory traces |
| **Sprint 4** | Anti-hallucination verification and citation lock | 4.1.2, 4.1.3, 4.2.1–4.2.3, 5.1.2, 5.1.3 | Claim-level citations, conflict surfacing, NLI gate in CI |
| **Sprint 5** | Verification UI and admin console | 6.1.1–6.1.3, 5.2.2 | Interactive web app with highlighted document verification and load benchmarks |
| **Sprint 6** | Security hardening, canary rollout, HITL | 5.2.3, 6.2.1–6.2.3 | Red-teamed deployment, alerting dashboards, HITL flywheel, sign-off |

**Coverage rule.** Every FR in [SRS.md](SRS.md) §3 must map to at least one work package above;
every work package must map to an FR. The 100% Rule is audited in
[TRACEABILITY.md](TRACEABILITY.md) §1, not asserted here.
