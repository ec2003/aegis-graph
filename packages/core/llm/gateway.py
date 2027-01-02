"""Provider-agnostic LLM & embedding gateway enforcing ADR-0005 and NFR-05.

Key contracts:
- Zero direct vendor SDK imports (`httpx.AsyncClient` transport only).
- Fail-closed startup validation across all 6 pinned model roles plus
  `EVAL_JUDGE_MODEL`.
- Provider-agnostic routing (`LLM_PROVIDER`, optional `EMBEDDING_PROVIDER` and
  `EMBEDDING_API_KEY` fallback) with canonical Matryoshka `EMBEDDING_DIMENSIONS`.
- Zero Data Retention (`LLM_ZERO_DATA_RETENTION`) headers and payload flags.
- Layer 3 KV-prefix-ordered prompt assembly helper for cross-hop attention reuse.
- Per-tenant sliding-window TPM/RPM rate limiting (`TENANT_TPM_LIMIT`, `TENANT_RPM_LIMIT`).
- Deterministic per-call token and spend accounting (`UsageRecord`).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal, Self

import httpx

from core.config import ApiSettings, Environment, LlmProvider, validate_model_pin

_DEFAULT_BASE_URLS: dict[str, str] = {
    "openai": "https://api.openai.com/v1",
    "azure-openai": "https://azure-openai.invalid/openai/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "vertex": "https://us-central1-aiplatform.googleapis.com/v1",
    "self-hosted": "http://localhost:8080/v1",
}

# Approximate USD per 1M tokens (input, output) for deterministic FinOps accounting.
_DEFAULT_COST_PER_MILLION: dict[str, tuple[float, float]] = {
    "gpt-4o-mini-2024-07-18": (0.15, 0.60),
    "gpt-4.1-2025-04-14": (2.00, 8.00),
    "gpt-4o-2024-11-20": (2.50, 10.00),
    "text-embedding-3-large-2024-02-01": (0.13, 0.00),
}
_FALLBACK_COST_PER_MILLION: tuple[float, float] = (1.00, 3.00)


class ModelRole(StrEnum):
    """Canonical immutable model roles defined by ADR-0005 plus eval judge."""

    FAST = "LLM_MODEL_FAST"
    SYNTH = "LLM_MODEL_SYNTH"
    NLI = "NLI_MODEL"
    EMBEDDING = "EMBEDDING_MODEL"
    VLM = "VLM_MODEL"
    RERANKER = "RERANKER_MODEL"
    EVAL_JUDGE = "EVAL_JUDGE_MODEL"


class LLMGatewayError(RuntimeError):
    """Base error raised by `LLMGateway`."""


class RateLimitExceededError(LLMGatewayError):
    """Raised when a tenant exceeds its RPM or TPM budget (HTTP 429 RATE_LIMITED)."""

    def __init__(
        self,
        *,
        tenant_id: str,
        limit_type: Literal["rpm", "tpm"],
        limit: int,
        retry_after_seconds: int,
    ) -> None:
        self.tenant_id = tenant_id
        self.limit_type = limit_type
        self.limit = limit
        self.retry_after_seconds = max(1, retry_after_seconds)
        super().__init__(
            f"Tenant {tenant_id} exceeded {limit_type.upper()} limit ({limit}); "
            f"retry after {self.retry_after_seconds}s."
        )


class ZdrPolicyViolationError(LLMGatewayError):
    """Raised when ZDR is required (e.g. HIPAA tenant) but disabled on the gateway."""


@dataclass(frozen=True, slots=True)
class UsageRecord:
    """Per-call token and spend accounting record (NFR-05 / FinOps)."""

    tenant_id: str
    role: ModelRole
    model_pin: str
    provider: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    estimated_cost_usd: float
    latency_ms: int
    zero_data_retention: bool
    trace_id: str | None = None
    recorded_at: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass(frozen=True, slots=True)
class CompletionResponse:
    """Normalized chat/completion response returned by `LLMGateway.complete`."""

    content: str
    model_pin: str
    provider: str
    usage: UsageRecord
    finish_reason: str = "stop"
    raw_id: str | None = None


@dataclass(frozen=True, slots=True)
class EmbeddingResponse:
    """Normalized embedding response returned by `LLMGateway.embed`."""

    embeddings: list[list[float]]
    dimensions: int
    model_pin: str
    provider: str
    usage: UsageRecord


@dataclass(frozen=True, slots=True)
class KvPrefixBundle:
    """Layer 3 KV-prefix-ordered prompt messages and stable prefix hash (TDD §4.3)."""

    messages: list[dict[str, str]]
    prefix_hash: str
    prefix_message_count: int


_ALLOWED_HISTORY_ROLES: frozenset[str] = frozenset({"user", "assistant"})
_FORBIDDEN_TOOL_SCHEMA_PARAMS: frozenset[str] = frozenset(
    {
        "tenant_id",
        "user_principal_id",
        "role",
        "roles",
        "effective_principal_ids",
        "auth_session_id",
        "auth_method",
    }
)
_JSON_SCHEMA_STRUCTURAL_KEYS: frozenset[str] = frozenset(
    {
        "$defs",
        "definitions",
        "additionalProperties",
        "patternProperties",
        "items",
        "anyOf",
        "oneOf",
        "allOf",
    }
)


def _check_schema_params(node: Any, *, tool_name: str) -> None:
    if not isinstance(node, dict):
        return
    props = node.get("properties")
    if isinstance(props, dict):
        for param_name, param_schema in props.items():
            if str(param_name).strip().lower() in _FORBIDDEN_TOOL_SCHEMA_PARAMS:
                raise ValueError(
                    f"Tool schema {tool_name!r} must not declare server-injected "
                    f"security parameter {param_name!r} (I-1)."
                )
            _check_schema_params(param_schema, tool_name=tool_name)
    else:
        for key, val in node.items():
            if key in _JSON_SCHEMA_STRUCTURAL_KEYS:
                continue
            if str(key).strip().lower() in _FORBIDDEN_TOOL_SCHEMA_PARAMS:
                raise ValueError(
                    f"Tool schema {tool_name!r} must not declare server-injected "
                    f"security parameter {key!r} (I-1)."
                )
            if isinstance(val, dict):
                _check_schema_params(val, tool_name=tool_name)

    required = node.get("required")
    if isinstance(required, list):
        for req_name in required:
            if str(req_name).strip().lower() in _FORBIDDEN_TOOL_SCHEMA_PARAMS:
                raise ValueError(
                    f"Tool schema {tool_name!r} must not require server-injected "
                    f"security parameter {req_name!r} (I-1)."
                )

    for defs_key in ("$defs", "definitions"):
        defs_map = node.get(defs_key)
        if isinstance(defs_map, dict):
            for def_schema in defs_map.values():
                _check_schema_params(def_schema, tool_name=tool_name)

    additional_props = node.get("additionalProperties")
    if isinstance(additional_props, dict):
        _check_schema_params(additional_props, tool_name=tool_name)

    pattern_props = node.get("patternProperties")
    if isinstance(pattern_props, dict):
        for pat_key, pat_schema in pattern_props.items():
            if str(pat_key).strip().lower() in _FORBIDDEN_TOOL_SCHEMA_PARAMS:
                raise ValueError(
                    f"Tool schema {tool_name!r} must not declare server-injected "
                    f"security parameter {pat_key!r} (I-1)."
                )
            _check_schema_params(pat_schema, tool_name=tool_name)

    items = node.get("items")
    if isinstance(items, dict):
        _check_schema_params(items, tool_name=tool_name)
    for combiner in ("anyOf", "oneOf", "allOf"):
        sub_list = node.get(combiner)
        if isinstance(sub_list, list):
            for sub in sub_list:
                _check_schema_params(sub, tool_name=tool_name)


def _validate_tool_schemas(tool_schemas: Sequence[dict[str, Any]]) -> None:
    """Reject LLM tool schemas declaring server-injected security parameters (I-1)."""
    for tool in tool_schemas:
        fn_block = tool.get("function") if isinstance(tool.get("function"), dict) else None
        tool_name = str(
            tool.get("name") or (fn_block.get("name") if fn_block else None) or "<unnamed>"
        )
        for schema_key in ("parameters", "input_schema"):
            if schema_key in tool:
                _check_schema_params(tool[schema_key], tool_name=tool_name)
            if fn_block is not None and schema_key in fn_block:
                _check_schema_params(fn_block[schema_key], tool_name=tool_name)


def assemble_kv_prefix_messages(
    *,
    system_instructions: str,
    tool_schemas: Sequence[dict[str, Any]] | None = None,
    ontology_definition: str | None = None,
    conversation_history: Sequence[dict[str, str]] | None = None,
    spotlighted_evidence: str | None = None,
    volatile_metadata: dict[str, str] | None = None,
    user_query: str,
) -> KvPrefixBundle:
    """Assemble prompt messages with static content first for Layer 3 KV-cache reuse.

    Ordering invariant (TDD §4.3):
    1. Static prefix: system instructions -> canonical tool schemas -> ontology definitions.
    2. Volatile suffix: prior turns -> spotlighted retrieved evidence -> timestamps/metadata
       -> current user query.
    """
    prefix_blocks: list[str] = [system_instructions.strip()]
    if tool_schemas:
        _validate_tool_schemas(tool_schemas)
        serialized_tools = json.dumps(list(tool_schemas), sort_keys=True, separators=(",", ":"))
        prefix_blocks.append(f"## Tool Schemas\n{serialized_tools}")
    if ontology_definition:
        prefix_blocks.append(f"## Ontology Definition\n{ontology_definition.strip()}")

    static_system_content = "\n\n".join(block for block in prefix_blocks if block)
    prefix_hash = hashlib.sha256(static_system_content.encode("utf-8")).hexdigest()

    messages: list[dict[str, str]] = [{"role": "system", "content": static_system_content}]
    prefix_count = len(messages)

    if conversation_history:
        for turn in conversation_history:
            raw_role = turn.get("role")
            if not isinstance(raw_role, str) or raw_role not in _ALLOWED_HISTORY_ROLES:
                raise ValueError(
                    "conversation_history turns must have role 'user' or 'assistant'; "
                    f"got {raw_role!r} (I-4)."
                )
            content = turn.get("content", "")
            messages.append({"role": raw_role, "content": content})

    volatile_parts: list[str] = []
    if spotlighted_evidence:
        volatile_parts.append(spotlighted_evidence.strip())
    if volatile_metadata:
        meta_lines = [f"{k}: {v}" for k, v in sorted(volatile_metadata.items())]
        volatile_parts.append("Context metadata:\n" + "\n".join(meta_lines))
    volatile_parts.append(user_query.strip())

    messages.append({"role": "user", "content": "\n\n".join(p for p in volatile_parts if p)})
    return KvPrefixBundle(
        messages=messages,
        prefix_hash=prefix_hash,
        prefix_message_count=prefix_count,
    )


@dataclass(frozen=True, slots=True)
class RateLimitReservation:
    """Opaque handle representing one acquired request + token reservation."""

    reservation_id: int
    tenant_id: str
    estimated_tokens: int


class TenantRateLimiter:
    """In-process per-tenant 60-second sliding-window RPM and TPM limiter."""

    def __init__(
        self,
        *,
        default_tpm_limit: int = 100_000,
        default_rpm_limit: int = 600,
        window_seconds: float = 60.0,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._default_tpm = default_tpm_limit
        self._default_rpm = default_rpm_limit
        self._window = window_seconds
        self._clock = clock or time.monotonic
        self._next_reservation_id = 0
        self._requests: dict[str, deque[tuple[float, int]]] = {}
        self._tokens: dict[str, deque[tuple[float, int, int]]] = {}
        self._lock = asyncio.Lock()

    def _prune(self, tenant_id: str, now: float) -> None:
        cutoff = now - self._window
        req_q = self._requests.get(tenant_id)
        if req_q is not None:
            while req_q and req_q[0][0] <= cutoff:
                req_q.popleft()
        tok_q = self._tokens.get(tenant_id)
        if tok_q is not None:
            while tok_q and tok_q[0][0] <= cutoff:
                tok_q.popleft()

    async def acquire(
        self,
        tenant_id: str,
        *,
        estimated_tokens: int,
        tpm_limit: int | None = None,
        rpm_limit: int | None = None,
    ) -> RateLimitReservation:
        """Reserve request and estimated token quota or raise `RateLimitExceededError`."""
        eff_rpm = rpm_limit if rpm_limit is not None else self._default_rpm
        eff_tpm = tpm_limit if tpm_limit is not None else self._default_tpm
        tokens_needed = max(0, estimated_tokens)

        async with self._lock:
            now = self._clock()
            self._prune(tenant_id, now)
            req_q = self._requests.setdefault(tenant_id, deque())
            tok_q = self._tokens.setdefault(tenant_id, deque())

            if len(req_q) + 1 > eff_rpm:
                oldest = req_q[0][0] if req_q else now
                retry_after = int(max(1.0, self._window - (now - oldest)))
                raise RateLimitExceededError(
                    tenant_id=tenant_id,
                    limit_type="rpm",
                    limit=eff_rpm,
                    retry_after_seconds=retry_after,
                )

            used_tokens = sum(count for _, count, _ in tok_q)
            if used_tokens + tokens_needed > eff_tpm:
                oldest = tok_q[0][0] if tok_q else now
                retry_after = int(max(1.0, self._window - (now - oldest)))
                raise RateLimitExceededError(
                    tenant_id=tenant_id,
                    limit_type="tpm",
                    limit=eff_tpm,
                    retry_after_seconds=retry_after,
                )

            self._next_reservation_id += 1
            reservation_id = self._next_reservation_id
            req_q.append((now, reservation_id))
            if tokens_needed > 0:
                tok_q.append((now, tokens_needed, reservation_id))
            return RateLimitReservation(
                reservation_id=reservation_id,
                tenant_id=tenant_id,
                estimated_tokens=tokens_needed,
            )

    async def release(self, reservation: RateLimitReservation) -> None:
        """Release a previously acquired reservation so failed calls do not retain quota."""
        async with self._lock:
            req_q = self._requests.get(reservation.tenant_id)
            if req_q is not None:
                for idx, (_, res_id) in enumerate(req_q):
                    if res_id == reservation.reservation_id:
                        del req_q[idx]
                        break
            tok_q = self._tokens.get(reservation.tenant_id)
            if tok_q is not None:
                for idx, (_, _, res_id) in enumerate(tok_q):
                    if res_id == reservation.reservation_id:
                        del tok_q[idx]
                        break

    async def reconcile_tokens(
        self,
        tenant_id: str,
        *,
        estimated_tokens: int,
        actual_tokens: int,
    ) -> None:
        """Adjust sliding-window token ledger when actual usage exceeds the estimate."""
        delta = actual_tokens - max(0, estimated_tokens)
        if delta <= 0:
            return
        async with self._lock:
            now = self._clock()
            self._prune(tenant_id, now)
            self._tokens.setdefault(tenant_id, deque()).append((now, delta, 0))


@dataclass(frozen=True, slots=True)
class LLMGatewayConfig:
    """Explicit gateway configuration enforcing all ADR-0005 pins and FinOps defaults."""

    environment: Environment = "development"
    llm_provider: LlmProvider = "openai"
    llm_api_key: str = field(default="change-me", repr=False)
    llm_base_url: str = ""
    llm_request_timeout_seconds: int = 120
    llm_zero_data_retention: bool = True
    embedding_provider: str = ""
    embedding_api_key: str = field(default="", repr=False)
    embedding_dimensions: int = 1024
    tenant_tpm_limit: int = 100_000
    tenant_rpm_limit: int = 600
    llm_model_fast: str = "openai:gpt-4o-mini-2024-07-18"
    llm_model_synth: str = "openai:gpt-4.1-2025-04-14"
    nli_model: str = "local:deberta-v3-large-mnli-fever-anli@sha256:REPLACE_WITH_DIGEST"
    embedding_model: str = "openai:text-embedding-3-large-2024-02-01"
    vlm_model: str = "openai:gpt-4o-2024-11-20"
    reranker_model: str = "local:bge-reranker-v2-m3@sha256:REPLACE_WITH_DIGEST"
    eval_judge_model: str = "openai:gpt-4.1-2025-04-14"

    @classmethod
    def from_api_settings(cls, settings: ApiSettings) -> LLMGatewayConfig:
        """Build a gateway configuration directly from validated `ApiSettings`."""
        return cls(
            environment=settings.environment,
            llm_provider=settings.llm_provider,
            llm_api_key=settings.llm_api_key.get_secret_value(),
            llm_base_url=settings.llm_base_url,
            llm_request_timeout_seconds=settings.llm_request_timeout_seconds,
            llm_zero_data_retention=settings.llm_zero_data_retention,
            embedding_provider=settings.embedding_provider,
            embedding_api_key=settings.embedding_api_key.get_secret_value(),
            embedding_dimensions=settings.embedding_dimensions,
            tenant_tpm_limit=settings.tenant_tpm_limit,
            tenant_rpm_limit=settings.tenant_rpm_limit,
            llm_model_fast=settings.llm_model_fast,
            llm_model_synth=settings.llm_model_synth,
            nli_model=settings.nli_model,
            embedding_model=settings.embedding_model,
            vlm_model=settings.vlm_model,
            reranker_model=settings.reranker_model,
            eval_judge_model=settings.eval_judge_model,
        )


def _strip_provider_prefix(model_pin: str) -> str:
    head, sep, tail = model_pin.partition("@sha256:")
    if ":" in head:
        head = head.split(":", 1)[1]
    return f"{head}{sep}{tail}" if sep else head


def _estimate_cost_usd(model_pin: str, prompt_tokens: int, completion_tokens: int) -> float:
    model_name = _strip_provider_prefix(model_pin)
    in_rate, out_rate = _DEFAULT_COST_PER_MILLION.get(model_name, _FALLBACK_COST_PER_MILLION)
    cost = (prompt_tokens * in_rate + completion_tokens * out_rate) / 1_000_000.0
    return round(cost, 8)


def _estimate_tokens_from_texts(texts: Sequence[str]) -> int:
    total_chars = sum(len(t) for t in texts)
    return max(1, (total_chars + 3) // 4)


class LLMGateway:
    """Single internal provider-agnostic gateway for LLM and embedding calls (ADR-0005)."""

    def __init__(
        self,
        config: LLMGatewayConfig | ApiSettings,
        *,
        http_client: httpx.AsyncClient | None = None,
        rate_limiter: TenantRateLimiter | None = None,
        on_usage: Callable[[UsageRecord], None] | None = None,
    ) -> None:
        if isinstance(config, ApiSettings):
            cfg = LLMGatewayConfig.from_api_settings(config)
        else:
            cfg = config

        self._config = cfg
        self._pins: dict[ModelRole, str] = {
            ModelRole.FAST: validate_model_pin(
                cfg.llm_model_fast, role=ModelRole.FAST.value, environment=cfg.environment
            ),
            ModelRole.SYNTH: validate_model_pin(
                cfg.llm_model_synth, role=ModelRole.SYNTH.value, environment=cfg.environment
            ),
            ModelRole.NLI: validate_model_pin(
                cfg.nli_model, role=ModelRole.NLI.value, environment=cfg.environment
            ),
            ModelRole.EMBEDDING: validate_model_pin(
                cfg.embedding_model, role=ModelRole.EMBEDDING.value, environment=cfg.environment
            ),
            ModelRole.VLM: validate_model_pin(
                cfg.vlm_model, role=ModelRole.VLM.value, environment=cfg.environment
            ),
            ModelRole.RERANKER: validate_model_pin(
                cfg.reranker_model, role=ModelRole.RERANKER.value, environment=cfg.environment
            ),
            ModelRole.EVAL_JUDGE: validate_model_pin(
                cfg.eval_judge_model, role=ModelRole.EVAL_JUDGE.value, environment=cfg.environment
            ),
        }

        self._owns_client = http_client is None
        self._http = http_client or httpx.AsyncClient(
            timeout=httpx.Timeout(float(cfg.llm_request_timeout_seconds))
        )
        self._rate_limiter = rate_limiter or TenantRateLimiter(
            default_tpm_limit=cfg.tenant_tpm_limit,
            default_rpm_limit=cfg.tenant_rpm_limit,
        )
        self._on_usage = on_usage
        self._usage_log: list[UsageRecord] = []

    @property
    def zero_data_retention(self) -> bool:
        return self._config.llm_zero_data_retention

    @property
    def usage_records(self) -> tuple[UsageRecord, ...]:
        return tuple(self._usage_log)

    def resolve_model(self, role: ModelRole) -> str:
        """Return the validated immutable pin for a model role."""
        return self._pins[role]

    def resolved_pins(self) -> dict[str, str]:
        """Return all resolved model pins for `eval_runs.pipeline_config_jsonb` (ADR-0005 §4)."""
        return {role.value: pin for role, pin in self._pins.items()}

    def effective_embedding_provider(self) -> str:
        """Return `EMBEDDING_PROVIDER` if configured, otherwise fall back to `LLM_PROVIDER`."""
        return self._config.embedding_provider.strip().lower() or self._config.llm_provider

    def _effective_embedding_api_key(self) -> str:
        return self._config.embedding_api_key or (
            self._config.llm_api_key
            if self.effective_embedding_provider() == self._config.llm_provider
            else ""
        )

    def _base_url_for(self, provider: str) -> str:
        if self._config.llm_base_url.strip() and provider == self._config.llm_provider:
            return self._config.llm_base_url.rstrip("/")
        return _DEFAULT_BASE_URLS.get(provider, _DEFAULT_BASE_URLS["openai"]).rstrip("/")

    def build_request_headers(
        self,
        *,
        provider: str,
        api_key: str,
        trace_id: str | None = None,
    ) -> dict[str, str]:
        """Build provider-agnostic auth, trace, and Zero Data Retention headers."""
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if provider == "anthropic":
            headers["x-api-key"] = api_key
            headers["anthropic-version"] = "2023-06-01"
        elif provider == "azure-openai":
            headers["api-key"] = api_key
        else:
            headers["Authorization"] = f"Bearer {api_key}"

        if self._config.llm_zero_data_retention:
            headers["X-Aegis-Zero-Data-Retention"] = "true"
            headers["X-No-Store"] = "true"
            if provider == "openai":
                headers["X-OpenAI-No-Store"] = "true"
            elif provider == "anthropic":
                headers["anthropic-no-store"] = "true"

        if trace_id:
            headers["X-Trace-Id"] = trace_id
        return headers

    def _record_usage(self, record: UsageRecord) -> None:
        self._usage_log.append(record)
        if self._on_usage is not None:
            self._on_usage(record)

    def get_tenant_usage_summary(self, tenant_id: str) -> dict[str, Any]:
        """Aggregate recorded token and USD spend metrics for one tenant."""
        records = [r for r in self._usage_log if r.tenant_id == tenant_id]
        return {
            "tenant_id": tenant_id,
            "call_count": len(records),
            "total_prompt_tokens": sum(r.prompt_tokens for r in records),
            "total_completion_tokens": sum(r.completion_tokens for r in records),
            "total_tokens": sum(r.total_tokens for r in records),
            "estimated_cost_usd": round(sum(r.estimated_cost_usd for r in records), 8),
        }

    async def complete(
        self,
        role: ModelRole,
        messages: Sequence[dict[str, str]],
        *,
        tenant_id: str,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        trace_id: str | None = None,
        tpm_limit: int | None = None,
        rpm_limit: int | None = None,
        require_zdr: bool = False,
    ) -> CompletionResponse:
        """Execute a pinned chat completion through the provider-agnostic HTTP transport."""
        if role in (ModelRole.EMBEDDING, ModelRole.NLI, ModelRole.RERANKER):
            raise ValueError(f"Role {role.value} cannot be invoked via complete().")
        if require_zdr and not self._config.llm_zero_data_retention:
            raise ZdrPolicyViolationError(
                "Zero Data Retention is required for this tenant, but "
                "LLM_ZERO_DATA_RETENTION is false."
            )

        model_pin = self.resolve_model(role)
        provider = self._config.llm_provider
        model_id = _strip_provider_prefix(model_pin)
        est_prompt = _estimate_tokens_from_texts([m.get("content", "") for m in messages])
        est_total = est_prompt + (max_tokens or 512)

        reservation = await self._rate_limiter.acquire(
            tenant_id,
            estimated_tokens=est_total,
            tpm_limit=tpm_limit,
            rpm_limit=rpm_limit,
        )

        try:
            headers = self.build_request_headers(
                provider=provider,
                api_key=self._config.llm_api_key,
                trace_id=trace_id,
            )
            base_url = self._base_url_for(provider)

            if provider == "anthropic":
                system_parts = [m["content"] for m in messages if m.get("role") == "system"]
                non_system = [m for m in messages if m.get("role") != "system"]
                url = f"{base_url}/messages"
                payload: dict[str, Any] = {
                    "model": model_id,
                    "messages": non_system,
                    "max_tokens": max_tokens or 1024,
                    "temperature": temperature,
                }
                if system_parts:
                    payload["system"] = "\n\n".join(system_parts)
            else:
                url = f"{base_url}/chat/completions"
                payload = {
                    "model": model_id,
                    "messages": list(messages),
                    "temperature": temperature,
                }
                if max_tokens is not None:
                    payload["max_tokens"] = max_tokens
                if self._config.llm_zero_data_retention and provider in ("openai", "azure-openai"):
                    payload["store"] = False

            started = time.perf_counter()
            response = await self._http.post(url, json=payload, headers=headers)
            latency_ms = int((time.perf_counter() - started) * 1000)
            response.raise_for_status()
            body = response.json()

            if provider == "anthropic":
                blocks = body.get("content", [])
                text = "".join(str(b.get("text") or "") for b in blocks if isinstance(b, dict))
                usage_data = body.get("usage", {})
                prompt_tokens = int(usage_data.get("input_tokens", est_prompt))
                completion_tokens = int(usage_data.get("output_tokens", 0))
                finish_reason = str(body.get("stop_reason") or "end_turn")
            else:
                choices = body.get("choices", [{}])
                first = choices[0] if choices else {}
                message = first.get("message")
                raw_content = message.get("content") if isinstance(message, dict) else None
                text = "" if raw_content is None else str(raw_content)
                usage_data = body.get("usage", {})
                prompt_tokens = int(usage_data.get("prompt_tokens", est_prompt))
                completion_tokens = int(usage_data.get("completion_tokens", 0))
                finish_reason = str(first.get("finish_reason") or "stop")
        except BaseException:
            await self._rate_limiter.release(reservation)
            raise

        total_tokens = prompt_tokens + completion_tokens
        await self._rate_limiter.reconcile_tokens(
            tenant_id,
            estimated_tokens=est_total,
            actual_tokens=total_tokens,
        )

        usage_record = UsageRecord(
            tenant_id=tenant_id,
            role=role,
            model_pin=model_pin,
            provider=provider,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            estimated_cost_usd=_estimate_cost_usd(model_pin, prompt_tokens, completion_tokens),
            latency_ms=latency_ms,
            zero_data_retention=self._config.llm_zero_data_retention,
            trace_id=trace_id,
        )
        self._record_usage(usage_record)

        raw_id_val = body.get("id")
        return CompletionResponse(
            content=text,
            model_pin=model_pin,
            provider=provider,
            usage=usage_record,
            finish_reason=finish_reason,
            raw_id=str(raw_id_val) if raw_id_val is not None else None,
        )

    async def embed(
        self,
        texts: Sequence[str],
        *,
        tenant_id: str,
        dimensions: int | None = None,
        trace_id: str | None = None,
        tpm_limit: int | None = None,
        rpm_limit: int | None = None,
        require_zdr: bool = False,
    ) -> EmbeddingResponse:
        """Generate Matryoshka-truncated embeddings using `EMBEDDING_PROVIDER` fallback."""
        if not texts:
            raise ValueError("embed() requires at least one input text.")
        if require_zdr and not self._config.llm_zero_data_retention:
            raise ZdrPolicyViolationError(
                "Zero Data Retention is required for this tenant, but "
                "LLM_ZERO_DATA_RETENTION is false."
            )

        model_pin = self.resolve_model(ModelRole.EMBEDDING)
        provider = self.effective_embedding_provider()
        api_key = self._effective_embedding_api_key()
        target_dims = dimensions or self._config.embedding_dimensions
        est_tokens = _estimate_tokens_from_texts(texts)

        reservation = await self._rate_limiter.acquire(
            tenant_id,
            estimated_tokens=est_tokens,
            tpm_limit=tpm_limit,
            rpm_limit=rpm_limit,
        )

        try:
            headers = self.build_request_headers(
                provider=provider,
                api_key=api_key,
                trace_id=trace_id,
            )
            base_url = self._base_url_for(provider)
            url = f"{base_url}/embeddings"
            payload: dict[str, Any] = {
                "model": _strip_provider_prefix(model_pin),
                "input": list(texts),
                "dimensions": target_dims,
            }

            started = time.perf_counter()
            response = await self._http.post(url, json=payload, headers=headers)
            latency_ms = int((time.perf_counter() - started) * 1000)
            response.raise_for_status()
            body = response.json()

            raw_items = sorted(body.get("data", []), key=lambda item: int(item.get("index", 0)))
            vectors: list[list[float]] = [
                [float(x) for x in item.get("embedding", [])[:target_dims]] for item in raw_items
            ]
            usage_data = body.get("usage", {})
            prompt_tokens = int(usage_data.get("prompt_tokens", est_tokens))
        except BaseException:
            await self._rate_limiter.release(reservation)
            raise

        await self._rate_limiter.reconcile_tokens(
            tenant_id,
            estimated_tokens=est_tokens,
            actual_tokens=prompt_tokens,
        )

        usage_record = UsageRecord(
            tenant_id=tenant_id,
            role=ModelRole.EMBEDDING,
            model_pin=model_pin,
            provider=provider,
            prompt_tokens=prompt_tokens,
            completion_tokens=0,
            total_tokens=prompt_tokens,
            estimated_cost_usd=_estimate_cost_usd(model_pin, prompt_tokens, 0),
            latency_ms=latency_ms,
            zero_data_retention=self._config.llm_zero_data_retention,
            trace_id=trace_id,
        )
        self._record_usage(usage_record)

        return EmbeddingResponse(
            embeddings=vectors,
            dimensions=target_dims,
            model_pin=model_pin,
            provider=provider,
            usage=usage_record,
        )

    async def aclose(self) -> None:
        """Close the underlying `httpx.AsyncClient` when owned by this gateway."""
        if self._owns_client:
            await self._http.aclose()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()
