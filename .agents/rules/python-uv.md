---
trigger: glob
globs: "**/*.py, pyproject.toml"
description: "Python 3.12 via uv, Pydantic v2 settings, ADR-0005 model pinning, and lint discipline."
---

# Python & `uv` Workspace Rules

- **Runtime & tooling:** Run all Python tools through `uv run` (Python 3.12 per `.python-version`). Keep `uv run ruff check .` clean on every touched file.
- **Dependencies:** Escalate before adding or changing any dependency in `pyproject.toml`. Justify why stdlib, existing deps, or `uv` cannot cover the need, use bounded version constraints (`>=x,<y`), and let `uv sync` update `uv.lock`.
- **Settings & environment:** Validate configuration with per-service/role Pydantic `BaseSettings` subclasses in `packages/core/config.py` using `extra="ignore"` so OS and Kubernetes variables do not fail boot. Read defaults and variable names from [`.env.example`](../../.env.example) and [`docs/Source Code Documentation.md`](../../docs/Source%20Code%20Documentation.md).
- **Model pins (ADR-0005):** Route all LLM and embedding calls through `LLMGateway` (`packages/core/llm/gateway.py`) with pinned immutable model IDs; fail closed at startup if any role resolves to a floating alias.
- **ML inference boundary (ADR-0013):** Keep `apps/api/` and `apps/worker/` free of local Presidio, reranker, and NLI weights; call `rag-ml-inference` through `MLInferenceClient`.
- **Typing & modularity:** Write explicit type annotations on public functions and Pydantic v2 schemas for cross-boundary payloads. Pass `SecurityContext` explicitly into adapters rather than via hidden globals.
