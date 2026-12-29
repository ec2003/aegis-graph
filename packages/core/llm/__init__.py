"""Provider-agnostic LLM & embedding gateway (`core.llm`)."""

from core.llm.gateway import (
    CompletionResponse,
    EmbeddingResponse,
    KvPrefixBundle,
    LLMGateway,
    LLMGatewayConfig,
    LLMGatewayError,
    ModelRole,
    RateLimitExceededError,
    TenantRateLimiter,
    UsageRecord,
    ZdrPolicyViolationError,
    assemble_kv_prefix_messages,
)

__all__ = [
    "CompletionResponse",
    "EmbeddingResponse",
    "KvPrefixBundle",
    "LLMGateway",
    "LLMGatewayConfig",
    "LLMGatewayError",
    "ModelRole",
    "RateLimitExceededError",
    "TenantRateLimiter",
    "UsageRecord",
    "ZdrPolicyViolationError",
    "assemble_kv_prefix_messages",
]
