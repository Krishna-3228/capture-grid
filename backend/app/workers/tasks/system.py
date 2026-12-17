"""Phase 1 system tasks: health_ping verification and undispatched job recovery."""

import logging
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.database import build_sync_engine_and_session_factory, sync_session_scope
from app.modules.jobs.dispatch import JOB_TASK_ROUTES, CeleryTaskDispatcher, TaskDispatcher
from app.modules.jobs.repository import SyncJobRepository
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

_sync_engine: Engine | None = None
_sync_session_factory: sessionmaker[Session] | None = None


def init_worker_session_factory(sync_database_url: str) -> sessionmaker[Session]:
    """Initialize process-local sync SQLAlchemy engine and session factory for Celery."""
    global _sync_engine, _sync_session_factory
    if _sync_engine is not None:
        _sync_engine.dispose()
    _sync_engine, _sync_session_factory = build_sync_engine_and_session_factory(
        sync_database_url
    )
    return _sync_session_factory


def get_worker_session_factory() -> sessionmaker[Session]:
    """Return initialized sync session factory or create one lazily from Settings."""
    global _sync_session_factory
    if _sync_session_factory is None:
        return init_worker_session_factory(get_settings().SYNC_DATABASE_URL)
    return _sync_session_factory


def execute_health_ping_job(
    session_factory: sessionmaker[Session],
    *,
    job_id: UUID,
    clock: Callable[[], datetime] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Atomically claim and run a system_health_ping background job with cancellation."""
    now = clock or (lambda: datetime.now(UTC))

    with sync_session_scope(session_factory) as session:
        repo = SyncJobRepository(session)
        claimed = repo.claim_pending_job(job_id, now=now(), initial_stage="claiming")
        if claimed is None:
            logger.info(
                "Skipping duplicate or non-pending health_ping task.",
                extra={"job_id": str(job_id)},
            )
            return {"status": "skipped", "job_id": str(job_id)}

        params = claimed.parameters or {}
        steps = max(1, min(int(params.get("steps", 3)), 20))
        step_delay = max(0.0, min(float(params.get("step_delay_seconds", 0.05)), 5.0))
        repo.update_progress(
            job_id,
            now=now(),
            processed_items=0,
            succeeded_items=0,
            failed_items=0,
            total_items=steps,
            current_stage="executing",
        )
        session.commit()

    try:
        for step in range(1, steps + 1):
            with sync_session_scope(session_factory) as session:
                repo = SyncJobRepository(session)
                if repo.is_cancel_requested(job_id):
                    repo.mark_cancelled(job_id, now=now())
                    session.commit()
                    return {
                        "status": "cancelled",
                        "job_id": str(job_id),
                        "processed_items": step - 1,
                    }

            if step_delay > 0:
                sleep_fn(step_delay)

            with sync_session_scope(session_factory) as session:
                repo = SyncJobRepository(session)
                repo.update_progress(
                    job_id,
                    now=now(),
                    processed_items=step,
                    succeeded_items=step,
                    failed_items=0,
                    current_stage=f"step_{step}_of_{steps}",
                )
                session.commit()

        with sync_session_scope(session_factory) as session:
            repo = SyncJobRepository(session)
            if repo.is_cancel_requested(job_id):
                repo.mark_cancelled(job_id, now=now())
                session.commit()
                return {
                    "status": "cancelled",
                    "job_id": str(job_id),
                    "processed_items": steps,
                }
            repo.mark_completed(job_id, now=now(), current_stage="completed")
            session.commit()

        return {"status": "completed", "job_id": str(job_id), "processed_items": steps}
    except Exception as exc:
        logger.exception("health_ping job failed.", extra={"job_id": str(job_id)})
        with sync_session_scope(session_factory) as session:
            SyncJobRepository(session).mark_failed(
                job_id,
                now=now(),
                error_summary=str(exc) or exc.__class__.__name__,
            )
            session.commit()
        raise


def recover_undispatched_jobs(
    session_factory: sessionmaker[Session],
    *,
    dispatcher: TaskDispatcher | None = None,
    lease_seconds: int = 30,
    clock: Callable[[], datetime] | None = None,
) -> dict[str, int]:
    """Re-dispatch pending jobs whose dispatched_at remained NULL past the lease."""
    now = clock or (lambda: datetime.now(UTC))
    active_dispatcher = dispatcher or CeleryTaskDispatcher()
    cutoff = now() - timedelta(seconds=lease_seconds)

    with sync_session_scope(session_factory) as session:
        repo = SyncJobRepository(session)
        candidates = repo.find_undispatched_pending_jobs(created_before=cutoff)

    recovered = 0
    for candidate in candidates:
        route = JOB_TASK_ROUTES.get(candidate.job_type)
        if route is None:
            logger.warning(
                "Skipping undispatched job with unregistered job_type.",
                extra={"job_id": str(candidate.id), "job_type": candidate.job_type},
            )
            continue

        task_id = candidate.celery_task_id or str(uuid.uuid4())
        try:
            active_dispatcher.send_task(
                route.task_name,
                args=[str(candidate.id)],
                task_id=task_id,
                queue=route.queue,
            )
        except Exception as exc:
            logger.error(
                "Recovery sweep failed dispatching job.",
                extra={"job_id": str(candidate.id), "error": str(exc)},
            )
            continue

        with sync_session_scope(session_factory) as session:
            SyncJobRepository(session).mark_dispatched(
                candidate.id,
                dispatched_at=now(),
                celery_task_id=task_id,
            )
            session.commit()
        recovered += 1

    return {"scanned": len(candidates), "recovered": recovered}


@celery_app.task(name="system.health_ping")
def health_ping_task(job_id: str) -> dict[str, Any]:
    """Celery task entrypoint executing system_health_ping against PostgreSQL."""
    return execute_health_ping_job(
        get_worker_session_factory(),
        job_id=UUID(job_id),
    )


@celery_app.task(name="system.recover_undispatched_jobs")
def recover_undispatched_jobs_task() -> dict[str, int]:
    """Periodic Celery Beat task recovering pending undispatched background jobs."""
    settings = get_settings()
    return recover_undispatched_jobs(
        get_worker_session_factory(),
        lease_seconds=settings.IDEMPOTENCY_DISPATCH_LEASE_SECONDS,
    )
