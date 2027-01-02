"""Runtime ASGI unit tests for `apps/api` and `apps/ml-inference` (Tier 1)."""

from __future__ import annotations

import json
import re
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from api.main import create_app as create_api_app
from api.middleware import TraceContextMiddleware
from api.sse import format_sse_event
from core.config import ApiSettings, MlInferenceSettings
from ml_inference.main import create_app as create_ml_app
from ml_inference.models import ModelRegistry
from pydantic import ValidationError

VALID_SHA = "a" * 64
VALID_TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"
VALID_TRACEPARENT = f"00-{VALID_TRACE_ID}-00f067aa0ba902b7-01"
ALLOWED_CHECK_STATUSES = {"ok", "degraded", "down"}


SYNTHETIC_TEST_PEM = (
    "-----BEGIN PRIVATE KEY-----\n"
    "SYNTHETIC_TEST_ONLY_ED25519_KEY_MATERIAL_NOT_A_REAL_SECRET\n"
    "-----END PRIVATE KEY-----"
)
SYNTHETIC_TEST_JWKS = (
    '{"keys":[{"kty":"OKP","crv":"Ed25519","use":"sig",'
    '"kid":"2026-12-primary","x":"SYNTHETIC_TEST_PUBLIC_KEY_MATERIAL"}]}'
)


def _prod_api_settings(**overrides: Any) -> ApiSettings:
    defaults: dict[str, Any] = {
        "environment": "production",
        "database_url": "postgresql+asyncpg://aegis_app:prod-db-secret-value@localhost:5432/aegis",
        "neo4j_password": "prod-neo4j-secret-value",
        "s3_access_key": "prod-s3-access-key",
        "s3_secret_key": "prod-s3-secret-value",
        "llm_api_key": "prod-llm-api-key-value",
        "kms_provider": "aws",
        "audit_kms_key_id": "arn:aws:kms:us-east-1:123456789012:key/audit-key",
        "jwt_local_private_key_pem": SYNTHETIC_TEST_PEM,
        "jwt_local_public_jwks_json": SYNTHETIC_TEST_JWKS,
        "auth_hmac_pepper": "super-secret-prod-pepper-value",
        "auth_cookie_secure": True,
        "cors_allowed_origins": "https://app.aegisgraph.example",
        "oidc_allowed_redirect_origins": "https://app.aegisgraph.example",
        "nli_model": f"local:deberta-v3-large-mnli-fever-anli@sha256:{VALID_SHA}",
        "reranker_model": f"local:bge-reranker-v2-m3@sha256:{VALID_SHA}",
    }
    defaults.update(overrides)
    return ApiSettings(_env_file=None, **defaults)


def _prod_ml_settings(**overrides: Any) -> MlInferenceSettings:
    defaults: dict[str, Any] = {
        "environment": "production",
        "nli_model": f"local:deberta-v3-large-mnli-fever-anli@sha256:{VALID_SHA}",
        "reranker_model": f"local:bge-reranker-v2-m3@sha256:{VALID_SHA}",
        "presidio_spacy_model": f"local:en_core_web_lg-3.8.0@sha256:{VALID_SHA}",
    }
    defaults.update(overrides)
    return MlInferenceSettings(_env_file=None, **defaults)


async def _ok_probe() -> bool:
    return True


async def _fail_probe() -> bool:
    return False


async def _raising_probe() -> bool:
    raise ConnectionError("dependency socket timed out")


@pytest.mark.asyncio
async def test_api_healthz_and_dev_readyz_conform_to_openapi_enums() -> None:
    app = create_api_app(ApiSettings(_env_file=None))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            health_resp = await client.get("/v1/healthz")
            assert health_resp.status_code == 200
            assert health_resp.json() == {"status": "ok"}
            assert re.fullmatch(r"[0-9a-f]{32}", health_resp.headers["x-trace-id"])
            assert health_resp.headers["traceparent"].startswith(
                f"00-{health_resp.headers['x-trace-id']}-"
            )

            ready_resp = await client.get("/v1/readyz")
            assert ready_resp.status_code == 200
            body = ready_resp.json()
            assert body["status"] == "ok"
            assert body["degradation_tier"] == "none"
            assert set(body["checks"].values()).issubset(ALLOWED_CHECK_STATUSES)
            assert body["checks"] == {
                "postgres": "ok",
                "redis_auth": "ok",
                "ml_inference": "ok",
                "neo4j": "ok",
                "redis_cache": "ok",
            }


