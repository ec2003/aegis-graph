"""FastAPI application factory for the lightweight rag-api service."""

from __future__ import annotations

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

    application = FastAPI(
        title="AegisGraph API",
        version="0.1.0",
        docs_url="/v1/docs",
        redoc_url=None,
        openapi_url="/v1/openapi.json",
        lifespan=lifespan,
    )
    if settings is not None:
        application.state.settings = settings

    trust_traceparent = bool(
        getattr(settings, "log_trust_traceparent", False) if settings is not None else False
    )
    application.add_middleware(
        TraceContextMiddleware,
        trust_traceparent=trust_traceparent,
    )
    application.include_router(health_router)
    return application


app = create_app()
