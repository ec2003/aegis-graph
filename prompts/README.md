# AegisGraph Prompt Registry (`prompts/`)

Versioned YAML prompt templates synced idempotently to Langfuse via [`sync.py`](sync.py)
(WBS 1.2.6; see [`docs/Source Code Documentation.md`](../docs/Source%20Code%20Documentation.md)
§6.1 and [`docs/TDD.md`](../docs/TDD.md) §4.3).

## Templates

| File | Prompt Name | Model Role (ADR-0005) | Purpose |
| :--- | :--- | :--- | :--- |
| `router.yaml` | `aegis-router` | `LLM_MODEL_FAST` | Adaptive Complexity Router (6 canonical `routed_intent` classes) |
| `decomposer.yaml` | `aegis-decomposer` | `LLM_MODEL_FAST` | Multi-hop DAG sub-question decomposition |
| `synthesis.yaml` | `aegis-synthesis` | `LLM_MODEL_SYNTH` | Closed-world spotlighted synthesis with `evidence_id` locking |
| `conflict_surfacing.yaml` | `aegis-conflict-surfacing` | `LLM_MODEL_SYNTH` | Bi-temporal / cross-document conflict surfacing |
| `abstention.yaml` | `aegis-abstention` | `LLM_MODEL_SYNTH` | Graceful structured abstention naming missing facts |
| `contextual_prefix.yaml` | `aegis-contextual-prefix` | `LLM_MODEL_FAST` | Contextual Retrieval situational prefix generation |
| `entity_extraction.yaml` | `aegis-entity-extraction` | `LLM_MODEL_FAST` | Ontology-governed bi-temporal entity and triple extraction |

## Template Contract

Every `*.yaml` template in this directory must satisfy:

1. **Role-based pinning only (ADR-0005):** `model_role` references a canonical role
   (`LLM_MODEL_FAST`, `LLM_MODEL_SYNTH`, `VLM_MODEL`, `EVAL_JUDGE_MODEL`) — never a hardcoded
   vendor model name or floating alias.
2. **KV-prefix ordering (`kv_prefix_ordered: true`):** System instructions, tool schemas, and
   ontology definitions appear in the static `system` prefix, while volatile evidence and user
   queries appear in the trailing `user` message ([`docs/TDD.md`](../docs/TDD.md) §4.3).
3. **Strict variable parity:** Every `{{variable}}` placeholder in `messages` must be declared in
   `variables`, and every declared variable must be referenced in `messages`.
4. **Deterministic idempotency:** [`sync.py`](sync.py) hashes the canonical normalized prompt
   payload (`aegis_content_sha256`) and skips Langfuse upserts when the remote active prompt
   already carries the same hash.

## CLI Usage

Validate all templates locally with zero network or credentials:

```bash
uv run python prompts/sync.py --dry-run
```

Sync templates idempotently to Langfuse using environment variables from `.env` (never pass
secrets on the command line):

```bash
uv run python prompts/sync.py
```

Required environment variables for live sync (matching [`.env.example`](../.env.example)):

- `LANGFUSE_HOST`
- `LANGFUSE_PUBLIC_KEY`
- `LANGFUSE_SECRET_KEY`
