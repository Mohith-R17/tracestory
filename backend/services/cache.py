"""Optional disposable cache. It deliberately never defaults to the queue broker."""
import json
import logging
import os
from redis import Redis

logger = logging.getLogger(__name__)


def client():
    url = os.getenv("CACHE_REDIS_URL")
    if not url:
        return None
    return Redis.from_url(url, socket_connect_timeout=0.25, socket_timeout=0.25)


def summary_key(state):
    if not state or state.is_partial or state.analysis_revision != state.data_revision or state.summary_state != "COMPLETED":
        return None
    return f"tracestory:summary:{state.trace_id}:{state.data_revision}:{state.summary_source}:{state.updated_at.isoformat()}"


def get(key):
    if not key:
        return None
    try:
        cache = client()
        value = cache.get(key) if cache else None
        return json.loads(value) if value else None
    except Exception as exc:
        logger.warning("Cache read unavailable type=%s", type(exc).__name__)
        return None


def put(key, value):
    if not key:
        return
    try:
        cache = client()
        if cache:
            ttl = min(300, max(1, int(os.getenv("CACHE_TTL_SECONDS", "30"))))
            cache.setex(key, ttl, json.dumps(value))
    except Exception as exc:
        logger.warning("Cache write unavailable type=%s", type(exc).__name__)
