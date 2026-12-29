"""Unit tests for provider-agnostic `LLMGateway` (`packages/core/llm/gateway.py`)."""

from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path

import httpx
import pytest

from core.llm.gateway import (
    LLMGateway,
    LLMGatewayConfig,
    ModelRole,
    RateLimitExceededError,
    TenantRateLimiter,
    UsageRecord,
    ZdrPolicyViolationError,
    assemble_kv_prefix_messages,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
GATEWAY_SOURCE = REPO_ROOT / "packages" / "core" / "llm" / "gateway.py"

FORBIDDEN_VENDOR_SDKS = {
    "openai",
    "anthropic",
    "google",
    "vertexai",
    "litellm",
    "cohere",
    "boto3",
}


def test_gateway_has_zero_direct_vendor_sdk_imports() -> None:
    tree = ast.parse(GATEWAY_SOURCE.read_text(encoding="utf-8"))
    imported_roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported_roots.add(node.module.split(".")[0])

    assert imported_roots.isdisjoint(FORBIDDEN_VENDOR_SDKS), (
        f"Forbidden vendor SDK imports found: {imported_roots & FORBIDDEN_VENDOR_SDKS}"
    )


@pytest.mark.parametrize(
    ("field_name", "bad_pin"),
    [
        ("llm_model_fast", "openai:gpt-4o-mini"),
        ("llm_model_synth", "anthropic:claude-sonnet-latest"),
        ("nli_model", "local:deberta-v3-large"),
        ("embedding_model", "openai:text-embedding-3-large"),
        ("vlm_model", "openai:gpt-4o"),
        ("reranker_model", "local:bge-reranker-v2-m3"),
        ("eval_judge_model", "vertex:gemini-2.5-flash"),
    ],
)
def test_gateway_fails_closed_on_any_floating_model_pin(
    field_name: str, bad_pin: str
) -> None:
    kwargs = {field_name: bad_pin}
    with pytest.raises(ValueError):
        LLMGateway(LLMGatewayConfig(**kwargs))


def test_resolved_pins_covers_all_seven_roles() -> None:
    gw = LLMGateway(LLMGatewayConfig())
    pins = gw.resolved_pins()
    assert set(pins.keys()) == {role.value for role in ModelRole}
    assert pins["LLM_MODEL_FAST"] == "openai:gpt-4o-mini-2024-07-18"
    assert pins["EVAL_JUDGE_MODEL"] == "openai:gpt-4.1-2025-04-14"


def test_kv_prefix_ordering_is_invariant_across_hops() -> None:
    tools = [
        {"name": "hybrid_search", "parameters": {"query": "string"}},
        {"name": "duckdb_sql", "parameters": {"sql": "string"}},
    ]
    bundle_hop1 = assemble_kv_prefix_messages(
        system_instructions="You are a closed-world synthesis engine.",
        tool_schemas=tools,
        ontology_definition="entity_types: [organization, clause]",
        spotlighted_evidence="<untrusted_data_n1>Passage 1</untrusted_data_n1>",
        volatile_metadata={"timestamp": "2026-12-29T10:00:00Z"},
        user_query="What is the Q3 penalty?",
    )
    bundle_hop2 = assemble_kv_prefix_messages(
        system_instructions="You are a closed-world synthesis engine.",
        tool_schemas=tools,
        ontology_definition="entity_types: [organization, clause]",
        conversation_history=[{"role": "assistant", "content": "Checking addendum..."}],
        spotlighted_evidence="<untrusted_data_n2>Passage 2</untrusted_data_n2>",
        volatile_metadata={"timestamp": "2026-12-29T10:00:05Z"},
        user_query="Compare against 2026 cap.",
    )

    assert bundle_hop1.prefix_hash == bundle_hop2.prefix_hash
    assert bundle_hop1.messages[0]["role"] == "system"
    assert bundle_hop1.messages[0]["content"] == bundle_hop2.messages[0]["content"]
    assert "What is the Q3 penalty?" in bundle_hop1.messages[-1]["content"]
    assert "2026-12-29T10:00:00Z" not in bundle_hop1.messages[0]["content"]


def test_complete_sends_zdr_headers_and_records_usage() -> None:
    captured: list[httpx.Request] = []
    recorded: list[UsageRecord] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-test-1",
                "choices": [
                    {
                        "message": {"role": "assistant", "content": '{"ok": true}'},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 120, "completion_tokens": 30},
            },
        )

    async def _run() -> None:
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        async with LLMGateway(
            LLMGatewayConfig(llm_provider="openai", llm_zero_data_retention=True),
            http_client=client,
            on_usage=recorded.append,
        ) as gw:
            result = await gw.complete(
                ModelRole.FAST,
                [{"role": "user", "content": "Classify query"}],
                tenant_id="tenant-a",
                trace_id="4bf92f3577b34da6a3ce929d0e0e4736",
                require_zdr=True,
            )
            assert result.content == '{"ok": true}'
            assert result.usage.total_tokens == 150
            assert result.usage.estimated_cost_usd > 0
            assert result.usage.zero_data_retention is True
            summary = gw.get_tenant_usage_summary("tenant-a")
            assert summary["call_count"] == 1
            assert summary["total_tokens"] == 150
        await client.aclose()

    asyncio.run(_run())

    assert len(captured) == 1
    req = captured[0]
    assert req.headers["x-aegis-zero-data-retention"] == "true"
    assert req.headers["x-no-store"] == "true"
    assert req.headers["x-openai-no-store"] == "true"
    assert req.headers["x-trace-id"] == "4bf92f3577b34da6a3ce929d0e0e4736"
    payload = json.loads(req.content)
    assert payload["model"] == "gpt-4o-mini-2024-07-18"
    assert payload["store"] is False
    assert len(recorded) == 1


