"""ASGI middleware stubs for W3C trace_id edge binding (ADR-0011)."""

from __future__ import annotations

import re
import secrets
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

ASGIReceive = Callable[[], Awaitable[MutableMapping[str, Any]]]
ASGISend = Callable[[MutableMapping[str, Any]], Awaitable[None]]
ASGIApp = Callable[[MutableMapping[str, Any], ASGIReceive, ASGISend], Awaitable[None]]

_TRACEPARENT_RE = re.compile(
    r"^00-(?P<trace_id>[0-9a-f]{32})-(?P<parent_id>[0-9a-f]{16})-(?P<flags>[0-9a-f]{2})$"
)
_ALL_ZERO_TRACE_ID = "0" * 32
_ALL_ZERO_SPAN_ID = "0" * 16


def _mint_hex(byte_length: int) -> str:
    value = secrets.token_hex(byte_length)
    while set(value) == {"0"}:
        value = secrets.token_hex(byte_length)
    return value


def extract_or_mint_trace_id(
    traceparent_header: str | None,
    *,
    trust_traceparent: bool = False,
) -> tuple[str, str]:
    """Return a canonical W3C (trace_id, span_id) pair, ignoring untrusted headers by default."""
    span_id = _mint_hex(8)
    if trust_traceparent and traceparent_header:
        match = _TRACEPARENT_RE.match(traceparent_header.strip())
        if match is not None:
            candidate_trace = match.group("trace_id")
            candidate_parent = match.group("parent_id")
            if candidate_trace != _ALL_ZERO_TRACE_ID and candidate_parent != _ALL_ZERO_SPAN_ID:
                return candidate_trace, span_id
    return _mint_hex(16), span_id


class TraceContextMiddleware:
    """Pure ASGI middleware attaching W3C X-Trace-Id and traceparent headers."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        trust_traceparent: bool = False,
        trust_traceparent_resolver: Callable[[], bool] | None = None,
    ) -> None:
        self.app = app
        self.trust_traceparent = trust_traceparent
        self._trust_traceparent_resolver = trust_traceparent_resolver

    async def __call__(
        self,
        scope: MutableMapping[str, Any],
        receive: ASGIReceive,
        send: ASGISend,
    ) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        incoming_traceparent: str | None = None
        for raw_name, raw_value in scope.get("headers", ()):
            if raw_name.lower() == b"traceparent":
                incoming_traceparent = raw_value.decode("latin-1")
                break

        trust = (
            bool(self._trust_traceparent_resolver())
            if self._trust_traceparent_resolver is not None
            else self.trust_traceparent
        )
        trace_id, span_id = extract_or_mint_trace_id(
            incoming_traceparent,
            trust_traceparent=trust,
        )
        state = scope.setdefault("state", {})
        state["trace_id"] = trace_id
        state["span_id"] = span_id

        traceparent_out = f"00-{trace_id}-{span_id}-01".encode("ascii")
        trace_id_out = trace_id.encode("ascii")

        async def send_with_trace(message: MutableMapping[str, Any]) -> None:
            if message.get("type") == "http.response.start":
                headers = list(message.get("headers", ()))
                headers.append((b"x-trace-id", trace_id_out))
                headers.append((b"traceparent", traceparent_out))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_trace)
