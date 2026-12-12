"""Non-secret operational configuration shared by API and workers."""
import os
from dotenv import load_dotenv

load_dotenv()


def integer(name, default, minimum=1):
    return max(minimum, int(os.getenv(name, default)))


MAX_BATCH_SPANS = integer("MAX_BATCH_SPANS", 1000)
MAX_PAYLOAD_BYTES = integer("MAX_PAYLOAD_BYTES", 2_000_000)
MAX_ATTRIBUTE_BYTES = integer("MAX_ATTRIBUTE_BYTES", 16_000)
MAX_SPAN_DURATION_MS = integer("MAX_SPAN_DURATION_MS", 86_400_000)
MAX_TRACE_DURATION_MS = integer("MAX_TRACE_DURATION_MS", 86_400_000_000)
ASSEMBLY_IDLE_SECONDS = integer("TRACE_ASSEMBLY_IDLE_SECONDS", 5, 0)
ASSEMBLY_MAX_SECONDS = integer("TRACE_ASSEMBLY_MAX_SECONDS", 60)
OUTBOX_LEASE_SECONDS = max(integer("OUTBOX_LEASE_SECONDS", 180), integer("TASK_TIME_LIMIT", 120) + 30)
OUTBOX_POLL_SECONDS = integer("OUTBOX_POLL_SECONDS", 2)
MAX_ATTEMPTS = integer("PROCESSING_MAX_ATTEMPTS", 5)
RETRY_MAX_SECONDS = integer("RETRY_MAX_SECONDS", 300)
TASK_TIME_LIMIT = integer("TASK_TIME_LIMIT", 120)
VISIBILITY_TIMEOUT = max(integer("REDIS_VISIBILITY_TIMEOUT", 600), TASK_TIME_LIMIT + 60)
GROQ_MODEL = os.getenv("GROQ_MODEL", "groq/compound-mini")
PROMPT_MAX_CHARS = integer("PROMPT_MAX_CHARS", 12000)
