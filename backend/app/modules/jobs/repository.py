"""Async (FastAPI) and sync (Celery) repositories for background_jobs."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.modules.jobs.models import TERMINAL_JOB_STATUSES, BackgroundJob, JobStatus


class AsyncJobRepository:
    """PostgreSQL async repository used by API routes and async services."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, job_id: UUID) -> BackgroundJob | None:
        """Fetch a single BackgroundJob by primary key."""
        stmt = select(BackgroundJob).where(BackgroundJob.id == job_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_jobs(
        self,
        *,
        page: int,
        page_size: int,
        status: str | None = None,
        job_type: str | None = None,
    ) -> tuple[list[BackgroundJob], int]:
        """List paginated background jobs ordered newest-first."""
        base_filters = []
        if status is not None:
            base_filters.append(BackgroundJob.status == status)
        if job_type is not None:
            base_filters.append(BackgroundJob.job_type == job_type)

        count_stmt = select(func.count(BackgroundJob.id)).where(*base_filters)
        total = int((await self._session.execute(count_stmt)).scalar_one())

        offset = (page - 1) * page_size
        items_stmt = (
            select(BackgroundJob)
            .where(*base_filters)
            .order_by(BackgroundJob.created_at.desc(), BackgroundJob.id.desc())
            .offset(offset)
            .limit(page_size)
        )
        items = list((await self._session.execute(items_stmt)).scalars().all())
        return items, total

    async def create_pending_job(
        self,
        *,
        job_id: UUID,
        celery_task_id: str,
        job_type: str,
        total_items: int,
        current_stage: str | None,
        parameters: dict[str, Any],
    ) -> BackgroundJob:
        """Persist a new pending undispatched BackgroundJob row."""
        job = BackgroundJob(
            id=job_id,
            celery_task_id=celery_task_id,
            dispatched_at=None,
            job_type=job_type,
            status=JobStatus.PENDING.value,
            total_items=total_items,
            current_stage=current_stage,
            parameters=parameters,
        )
        self._session.add(job)
        await self._session.flush()
        return job

    async def mark_dispatched(
        self,
        job_id: UUID,
        *,
        dispatched_at: datetime,
    ) -> BackgroundJob | None:
        """Record confirmed broker dispatch timestamp without modifying terminal rows."""
        stmt = (
            update(BackgroundJob)
            .where(
                BackgroundJob.id == job_id,
                BackgroundJob.dispatched_at.is_(None),
            )
            .values(dispatched_at=dispatched_at, updated_at=dispatched_at)
            .returning(BackgroundJob)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def cancel_if_pending(
        self,
        job_id: UUID,
        *,
        now: datetime,
    ) -> BackgroundJob | None:
        """Atomically transition a pending job straight to cancelled."""
        stmt = (
            update(BackgroundJob)
            .where(
                BackgroundJob.id == job_id,
                BackgroundJob.status == JobStatus.PENDING.value,
            )
            .values(
                status=JobStatus.CANCELLED.value,
                cancel_requested=True,
                current_stage="cancelled",
                completed_at=func.coalesce(BackgroundJob.completed_at, now),
                updated_at=now,
            )
            .returning(BackgroundJob)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def flag_cancel_if_running(
        self,
        job_id: UUID,
        *,
        now: datetime,
    ) -> BackgroundJob | None:
        """Set cooperative cancel_requested flag on a currently running job."""
        stmt = (
            update(BackgroundJob)
            .where(
                BackgroundJob.id == job_id,
                BackgroundJob.status == JobStatus.RUNNING.value,
            )
            .values(cancel_requested=True, updated_at=now)
            .returning(BackgroundJob)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()


class SyncJobRepository:
    """Synchronous PostgreSQL repository used by Celery workers and recovery sweep."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_id(self, job_id: UUID) -> BackgroundJob | None:
        """Fetch a single BackgroundJob by primary key."""
        stmt = select(BackgroundJob).where(BackgroundJob.id == job_id)
        return self._session.execute(stmt).scalar_one_or_none()

    def create_pending_job(
        self,
        *,
        job_id: UUID,
        celery_task_id: str,
        job_type: str,
        total_items: int,
        current_stage: str | None,
        parameters: dict[str, Any],
    ) -> BackgroundJob:
        """Persist a new pending undispatched BackgroundJob row."""
        job = BackgroundJob(
            id=job_id,
            celery_task_id=celery_task_id,
            dispatched_at=None,
            job_type=job_type,
            status=JobStatus.PENDING.value,
            total_items=total_items,
            current_stage=current_stage,
            parameters=parameters,
        )
        self._session.add(job)
        self._session.flush()
        return job

    def mark_dispatched(
        self,
        job_id: UUID,
        *,
        dispatched_at: datetime,
        celery_task_id: str | None = None,
    ) -> BackgroundJob | None:
        """Record broker dispatch timestamp (and celery_task_id if missing)."""
        values: dict[str, Any] = {
            "dispatched_at": dispatched_at,
            "updated_at": dispatched_at,
        }
        if celery_task_id is not None:
            values["celery_task_id"] = celery_task_id
        stmt = (
            update(BackgroundJob)
            .where(
                BackgroundJob.id == job_id,
                BackgroundJob.dispatched_at.is_(None),
            )
            .values(**values)
            .returning(BackgroundJob)
        )
        return self._session.execute(stmt).scalar_one_or_none()

    def claim_pending_job(
        self,
        job_id: UUID,
        *,
        now: datetime,
        initial_stage: str = "running",
    ) -> BackgroundJob | None:
        """Atomically claim a pending job for execution (pending -> running).

        Returns None when the job is missing, already running, or already terminal,
        preventing duplicate execution even if Celery delivers a task twice.
        """
        stmt = (
            update(BackgroundJob)
            .where(
                BackgroundJob.id == job_id,
                BackgroundJob.status == JobStatus.PENDING.value,
            )
            .values(
                status=JobStatus.RUNNING.value,
                started_at=func.coalesce(BackgroundJob.started_at, now),
                dispatched_at=func.coalesce(BackgroundJob.dispatched_at, now),
                current_stage=initial_stage,
                updated_at=now,
            )
            .returning(BackgroundJob)
        )
        return self._session.execute(stmt).scalar_one_or_none()

    def is_cancel_requested(self, job_id: UUID) -> bool:
        """Check whether an operator has requested cancellation for this job."""
        stmt = select(BackgroundJob.cancel_requested).where(BackgroundJob.id == job_id)
        return bool(self._session.execute(stmt).scalar_one_or_none())

    def update_progress(
        self,
        job_id: UUID,
        *,
        now: datetime,
        processed_items: int,
        succeeded_items: int,
        failed_items: int = 0,
        total_items: int | None = None,
        current_stage: str | None = None,
    ) -> BackgroundJob | None:
        """Update counters on a non-terminal running job (terminal states are immutable)."""
        values: dict[str, Any] = {
            "processed_items": processed_items,
            "succeeded_items": succeeded_items,
            "failed_items": failed_items,
            "updated_at": now,
        }
        if total_items is not None:
            values["total_items"] = total_items
        if current_stage is not None:
            values["current_stage"] = current_stage

        stmt = (
            update(BackgroundJob)
            .where(
                BackgroundJob.id == job_id,
                BackgroundJob.status.notin_(TERMINAL_JOB_STATUSES),
            )
            .values(**values)
            .returning(BackgroundJob)
        )
        return self._session.execute(stmt).scalar_one_or_none()

    def mark_completed(
        self,
        job_id: UUID,
        *,
        now: datetime,
        current_stage: str = "completed",
        error_summary: str | None = None,
    ) -> BackgroundJob | None:
        """Transition a non-terminal job to completed."""
        values: dict[str, Any] = {
            "status": JobStatus.COMPLETED.value,
            "current_stage": current_stage,
            "completed_at": now,
            "updated_at": now,
        }
        if error_summary is not None:
            values["error_summary"] = error_summary

        stmt = (
            update(BackgroundJob)
            .where(
                BackgroundJob.id == job_id,
                BackgroundJob.status.notin_(TERMINAL_JOB_STATUSES),
            )
            .values(**values)
            .returning(BackgroundJob)
        )
        return self._session.execute(stmt).scalar_one_or_none()

    def mark_cancelled(
        self,
        job_id: UUID,
        *,
        now: datetime,
        current_stage: str = "cancelled",
    ) -> BackgroundJob | None:
        """Transition a non-terminal job to cancelled."""
        stmt = (
            update(BackgroundJob)
            .where(
                BackgroundJob.id == job_id,
                BackgroundJob.status.notin_(TERMINAL_JOB_STATUSES),
            )
            .values(
                status=JobStatus.CANCELLED.value,
                cancel_requested=True,
                current_stage=current_stage,
                completed_at=now,
                updated_at=now,
            )
            .returning(BackgroundJob)
        )
        return self._session.execute(stmt).scalar_one_or_none()

    def mark_failed(
        self,
        job_id: UUID,
        *,
        now: datetime,
        error_summary: str,
        current_stage: str = "failed",
    ) -> BackgroundJob | None:
        """Transition a non-terminal job to failed."""
        stmt = (
            update(BackgroundJob)
            .where(
                BackgroundJob.id == job_id,
                BackgroundJob.status.notin_(TERMINAL_JOB_STATUSES),
            )
            .values(
                status=JobStatus.FAILED.value,
                current_stage=current_stage,
                error_summary=error_summary,
                completed_at=now,
                updated_at=now,
            )
            .returning(BackgroundJob)
        )
        return self._session.execute(stmt).scalar_one_or_none()

    def find_undispatched_pending_jobs(
        self,
        *,
        created_before: datetime,
        limit: int = 100,
    ) -> list[BackgroundJob]:
        """Find pending jobs whose broker dispatch was never finalized past the lease."""
        stmt = (
            select(BackgroundJob)
            .where(
                BackgroundJob.status == JobStatus.PENDING.value,
                BackgroundJob.dispatched_at.is_(None),
                BackgroundJob.created_at < created_before,
            )
            .order_by(BackgroundJob.created_at.asc())
            .limit(limit)
        )
        return list(self._session.execute(stmt).scalars().all())