@pytest.mark.asyncio
async def test_api_readyz_fails_closed_in_production_when_hard_probes_missing() -> None:
    app = create_api_app(_prod_api_settings())
    assert app.docs_url is None
    assert app.openapi_url is None

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/v1/readyz")
            assert resp.status_code == 503
            assert resp.headers["content-type"].startswith("application/problem+json")
            body = resp.json()
            assert body["code"] == "DEGRADED_SERVICE"
            assert body["status"] == 503
            assert body["retryable"] is True
            assert body["trace_id"] == resp.headers["x-trace-id"]
            assert body["checks"]["postgres"] == "down"
            assert body["checks"]["redis_auth"] == "down"
            assert body["checks"]["ml_inference"] == "down"
            assert body["checks"]["neo4j"] == "degraded"
            assert body["checks"]["redis_cache"] == "degraded"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "settings_obj",
    [
        "unset",
        None,
        SimpleNamespace(),
        SimpleNamespace(environment=""),
        SimpleNamespace(environment="   "),
        SimpleNamespace(environment="staging"),
    ],
)
async def test_api_readyz_fails_closed_when_settings_unset_or_non_dev(
    settings_obj: Any,
) -> None:
    app = create_api_app(settings=None)
    if settings_obj != "unset":
        app.state.settings = settings_obj

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/v1/readyz")
        assert resp.status_code == 503
        assert resp.headers["content-type"].startswith("application/problem+json")
        body = resp.json()
        assert body["code"] == "DEGRADED_SERVICE"
        assert body["status"] == 503
        assert body["retryable"] is True
        assert body["checks"] == {
            "postgres": "down",
            "redis_auth": "down",
            "ml_inference": "down",
            "neo4j": "degraded",
            "redis_cache": "degraded",
        }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "env_value",
    [None, "", "   ", "production", "staging", "dev", "prod"],
)
async def test_api_docs_and_openapi_disabled_when_env_unset_or_non_development(
    monkeypatch: pytest.MonkeyPatch,
    env_value: str | None,
) -> None:
    if env_value is None:
        monkeypatch.delenv("ENVIRONMENT", raising=False)
    else:
        monkeypatch.setenv("ENVIRONMENT", env_value)

    app = create_api_app(settings=None)
    assert app.docs_url is None
    assert app.openapi_url is None
    assert app.redoc_url is None

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        docs_resp = await client.get("/v1/docs")
        openapi_resp = await client.get("/v1/openapi.json")
        assert docs_resp.status_code == 404
        assert openapi_resp.status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize("env_value", ["development", " DEVELOPMENT "])
async def test_api_docs_and_openapi_enabled_only_when_explicitly_development(
    monkeypatch: pytest.MonkeyPatch,
    env_value: str,
) -> None:
    monkeypatch.setenv("ENVIRONMENT", env_value)
    app = create_api_app(settings=None)
    assert app.docs_url == "/v1/docs"
    assert app.openapi_url == "/v1/openapi.json"
    assert app.redoc_url is None

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        docs_resp = await client.get("/v1/docs")
        openapi_resp = await client.get("/v1/openapi.json")
        assert docs_resp.status_code == 200
        assert openapi_resp.status_code == 200