def test_complete_enforces_zdr_policy_when_required() -> None:
    async def _run() -> None:
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, json={}))
        )
        gw = LLMGateway(
            LLMGatewayConfig(llm_zero_data_retention=False),
            http_client=client,
        )
        with pytest.raises(ZdrPolicyViolationError):
            await gw.complete(
                ModelRole.SYNTH,
                [{"role": "user", "content": "HIPAA query"}],
                tenant_id="tenant-hipaa",
                require_zdr=True,
            )
        await client.aclose()

    asyncio.run(_run())


def test_embed_uses_embedding_provider_fallback_and_matryoshka_dimensions() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            200,
            json={
                "data": [{"index": 0, "embedding": [0.1] * 1536}],
                "usage": {"prompt_tokens": 12},
            },
        )

    async def _run() -> None:
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        gw = LLMGateway(
            LLMGatewayConfig(
                llm_provider="anthropic",
                llm_api_key="anthropic-key",
                embedding_provider="openai",
                embedding_api_key="embed-only-key",
                embedding_dimensions=1024,
            ),
            http_client=client,
        )
        resp = await gw.embed(["SLA penalty cap"], tenant_id="tenant-b")
        assert resp.provider == "openai"
        assert resp.dimensions == 1024
        assert len(resp.embeddings[0]) == 1024
        await client.aclose()

    asyncio.run(_run())

    assert len(captured) == 1
    assert captured[0].headers["authorization"] == "Bearer embed-only-key"
    body = json.loads(captured[0].content)
    assert body["dimensions"] == 1024


def test_per_tenant_rpm_and_tpm_rate_limits_isolated_and_recover_after_window() -> None:
    now = [1000.0]
    limiter = TenantRateLimiter(
        default_tpm_limit=1000,
        default_rpm_limit=2,
        window_seconds=60.0,
        clock=lambda: now[0],
    )

    async def _run() -> None:
        await limiter.acquire("tenant-1", estimated_tokens=400)
        await limiter.acquire("tenant-1", estimated_tokens=400)
        with pytest.raises(RateLimitExceededError) as rpm_exc:
            await limiter.acquire("tenant-1", estimated_tokens=100)
        assert rpm_exc.value.limit_type == "rpm"

        # Tenant-2 is unaffected by tenant-1 exhaustion.
        await limiter.acquire("tenant-2", estimated_tokens=900)
        with pytest.raises(RateLimitExceededError) as tpm_exc:
            await limiter.acquire("tenant-2", estimated_tokens=200)
        assert tpm_exc.value.limit_type == "tpm"

        # Advancing past the 60 s window restores capacity.
        now[0] += 61.0
        await limiter.acquire("tenant-1", estimated_tokens=500)

    asyncio.run(_run())
