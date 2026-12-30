"""FastAPI application factory for the lightweight rag-api service."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from core.config import ApiSettings
from fastapi import FastAPI

from .middleware import TraceContextMiddleware
from .routers.health import router as health_router


def create_app(settings: ApiSettings | None = None) -> FastAPI:
    """Construct the rag-api FastAPI instance with fail-closed startup config validation."""

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        if getattr(application.state, "settings", None) is None:
            application.state.settings = ApiSettings()
        yield

    active_env = (
        settings.environment
        if settings is not None
        else os.environ.get("ENVIRONMENT", "development").strip().lower()
    )
    expose_docs = active_env == "development"

    application = FastAPI(
        title="AegisGraph API",
        version="1.0.0",
        docs_url="/v1/docs" if expose_docs else None,
        redoc_url=None,
        openapi_url="/v1/openapi.json" if expose_docs else None,
        lifespan=lifespan,
    )
    if settings is not None:
        application.state.settings = settings

    def _resolve_trust_traceparent() -> bool:
        loaded = getattr(application.state, "settings", None)
        return bool(getattr(loaded, "log_trust_traceparent", False))

    application.add_middleware(
        TraceContextMiddleware,
        trust_traceparent_resolver=_resolve_trust_traceparent,
    )
    application.include_router(health_router)
    return application


app = create_app()
