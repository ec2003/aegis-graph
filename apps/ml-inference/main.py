"""FastAPI application factory for the stateless rag-ml-inference tier (ADR-0013)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any

from core.config import MlInferenceSettings
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from models import ModelRegistry
else:
    from .models import ModelRegistry


class NerRequest(BaseModel):
    """Internal Presidio NER span-detection request payload (WBS 4.2.1)."""

    text: str
    language: str = "en"


class RerankRequest(BaseModel):
    """Internal cross-encoder reranking request payload (WBS 4.2.1)."""

    query: str
    passages: list[str] = Field(default_factory=list)
    top_k: int = Field(default=10, ge=1)


class NliPair(BaseModel):
    """Premise-hypothesis pair for DeBERTa NLI entailment verification."""

    premise: str
    hypothesis: str


class NliRequest(BaseModel):
    """Internal DeBERTa NLI entailment audit request payload (WBS 4.2.1)."""

    pairs: list[NliPair] = Field(default_factory=list)


def _not_implemented_rpc(request: Request, *, endpoint: str, model_role: str) -> JSONResponse:
    return JSONResponse(
        status_code=501,
        content={
            "type": "https://errors.aegisgraph.internal/not-implemented",
            "title": "ML inference RPC not yet implemented",
            "status": 501,
            "detail": (
                f"{endpoint} ({model_role}) is scaffolded in Sprint 0 and scheduled "
                "for implementation in WBS 4.2.1."
            ),
            "instance": str(request.url.path),
            "code": "NOT_IMPLEMENTED",
            "retryable": False,
        },
        media_type="application/problem+json",
    )


def create_app(settings: MlInferenceSettings | None = None) -> FastAPI:
    """Construct the rag-ml-inference FastAPI service with fail-closed pin validation."""

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        active_settings: MlInferenceSettings | None = getattr(
            application.state, "settings", None
        )
        if active_settings is None:
            active_settings = MlInferenceSettings()
            application.state.settings = active_settings
        if getattr(application.state, "models", None) is None:
            application.state.models = ModelRegistry.from_settings(active_settings)
        yield

    application = FastAPI(
        title="AegisGraph ML Inference",
        version="1.0.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    if settings is not None:
        application.state.settings = settings
        application.state.models = ModelRegistry.from_settings(settings)

    @application.get("/internal/v1/health")
    async def internal_health(request: Request) -> dict[str, Any]:
        """Internal health endpoint reporting service status and pinned model identifiers."""
        registry: ModelRegistry | None = getattr(request.app.state, "models", None)
        return {
            "status": "ok",
            "service": "rag-ml-inference",
            "models": registry.health_summary() if registry is not None else {},
        }

    @application.post("/internal/v1/ner")
    async def internal_ner(payload: NerRequest, request: Request) -> JSONResponse:
        """Presidio NER span detection stub (WBS 4.2.1)."""
        _ = payload
        return _not_implemented_rpc(
            request, endpoint="/internal/v1/ner", model_role="PRESIDIO_SPACY_MODEL"
        )

    @application.post("/internal/v1/rerank")
    async def internal_rerank(payload: RerankRequest, request: Request) -> JSONResponse:
        """Cross-encoder passage reranker stub (WBS 4.2.1)."""
        _ = payload
        return _not_implemented_rpc(
            request, endpoint="/internal/v1/rerank", model_role="RERANKER_MODEL"
        )

    @application.post("/internal/v1/nli")
    async def internal_nli(payload: NliRequest, request: Request) -> JSONResponse:
        """DeBERTa NLI entailment audit stub (WBS 4.2.1)."""
        _ = payload
        return _not_implemented_rpc(
            request, endpoint="/internal/v1/nli", model_role="NLI_MODEL"
        )

    return application


app = create_app()
