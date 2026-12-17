"""Background job service: two-phase dispatch, querying, and cooperative cancellation."""

import logging
import math
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import sync_session_scope
from app.core.exceptions import (
    BadRequestError,
    ConflictError,
    NotFoundError,
    ServiceUnavailableError,
)
from app.modules.jobs.dispatch import (
    CeleryTaskDispatcher,
    TaskDispatcher,
    resolve_job_route,
)
from app.modules.jobs.models import TERMINAL_JOB_STATUSES, BackgroundJob
from app.modules.jobs.repository import AsyncJobRepository, SyncJobRepository
from app.modules.jobs.schemas import (
    BackgroundJobDetail,
    BackgroundJobSummary,
    CancelJobResponse,
    PaginatedJobsResponse,
)

logger = logging.getLogger(__name__)


class BackgroundJobService:
    """Async service managing background job lifecycle from FastAPI requests."""

    def __init__(
        self,
        session: AsyncSession,
        dispatcher: TaskDispatcher | None = None,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self._session = session
        self._repo = AsyncJobRepository(session)
        self._dispatcher = dispatcher or CeleryTaskDispatcher()
        self._now_fn = now_fn or (lambda: datetime.now(UTC))

    async def list_jobs(
        self,
        *,
        page: int,
        page_size: int,
        status: str | None = None,
        job_type: str | None = None,
    ) -> PaginatedJobsResponse:
        """Return paginated background job summaries."""
        jobs, total = await self._repo.list_jobs(
            page=page,
            page_size=page_size,
            status=status,
            job_type=job_type,
        )
        total_pages = math.ceil(total / page_size) if total > 0 else 0
        return PaginatedJobsResponse(
            items=[BackgroundJobSummary.model_validate(job) for job in jobs],
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    async def get_job(self, job_id: UUID) -> BackgroundJobDetail:
        """Return full background job detail or raise NotFoundError."""
        job = await self._repo.get_by_id(job_id)
        if job is None:
            raise NotFoundError(
                f"Background job {job_id} not found.",
                code="JOB_NOT_FOUND",
                details={"job_id": str(job_id)},
            )
        return BackgroundJobDetail.model_validate(job)

    async def request_cancel(self, job_id: UUID) -> CancelJobResponse:
        """Cancel a pending job immediately or request cooperative cancellation on running."""
        now = self._now_fn()
        job = await self._repo.get_by_id(job_id)
        if job is None:
            raise NotFoundError(
                f"Background job {job_id} not found.",
                code="JOB_NOT_FOUND",
                details={"job_id": str(job_id)},
            )

        if job.status in TERMINAL_JOB_STATUSES:
            raise ConflictError(
                f"Background job {job_id} is already in terminal state '{job.status}'.",
                code="JOB_ALREADY_TERMINAL",
                details={"job_id": str(job_id), "status": job.status},
            )

        updated = await self._repo.cancel_if_pending(job_id, now=now)
        if updated is not None:
            await self._session.commit()
            return CancelJobResponse(
                job_id=updated.id,
                cancel_requested=updated.cancel_requested,
                status=updated.status,
            )

        updated = await self._repo.flag_cancel_if_running(job_id, now=now)
        if updated is not None:
            await self._session.commit()
            return CancelJobResponse(
                job_id=updated.id,
                cancel_requested=updated.cancel_requested,
                status=updated.status,
            )

        # Re-read in case worker transitioned job to terminal concurrently.
        latest = await self._repo.get_by_id(job_id)
        if latest is None:
            raise NotFoundError(
                f"Background job {job_id} not found.",
                code="JOB_NOT_FOUND",
                details={"job_id": str(job_id)},
            )
        raise ConflictError(
            f"Background job {job_id} is already in terminal state '{latest.status}'.",
            code="JOB_ALREADY_TERMINAL",
            details={"job_id": str(job_id), "status": latest.status},
        )

    async def create_and_dispatch_job(
        self,
        *,
        job_type: str,
        parameters: dict[str, Any] | None = None,
        total_items: int = 0,
        current_stage: str | None = "queued",
    ) -> BackgroundJob:
        """Execute two-phase DB-first job persistence followed by Celery broker dispatch."""
        try:
            route = resolve_job_route(job_type)
        except ValueError as exc:
            raise BadRequestError(str(exc), code="INVALID_JOB_TYPE") from exc

        job_id = uuid.uuid4()
        celery_task_id = str(uuid.uuid4())

        # Transaction 1: Commit durable DB row with dispatched_at=NULL before contacting Redis.
        job = await self._repo.create_pending_job(
            job_id=job_id,
            celery_task_id=celery_task_id,
            job_type=job_type,
            total_items=total_items,
            current_stage=current_stage,
            parameters=parameters or {},
        )
        await self._session.commit()

        # Step 2: Dispatch to Celery broker using pre-assigned celery_task_id.
        try:
            self._dispatcher.send_task(
                route.task_name,
                args=[str(job_id)],
                task_id=celery_task_id,
                queue=route.queue,
            )
        except Exception as exc:
            logger.error(
                "Broker dispatch failed after DB commit; Beat sweep will recover job.",
                extra={"job_id": str(job_id), "job_type": job_type, "error": str(exc)},
            )
            raise ServiceUnavailableError(
                "Failed to dispatch background job to queue.",
                code="JOB_DISPATCH_FAILED",
                details={"job_id": str(job_id)},
            ) from exc

        # Transaction 2: Finalize dispatched_at timestamp cleanly.
        updated = await self._repo.mark_dispatched(job_id, dispatched_at=self._now_fn())
        await self._session.commit()
        return updated or job


def create_and_dispatch_sync_job(
    session_factory: sessionmaker[Session],
    *,
    job_type: str,
    parameters: dict[str, Any] | None = None,
    total_items: int = 0,
    current_stage: str | None = "queued",
    dispatcher: TaskDispatcher | None = None,
    now_fn: Callable[[], datetime] | None = None,
) -> BackgroundJob:
    """Synchronous two-phase job dispatch helper for internal scripts and verification."""
    route = resolve_job_route(job_type)
    active_dispatcher = dispatcher or CeleryTaskDispatcher()
    clock = now_fn or (lambda: datetime.now(UTC))

    job_id = uuid.uuid4()
    celery_task_id = str(uuid.uuid4())

    with sync_session_scope(session_factory) as session:
        repo = SyncJobRepository(session)
        job = repo.create_pending_job(
            job_id=job_id,
            celery_task_id=celery_task_id,
            job_type=job_type,
            total_items=total_items,
            current_stage=current_stage,
            parameters=parameters or {},
        )
        session.commit()

    active_dispatcher.send_task(
        route.task_name,
        args=[str(job_id)],
        task_id=celery_task_id,
        queue=route.queue,
    )

    with sync_session_scope(session_factory) as session:
        repo = SyncJobRepository(session)
        updated = repo.mark_dispatched(job_id, dispatched_at=clock())
        session.commit()
        return updated or job