@pytest.mark.asyncio
async def test_api_docs_respect_explicit_settings_over_environment_var(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "development")
    staging_app = create_api_app(_prod_api_settings(environment="staging"))
    assert staging_app.docs_url is None
    assert staging_app.openapi_url is None

    monkeypatch.delenv("ENVIRONMENT", raising=False)
    dev_app = create_api_app(ApiSettings(_env_file=None, environment="development"))
    assert dev_app.docs_url == "/v1/docs"
    assert dev_app.openapi_url == "/v1/openapi.json"

    transport = httpx.ASGITransport(app=staging_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        assert (await client.get("/v1/docs")).status_code == 404
        assert (await client.get("/v1/openapi.json")).status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize("failing_hard_dep", ["postgres", "redis_auth", "ml_inference"])
@pytest.mark.parametrize("probe_fn", [_fail_probe, _raising_probe])
async def test_api_readyz_returns_503_problem_json_on_hard_dependency_failure_or_exception(
    failing_hard_dep: str,
    probe_fn: Any,
) -> None:
    app = create_api_app(_prod_api_settings())
    app.state.readiness_probes = {
        "postgres": _ok_probe,
        "redis_auth": _ok_probe,
        "ml_inference": _ok_probe,
        "neo4j": _ok_probe,
        "redis_cache": _ok_probe,
        failing_hard_dep: probe_fn,
    }
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/v1/readyz")
        assert resp.status_code == 503
        assert resp.headers["content-type"].startswith("application/problem+json")
        body = resp.json()
        assert body["code"] == "DEGRADED_SERVICE"
        assert body["checks"][failing_hard_dep] == "down"
        assert set(body["checks"].values()).issubset(ALLOWED_CHECK_STATUSES)


@pytest.mark.asyncio
@pytest.mark.parametrize("failing_soft_dep", ["neo4j", "redis_cache"])
@pytest.mark.parametrize("probe_fn", [_fail_probe, _raising_probe])
async def test_api_readyz_returns_200_degraded_bm25_on_soft_dependency_failure_or_exception(
    failing_soft_dep: str,
    probe_fn: Any,
) -> None:
    app = create_api_app(_prod_api_settings())
    app.state.readiness_probes = {
        "postgres": _ok_probe,
        "redis_auth": _ok_probe,
        "ml_inference": _ok_probe,
        "neo4j": _ok_probe,
        "redis_cache": _ok_probe,
        failing_soft_dep: probe_fn,
    }
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/v1/readyz")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "degraded"
        assert body["degradation_tier"] == "bm25"
        assert body["checks"][failing_soft_dep] == "down"
        assert set(body["checks"].values()).issubset(ALLOWED_CHECK_STATUSES)


@pytest.mark.asyncio
async def test_trace_middleware_respects_runtime_settings_loaded_in_lifespan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Module-level app = create_app() has settings=None until lifespan runs.
    monkeypatch.setenv("LOG_TRUST_TRACEPARENT", "true")
    app = create_api_app(settings=None)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            trusted = await client.get("/v1/healthz", headers={"traceparent": VALID_TRACEPARENT})
            assert trusted.headers["x-trace-id"] == VALID_TRACE_ID

            # Malformed and all-zero traceparent values must still mint a fresh trace_id.
            malformed = await client.get("/v1/healthz", headers={"traceparent": "not-valid"})
            assert malformed.headers["x-trace-id"] != VALID_TRACE_ID
            assert re.fullmatch(r"[0-9a-f]{32}", malformed.headers["x-trace-id"])

            all_zero = await client.get(
                "/v1/healthz",
                headers={"traceparent": f"00-{'0' * 32}-00f067aa0ba902b7-01"},
            )
            assert all_zero.headers["x-trace-id"] != "0" * 32


@pytest.mark.asyncio
async def test_trace_middleware_ignores_untrusted_traceparent_and_passes_non_http_scopes() -> None:
    app = create_api_app(ApiSettings(_env_file=None, log_trust_traceparent=False))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/v1/healthz", headers={"traceparent": VALID_TRACEPARENT})
        assert resp.headers["x-trace-id"] != VALID_TRACE_ID

    seen_scopes: list[str] = []

    async def inner(scope: Any, receive: Any, send: Any) -> None:
        _ = (receive, send)
        seen_scopes.append(str(scope["type"]))

    mw = TraceContextMiddleware(inner, trust_traceparent=False)

    async def dummy_receive() -> dict[str, Any]:
        return {}

    async def dummy_send(message: Any) -> None:
        _ = message

    await mw({"type": "lifespan"}, dummy_receive, dummy_send)
    assert seen_scopes == ["lifespan"]


def test_format_sse_event_enforces_positive_seq_and_error_frame_contract() -> None:
    with pytest.raises(ValueError, match=">= 1"):
        format_sse_event(turn_id="turn-1", seq=0, event="status", payload={"step": "routing"})

    with pytest.raises(ValueError, match=">= 1"):
        format_sse_event(turn_id="turn-1", seq=-5, event="status", payload={"step": "routing"})

    error_frame = format_sse_event(
        turn_id="turn-1",
        seq=2,
        event="error",
        payload={
            "type": "https://errors.aegisgraph.internal/degraded-service",
            "title": "Critical dependency unavailable",
            "status": 503,
            "detail": "NLI timeout",
            "instance": "/v1/chat/sessions/s1/query",
            "trace_id": VALID_TRACE_ID,
            "code": "DEGRADED_SERVICE",
            "retryable": True,
        },
    )
    assert error_frame.startswith("id: turn-1:2\nevent: error\ndata: ")
    data_line = error_frame.splitlines()[2].removeprefix("data: ")
    parsed = json.loads(data_line)
    assert parsed["code"] == "DEGRADED_SERVICE"
    assert "seq" not in parsed


@pytest.mark.parametrize(
    "bad_turn_id",
    [
        "",
        "   ",
        "turn-1\r\nevent: done\r\n",
        "turn-1\nevent: done",
        "turn-1\revent: done",
        "turn-1:2",
        "turn-1\x00",
        "turn 1",
    ],
)
def test_format_sse_event_rejects_empty_or_injectable_turn_id(bad_turn_id: str) -> None:
    with pytest.raises(ValueError, match="turn_id"):
        format_sse_event(turn_id=bad_turn_id, seq=1, event="status", payload={"step": "routing"})


def test_format_sse_event_accepts_uuid_turn_id() -> None:
    frame = format_sse_event(
        turn_id="99a1b2c3-0001-4000-8000-000000000099",
        seq=1,
        event="status",
        payload={"step": "router"},
    )
    assert frame.startswith("id: 99a1b2c3-0001-4000-8000-000000000099:1\nevent: status\ndata: ")


@pytest.mark.asyncio
async def test_ml_inference_health_and_rpc_stubs_with_lifespan() -> None:
    settings = _prod_ml_settings()
    app = create_ml_app(settings=settings)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            health = await client.get("/internal/v1/health")
            assert health.status_code == 200
            body = health.json()
            assert body["status"] == "ok"
            assert body["service"] == "rag-ml-inference"
            assert body["models"] == {
                "ner": {"model_id": settings.presidio_spacy_model, "loaded": False},
                "reranker": {"model_id": settings.reranker_model, "loaded": False},
                "nli": {"model_id": settings.nli_model, "loaded": False},
            }

            ner_resp = await client.post("/internal/v1/ner", json={"text": "Jane Doe"})
            assert ner_resp.status_code == 501
            assert ner_resp.headers["content-type"].startswith("application/problem+json")

            rerank_resp = await client.post(
                "/internal/v1/rerank",
                json={"query": "SLA cap", "passages": ["Cap is $40,000"]},
            )
            assert rerank_resp.status_code == 501

            nli_resp = await client.post(
                "/internal/v1/nli",
                json={"pairs": [{"premise": "Cap is $40k", "hypothesis": "Cap is $40k"}]},
            )
            assert nli_resp.status_code == 501


@pytest.mark.asyncio
async def test_ml_inference_lifespan_fails_closed_on_placeholder_digest_in_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    app = create_ml_app(settings=None)
    with pytest.raises(ValidationError, match="REPLACE_WITH_DIGEST"):
        async with app.router.lifespan_context(app):
            pass

    registry = ModelRegistry.from_settings(
        MlInferenceSettings(_env_file=None, environment="development")
    )
    summary = registry.health_summary()
    assert set(summary.keys()) == {"ner", "reranker", "nli"}
    assert all(entry["loaded"] is False for entry in summary.values())


@pytest.mark.asyncio
async def test_ml_inference_create_app_builds_model_registry_once_when_settings_passed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[MlInferenceSettings] = []
    original_from_settings = ModelRegistry.from_settings

    def tracking_from_settings(cfg: MlInferenceSettings) -> ModelRegistry:
        calls.append(cfg)
        return original_from_settings(cfg)

    monkeypatch.setattr(
        ModelRegistry,
        "from_settings",
        classmethod(lambda cls, cfg: tracking_from_settings(cfg)),
    )

    settings = _prod_ml_settings()
    app = create_ml_app(settings=settings)
    assert len(calls) == 1
    initial_registry = app.state.models

    async with app.router.lifespan_context(app):
        assert len(calls) == 1
        assert app.state.models is initial_registry
