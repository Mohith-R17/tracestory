"""Run as a separate process: python -m backend.messaging.dispatcher."""
from datetime import timedelta
import logging
import signal
import threading
from uuid import uuid4
from sqlalchemy import update
from backend.config import OUTBOX_LEASE_SECONDS, OUTBOX_POLL_SECONDS
from backend.database import SessionLocal
from backend.models import OutboxEvent
from backend.messaging.outbox import utcnow
from backend.workers.reconciliation import backoff, reconcile

logger = logging.getLogger(__name__)


def publish(event):
    from backend.workers.celery_app import celery_app
    celery_app.send_task("tracestory." + event.event_type, args=[event.event_id], task_id=event.event_id,
                         queue="ingestion" if event.event_type == "ingestion" else "enrichment")


def dispatch_once(factory=SessionLocal, publisher=publish, limit=100):
    sent = 0
    with factory() as db:
        ids = [x[0] for x in db.query(OutboxEvent.event_id).filter(OutboxEvent.status == "PENDING",
            OutboxEvent.processed_at.is_(None), OutboxEvent.next_attempt_at <= utcnow()).order_by(OutboxEvent.next_attempt_at).limit(limit)]
    for event_id in ids:
        token, now = str(uuid4()), utcnow()
        with factory() as db:
            claimed = db.execute(update(OutboxEvent).where(OutboxEvent.event_id == event_id,
                OutboxEvent.status == "PENDING", OutboxEvent.next_attempt_at <= now,
                OutboxEvent.processed_at.is_(None)).values(status="CLAIMED", claim_token=token,
                claimed_until=now + timedelta(seconds=OUTBOX_LEASE_SECONDS), attempts=OutboxEvent.attempts + 1)
                .returning(OutboxEvent.event_id)).scalar_one_or_none()
            db.commit()
            if not claimed:
                continue
            event = db.get(OutboxEvent, event_id)
            db.expunge(event)
        try:
            publisher(event)
        except Exception as exc:
            # Do not include broker exception messages/URLs in logs or database errors.
            logger.warning("Outbox publication failed event=%s type=%s", event_id, type(exc).__name__)
            with factory() as db:
                # The token fences the entire failure transition. Publication/queue waiting
                # never uses the execution failure budget, even during a prolonged outage.
                db.execute(update(OutboxEvent).where(OutboxEvent.event_id == event_id,
                    OutboxEvent.claim_token == token, OutboxEvent.status == "CLAIMED",
                    OutboxEvent.processed_at.is_(None), OutboxEvent.execution_token.is_(None)).values(
                    status="PENDING", claim_token=None, claimed_until=None,
                    next_attempt_at=utcnow() + timedelta(seconds=backoff(event.attempts)),
                    last_error=type(exc).__name__))
                db.commit()
        else:
            with factory() as db:
                db.execute(update(OutboxEvent).where(OutboxEvent.event_id == event_id,
                    OutboxEvent.claim_token == token, OutboxEvent.status == "CLAIMED").values(
                    status="DELIVERED", delivered_at=utcnow(), claim_token=None, claimed_until=None))
                db.commit()
            sent += 1
    return sent


def main():
    logging.basicConfig(level=logging.INFO)
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    while not stop.is_set():
        try:
            reconcile()
            dispatch_once()
        except Exception as exc:
            logger.error("Dispatcher cycle failed type=%s", type(exc).__name__)
        stop.wait(OUTBOX_POLL_SECONDS)


if __name__ == "__main__":
    main()
