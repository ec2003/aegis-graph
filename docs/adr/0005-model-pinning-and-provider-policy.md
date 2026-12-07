# 0005. Model pinning policy and provider abstraction

- **Status:** Accepted
- **Date:** 2026-12-07
- **Deciders:** ML, Security
- **Affects:** [SyRS.md](../SyRS.md) §2.3, [Source Code Documentation.md](../Source%20Code%20Documentation.md) §6.3, [.env.example](../../.env.example), [TDD.md](../TDD.md) §4.4

## Context

[SyRS.md](../SyRS.md) §2.3 declared "floating provider aliases are banned; all models are
pinned by dated snapshot or immutable digest", then — in the same section — specified
"`gpt-4o-mini-2024-07-18` **or** `gemini-2.5-flash` pinned version" (an unresolved choice, and
an undated alias) and "Frontier reasoning model" (**unpinnable by description**). The suite
also named four model roles while the environment contract
([Source Code Documentation.md](../Source%20Code%20Documentation.md) §6.3) exposed only two
variables. Evaluation results were therefore not reproducible.

## Decision

1. **Every model is referenced by a role, resolved from environment, and pinned by an
   immutable identifier** (dated snapshot for hosted APIs, digest or checksum for self-hosted
   weights). No floating alias reaches production or the eval pipeline; startup **fails closed**
   if a pin is missing or matches a known-alias pattern.
2. **Six roles**, each with its own variable, defaulted to a concrete pin:

   | Role | Variable | Default pin class |
   | :--- | :--- | :--- |
   | Router / rewriter / entity disambiguation | `LLM_MODEL_FAST` | dated small-model snapshot |
   | Synthesis / complex SQL generation | `LLM_MODEL_SYNTH` | dated frontier snapshot |
   | NLI citation auditor | `NLI_MODEL` | self-hosted DeBERTa-v3-large-MNLI weights + hash |
   | Embeddings | `EMBEDDING_MODEL` | dated snapshot, Matryoshka, truncated to 1,024 dims |
   | Chart / image captioning | `VLM_MODEL` | dated snapshot |
   | Cross-encoder reranker | `RERANKER_MODEL` | self-hosted weights + hash |

3. **Providers are reached through one internal gateway interface** (`LLMGateway`) that
   enforces rate limits, cost accounting, ZDR headers, and PII redaction. No module imports a
   vendor SDK directly. Provider choice is therefore a deployment-time configuration, not a
   code decision.
4. **An eval run is only comparable if all six pins match.** `eval_runs.pipeline_config_jsonb`
   records the resolved pins, and the CI gate compares like with like.

## Consequences

- **Easier:** reproducible evals; a provider swap is a config change; the "Frontier reasoning
  model" ambiguity disappears because it is a role with a pin.
- **Harder:** a model upgrade is a deliberate PR that changes a pin and updates the Ragas
  baseline in the same commit.
- **Forbidden:** any `gpt-4o`, `claude-sonnet-latest`, `gemini-flash` style alias in code,
  config, or docs.
- **Verified by:** startup validation; Tier-1 unit test asserting an alias string is rejected;
  `eval_runs.pipeline_config_jsonb` completeness check.

## Alternatives considered

- **One provider, hardcoded.** Rejected: enterprise tenants have procurement constraints, and
  air-gapped deployments require a self-hosted path.
- **Unpinned "latest" for evaluation.** Rejected: makes the NFR-02 gates meaningless because
  the baseline moves underneath them.
