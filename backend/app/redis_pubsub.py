"""Redis Pub/Sub helpers for progress events (used by API SSE and Celery worker)."""

import json
import uuid
from typing import Any

import redis

from app.config import settings


def job_channel(job_id: uuid.UUID) -> str:
    return f"job:{job_id}"


def get_sync_redis() -> redis.Redis:
    return redis.from_url(settings.redis_url, decode_responses=True)


def publish_progress(
    job_id: uuid.UUID,
    document_id: uuid.UUID,
    event: str,
    progress_percent: int,
    message: str | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    payload = {
        "event": event,
        "job_id": str(job_id),
        "document_id": str(document_id),
        "progress_percent": progress_percent,
        "message": message,
        "detail": detail,
    }
    r = get_sync_redis()
    r.publish(job_channel(job_id), json.dumps(payload))
