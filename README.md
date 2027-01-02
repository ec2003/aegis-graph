# AegisGraph

**Enterprise hybrid Graph RAG and agentic analytics.** Ingest messy document batches
(PDF, DOCX, XLSX, PPTX, CSV, images) and ask multi-hop questions across text, entities and
tabular figures — with sentence-level, click-to-verify provenance and strict tenant isolation.

> **Status: Design Baseline v1.0 + Sprint 0 Scaffolding.** The `uv` workspace
> (`apps/api`, `apps/ml-inference`, `apps/worker`, `apps/web`, `packages/core`), split
> containers, local Docker Compose stack, Kubernetes base manifests, Tier 1–2/UI CI workflows,
> `openapi.yaml`, `ontology.yaml`, `prompts/` sync CLI, split `BaseSettings`, and `LLMGateway`
> are scaffolded. Domain ingestion, auth, retrieval, and agent pipelines are not implemented yet;
> see [Roadmap](#roadmap) for current state.

---

## Why this exists

Most "chat with your documents" systems fail four tests an enterprise actually applies:

| Failure | AegisGraph's answer |
| :--- | :--- |
| "How do I know the answer is right?" | Every sentence carries `evidence_ids`; each resolves to a PDF bounding box, a `safe_sql` statement, or a graph path. A local NLI model scores entailment before the answer is returned. |
| "It can't count." | Tables are extracted to Parquet and aggregated by sandboxed DuckDB SQL, not estimated from prose. |
| "It can't connect facts across documents." | A knowledge graph supplies the joins; multi-hop questions are answered by a bounded planner/verifier loop. |
| "My data leaked." | Tenant-scoped presigned uploads, PostgreSQL row-level security, path-wide ACL filtering in the graph, and explicit-deny semantics. |

The design's distinguishing property is that **it degrades honestly**: an unanswerable
question produces a structured abstention naming the missing facts, never a plausible guess.

## Architecture at a glance

```mermaid
flowchart LR
    U["Web App<br/>bbox highlighter<br/>SQL & subgraph drawers"] --> API["FastAPI<br/>JWT · SecurityContext · SSE"]
    API --> CACHE["4-layer cache<br/>corpus_epoch invalidation"]
    CACHE --> AGENT["LangGraph agent<br/>adaptive router"]
    AGENT --> GRAPH["Neo4j<br/>path-ACL traversal · PPR"]
    AGENT --> SQL["DuckDB sandbox<br/>sqlglot AST · no external access"]
    AGENT --> NLI["DeBERTa NLI auditor<br/>+ output sanitizer"]
    NLI --> API
    S3["S3 / MinIO<br/>raw · assets · Parquet"] --> ING["Quarantine → Docling<br/>VLM → entity resolution"]
    ING --> PG[("PostgreSQL 16<br/>system of record · outbox")]
    PG --> GRAPH
```

Full component, request-flow and lifecycle diagrams:
[`docs/Architecture.md`](docs/Architecture.md). Store ownership is fixed by
[ADR-0001](docs/adr/0001-hybrid-multi-store-architecture.md).

**Stack:** Python 3.12 · FastAPI · LangGraph · React 19 + TypeScript + Vite · Docling ·
ClamAV · `rag-ml-inference` (DeBERTa NLI · `bge-reranker-v2-m3` · Presidio NER) ·
PostgreSQL 16 · Neo4j 5.20 · DuckDB · S3/MinIO · Redis Stack/Valkey (split Cache/Broker & Auth) ·
Celery · Langfuse.

---

## Documentation

Read [`docs/README.md`](docs/README.md) first — it is the index and owns the
single-source-of-truth matrix.

| Document | What it answers |
| :--- | :--- |
| [AegisGraph.md](docs/AegisGraph.md) | What the product is, scope, decision register |
| [SRS.md](docs/SRS.md) | What the system must do — FR/NFR with thresholds and acceptance criteria |
| [SyRS.md](docs/SyRS.md) | Where it runs — sizing, network zones, pinned models, DR targets |
| [Architecture.md](docs/Architecture.md) | How the components fit together |
| [TDD.md](docs/TDD.md) | How each mechanism works — ingestion, entity resolution, orchestration, guardrails |
| [API Documentation.md](docs/API%20Documentation.md) | HTTP + SSE contract, error envelope |
| [Source Code Documentation.md](docs/Source%20Code%20Documentation.md) | Target repo layout, module contracts, configuration |
| [Database Design.md](docs/Database%20Design.md) | **Schema of record** — all DDL, indexes, RLS policies |
| [WBS.md](docs/WBS.md) | Work breakdown, sprints, acceptance |
| [auth-and-access-control.md](docs/auth-and-access-control.md) | Hybrid auth, roles, RBAC matrix, document ownership & accessibility |
| [GLOSSARY.md](docs/GLOSSARY.md) | Every domain term |
| [TRACEABILITY.md](docs/TRACEABILITY.md) | Requirement → design → work → table → endpoint → test |
| [TESTING.md](docs/TESTING.md) · [OPERATIONS.md](docs/OPERATIONS.md) · [THREAT-MODEL.md](docs/THREAT-MODEL.md) · [DATA-PRIVACY.md](docs/DATA-PRIVACY.md) | Test strategy, runbooks, security, privacy |
| [docs/adr/](docs/adr/README.md) | Binding decisions with rationale |

### Validating the documentation

```bash
pwsh -File scripts/check-docs.ps1
```

Offline, standard-library only (7 checks). Fails on leaked Markdown escapes, unbalanced code
fences or missing language tags, broken relative file/`#anchor` links, docs/ADRs missing from
their index, missing document-control banners or non-kebab-case new filenames, `CREATE TABLE`
outside `Database Design.md` (`ADR-0003`), or two-way `.env.example` ↔ `Source Code Documentation.md`
§6.3 drift. It exists because the v1.0 baseline shipped 668 leaked escapes, zero SQL code fences
and no cross-links at all.

---

## Repository layout

```plaintext
aegis-graph/
├── README.md                  # you are here
├── AGENTS.md                  # operational contract for coding agents
├── CONTRIBUTING.md            # workflow, conventions, definition of done
├── SECURITY.md                # vulnerability disclosure + security invariants
├── CHANGELOG.md               # released changes (Keep a Changelog)
├── CODE_OF_CONDUCT.md
├── pyproject.toml             # uv workspace & dev tooling config
├── uv.lock                    # locked Python dependency graph
├── .python-version            # pinned Python 3.12
├── .editorconfig              # whitespace/indent rules
├── .markdownlint.json         # Markdown style rules
├── .env.example               # the authoritative executable environment contract
├── openapi.yaml               # OpenAPI 3.1.0 machine-readable API contract
├── ontology.yaml              # canonical KG ontology & entity resolution contract
├── apps/
│   ├── api/                   # lightweight FastAPI + SSE service (zero ML weights)
│   ├── ml-inference/          # stateless synchronous ML RPC tier (ADR-0013)
│   ├── worker/                # Celery worker (queue_heavy ingest / queue_fast outbox)
│   └── web/                   # React 19 + TypeScript + Vite SPA + Playwright/axe
├── packages/core/             # split BaseSettings (config.py) & provider-agnostic LLMGateway
├── prompts/                   # versioned YAML templates + idempotent Langfuse sync CLI
├── docker/                    # Dockerfile.{api,inference,worker} & local docker-compose.yml
├── infra/                     # Kubernetes base manifests & default-deny NetworkPolicies
├── tests/unit/                # Tier 1 unit & contract tests
├── docs/                      # the specification set (see docs/README.md)
│   └── adr/                   # architecture decision records (0001–0014)
├── .github/
│   ├── pull_request_template.md # PR checklist & verification template
│   └── workflows/             # docs.yml & ci-cd.yml (Tier 1, Tier 2, UI E2E)
├── scripts/
│   └── check-docs.ps1         # documentation integrity gate (7 checks)
└── src/aegis_graph/           # legacy placeholder CLI entry point
```

The full **target** module layout — including upcoming `packages/core/{security,retrievers,agent,cache,db,observability}`, `evals/`, `tests/integration/`, and `tests/redteam/` — is specified in
[Source Code Documentation.md](docs/Source%20Code%20Documentation.md) §6.1.

---

## Roadmap

| Phase | State | Evidence |
| :--- | :--- | :--- |
| Design baseline v1.0 | **Done** | This documentation suite |
| Scaffolding: target layout, CI, containers, local compose & DoR contracts | **Done (Sprint 0)** | [WBS Sprint 0 (`1.2.3`, `1.2.5`, `1.2.6`)](docs/WBS.md), [openapi.yaml](openapi.yaml), [ontology.yaml](ontology.yaml), [prompts/README.md](prompts/README.md) |
| Vertical slice: auth, `rag-ml-inference`, ingest/PII vault, hybrid index & ACLs | Not started | [WBS Sprints 1–2](docs/WBS.md) |
| Multi-hop planner/verifier, checkpoints, DuckDB SQL sandbox, citation lock & sanitizer | Not started | [WBS Sprints 3–4](docs/WBS.md) |
| Q&A SSE API, feedback/DSAR governance & Tier-3 Ragas CI gate | Not started | [WBS Sprint 5](docs/WBS.md) |
| Verification & Admin Console SPA (`apps/web`), load benchmarks & red-teaming | Not started | [WBS Sprint 6](docs/WBS.md) |
| Compliance/DR drills, red-team remediation, canary rollout & sign-off | Not started | [WBS Sprint 7](docs/WBS.md) |

Remaining open documentation gaps — no tutorial/quick start, high-fidelity UI wireframes, and
`$/query` cost model — are listed in
[`docs/README.md` §6](docs/README.md#6-known-documentation-gaps).

---

## Contributing

Read [`CONTRIBUTING.md`](CONTRIBUTING.md). Documentation changes are held to the same review
standard as code: the [documentation conventions](docs/README.md#4-documentation-conventions)
are enforced by `scripts/check-docs.ps1`, and any normative change needs a review plus a
`CHANGELOG.md` entry.

For a new binding technical decision, add an ADR in [`docs/adr/`](docs/adr/README.md) rather
than editing a decision in place.

## Security

Do not open a public issue for a vulnerability. See [`SECURITY.md`](SECURITY.md) for the
private reporting channel, scope, and the architectural invariants that must never be weakened:
tenant isolation, `SecurityContext` injection, prompt spotlighting, SQL AST allowlisting, and
output sanitisation.

## License

[Apache-2.0](LICENSE). Copyright the AegisGraph contributors.

