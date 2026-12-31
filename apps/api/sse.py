"""Server-Sent Events (SSE) frame serializer matching API Documentation §5.4."""

from __future__ import annotations

import json
from typing import Any

SSE_EVENT_TYPES: frozenset[str] = frozenset(
    {"status", "evidence_trace", "answer", "done", "error", "ping"}
)


def format_sse_event(
    *,
    turn_id: str,
    seq: int,
    event: str,
    payload: dict[str, Any],
) -> str:
    """Serialize a single SSE frame with monotonic id `{turn_id}:{seq}`."""
    if not turn_id or any(ch.isspace() or ch in ":\x00" for ch in turn_id):
        msg = "SSE turn_id must be a non-empty identifier without whitespace, CR/LF, NUL, or ':'"
        raise ValueError(msg)
    if event not in SSE_EVENT_TYPES:
        msg = f"Unsupported SSE event type: {event!r}"
        raise ValueError(msg)
    if seq < 1:
        msg = f"SSE sequence number must be >= 1, got {seq}"
        raise ValueError(msg)

    frame_body = dict(payload) if event == "error" else {"seq": seq, **payload}
    serialized = json.dumps(frame_body, separators=(",", ":"), ensure_ascii=False)
    return f"id: {turn_id}:{seq}\nevent: {event}\ndata: {serialized}\n\n"
