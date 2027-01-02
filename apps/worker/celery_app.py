"""Celery application configuration with queue_heavy / queue_fast bulkheads (ADR-0002)."""

from __future__ import annotations

import os
from typing import Any

from celery import Celery
from kombu import Queue

QUEUE_HEAVY = "queue_heavy"
QUEUE_FAST = "queue_fast"

TASK_ROUTES: dict[str, dict[str, str]] = {
    "worker.tasks.ingest.*": {"queue": QUEUE_HEAVY},
    # Quarantine runs exclusively on rag-worker-ingest (quarantine-net + CLAMAV_HOST;
    # rag-worker-outbox performs zero untrusted file handling per SyRS §2.1-2.2).
    "worker.tasks.quarantine.*": {"queue": QUEUE_HEAVY},
    "worker.tasks.outbox_relay.*": {"queue": QUEUE_FAST},
    "worker.tasks.reconciler.*": {"queue": QUEUE_FAST},
    "worker.tasks.dsar_purge.*": {"queue": QUEUE_FAST},
    "worker.tasks.acl_expiry.*": {"queue": QUEUE_FAST},
    "worker.tasks.community_summary.*": {"queue": QUEUE_FAST},
}


def build_celery_config(
    *,
    broker_url: str | None = None,
    result_backend: str | None = None,
) -> dict[str, Any]:
    """Return canonical Celery settings enforcing ADR-0002 bulkheads and warm shutdown."""
    resolved_broker = broker_url or os.environ.get(
        "CELERY_BROKER_URL",
        "redis://localhost:6379/1",
    )
    resolved_backend = result_backend or os.environ.get(
        "CELERY_RESULT_BACKEND",
        "redis://localhost:6379/2",
    )
    return {
        "broker_url": resolved_broker,
        "result_backend": resolved_backend,
        "task_default_queue": QUEUE_FAST,
        "task_queues": (
            Queue(QUEUE_HEAVY, routing_key=QUEUE_HEAVY),
            Queue(QUEUE_FAST, routing_key=QUEUE_FAST),
        ),
        "task_routes": TASK_ROUTES,
        # Warm shutdown & at-least-once redelivery safety (ADR-0002, SRS NFR-04).
        "task_acks_late": True,
        "task_reject_on_worker_lost": True,
        "worker_prefetch_multiplier": 1,
        "task_serializer": "json",
        "result_serializer": "json",
        "accept_content": ["json"],
        "timezone": "UTC",
        "enable_utc": True,
    }


def create_celery_app(
    *,
    broker_url: str | None = None,
    result_backend: str | None = None,
) -> Celery:
    """Create and configure the AegisGraph Celery application."""
    application = Celery("aegis_worker")
    application.conf.update(
        build_celery_config(broker_url=broker_url, result_backend=result_backend)
    )
    return application


celery_app = create_celery_app()
