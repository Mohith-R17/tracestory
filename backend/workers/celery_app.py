import os
from celery import Celery
from backend import database  # load environment before broker settings
from backend.config import TASK_TIME_LIMIT, VISIBILITY_TIMEOUT, MAX_ATTEMPTS

celery_app = Celery("tracestory", broker=os.getenv("CELERY_BROKER_URL", os.getenv("REDIS_URL", "redis://localhost:6379/0")),
                    backend=os.getenv("CELERY_RESULT_BACKEND") or None,
                    include=["backend.workers.ingestion_tasks", "backend.workers.explanation_tasks"])
celery_app.conf.update(
    task_serializer="json", result_serializer="json", accept_content=["json"],
    task_acks_late=True, task_reject_on_worker_lost=True, worker_prefetch_multiplier=1,
    task_soft_time_limit=max(1, TASK_TIME_LIMIT - 10), task_time_limit=TASK_TIME_LIMIT,
    broker_transport_options={"visibility_timeout": VISIBILITY_TIMEOUT, "socket_timeout": 5, "socket_connect_timeout": 5},
    result_backend_transport_options={"visibility_timeout": VISIBILITY_TIMEOUT},
    visibility_timeout=VISIBILITY_TIMEOUT, task_ignore_result=True,
    task_publish_retry=False, broker_connection_retry_on_startup=True,
    task_annotations={"*": {"max_retries": MAX_ATTEMPTS}},
    task_routes={"tracestory.ingestion": {"queue": "ingestion"}, "tracestory.explanation": {"queue": "enrichment"}},
)
