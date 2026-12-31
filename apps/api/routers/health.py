"""Liveness (/v1/healthz) and readiness (/v1/readyz) probes per API Documentation §5.4."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

router = APIRouter(tags=["health"])

ProbeFn = Callable[[], Awaitable[bool]]

HARD_DEPENDENCIES: tuple[str, ...] = ("postgres", "redis_auth", "ml_inference")
SOFT_DEPENDENCIES: tuple[str, ...] = ("neo4j", "redis_cache")


async def _run_probe(probe: ProbeFn) -> bool:
    """Execute a dependency readiness probe, converting any driver/network failure into False."""
    try:
        return bool(await probe())
    except Exception:  # noqa: BLE001 - readiness probes must never raise HTTP 500
        return False


@router.get("/v1/healthz")
async def healthz() -> dict[str, str]:
    """Liveness probe — never calls any datastore or external dependency."""
    return {"status": "ok"}


@router.get("/v1/readyz")
async def readyz(request: Request) -> JSONResponse:
    """Readiness probe enforcing fail-closed vs. degraded dependency semantics.

    Returns 503 DEGRADED_SERVICE (RFC 9457) only when a hard fail-closed dependency
    (postgres, redis_auth, ml_inference) is unhealthy or unconfigured outside development.
    When only soft dependencies (neo4j, redis_cache) are unhealthy, returns 200 OK with
    status="degraded" and degradation_tier="bm25" so Kubernetes keeps pods routable.
    Check values strictly conform to openapi.yaml ReadyzResponse.checks (`ok | degraded | down`).
    """
    probes: dict[str, ProbeFn] = getattr(request.app.state, "readiness_probes", None) or {}
    settings: Any = getattr(request.app.state, "settings", None)
    raw_env: Any = getattr(settings, "environment", None)
    environment: str = (
        str(raw_env).strip().lower() if raw_env is not None else ""
    ) or "production"

    checks: dict[str, str] = {}
    hard_failed: list[str] = []
    soft_failed: list[str] = []

    for dep in HARD_DEPENDENCIES:
        probe = probes.get(dep)
        if probe is None:
            if environment == "development":
                checks[dep] = "ok"
            else:
                checks[dep] = "down"
                hard_failed.append(dep)
            continue
        ok = await _run_probe(probe)
        checks[dep] = "ok" if ok else "down"
        if not ok:
            hard_failed.append(dep)

    for dep in SOFT_DEPENDENCIES:
        probe = probes.get(dep)
        if probe is None:
            if environment == "development":
                checks[dep] = "ok"
            else:
                checks[dep] = "degraded"
                soft_failed.append(dep)
            continue
        ok = await _run_probe(probe)
        checks[dep] = "ok" if ok else "down"
        if not ok:
            soft_failed.append(dep)

    if hard_failed:
        trace_id: str = getattr(request.state, "trace_id", "0" * 32)
        problem: dict[str, Any] = {
            "type": "https://errors.aegisgraph.internal/degraded-service",
            "title": "Critical dependency unavailable",
            "status": 503,
            "detail": f"Unhealthy fail-closed dependencies: {', '.join(hard_failed)}.",
            "instance": str(request.url.path),
            "trace_id": trace_id,
            "code": "DEGRADED_SERVICE",
            "retryable": True,
            "checks": checks,
        }
        return JSONResponse(
            status_code=503,
            content=problem,
            media_type="application/problem+json",
        )

    if soft_failed:
        return JSONResponse(
            status_code=200,
            content={
                "status": "degraded",
                "degradation_tier": "bm25",
                "checks": checks,
            },
        )

    return JSONResponse(
        status_code=200,
        content={
            "status": "ok",
            "degradation_tier": "none",
            "checks": checks,
        },
    )
