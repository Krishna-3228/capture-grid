"""Unit tests for Celery configuration, two-phase dispatch, atomic claiming, and recovery."""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import update
from sqlalchemy.dialects import postgresql

from app.core.exceptions import ConflictError, ServiceUnavailableError
from app.modules.jobs.models import TERMINAL_JOB_STATUSES, BackgroundJob, JobStatus
from app.modules.jobs.repository import AsyncJobRepository, SyncJobRepository
from app.modules.jobs.service import BackgroundJobService
from app.workers.celery_app import create_celery_app
from app.workers.tasks.system import execute_health_ping_job, recover_undispatched_jobs
from tests.conftest import make_test_settings


class _RecordingDispatcher:
    def __init__(self, *, should_fail: bool = False, events: list[str] | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.should_fail = should_fail
        self.events = events if events is not None else []

    def send_task(
        self,
        name: str,
        *,
        args: Any,
        task_id: str,
        queue: str,
    ) -> str:
        self.events.append("send_task")
        if self.should_fail:
            raise ConnectionError("Redis broker unreachable")
        self.calls.append(
            {
                "name": name,
                "args": list(args),
                "task_id": task_id,
                "queue": queue,
            }
        )
        return task_id


class _InMemoryJobStore:
    """Thread/test store enforcing the same atomic claim and terminal immutability rules."""

    def __init__(self) -> None:
        self.jobs: dict[UUID, BackgroundJob] = {}
        self.events: list[str] = []

    def add(self, job: BackgroundJob) -> BackgroundJob:
        self.jobs[job.id] = job
        return job


class _FakeAsyncSession:
    def __init__(self, events: list[str]) -> None:
        self.events = events
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1
        self.events.append(f"commit_{self.commits}")


class _FakeSyncSession:
    def commit(self) -> None:
        return None

    def rollback(self) -> None:
        return None

    def close(self) -> None:
        return None


def test_celery_app_registers_approved_queues_beat_and_tasks() -> None:
    app = create_celery_app(make_test_settings())
    queue_names = {queue.name for queue in app.conf.task_queues}

    assert queue_names == {"default", "discovery", "enrichment", "outreach"}
    assert app.conf.task_default_queue == "default"
    assert app.conf.task_acks_late is True
    assert app.conf.worker_prefetch_multiplier == 1

    beat = app.conf.beat_schedule["recover-undispatched-jobs-every-60s"]
    assert beat["task"] == "system.recover_undispatched_jobs"
    assert beat["schedule"] == 60.0
    assert beat["options"] == {"queue": "default"}

    assert "system.health_ping" in app.tasks
    assert "system.recover_undispatched_jobs" in app.tasks


def test_postgresql_atomic_claim_and_terminal_immutability_sql() -> None:
    pg = postgresql.dialect()  # type: ignore[no-untyped-call]

    claim_stmt = (
        update(BackgroundJob)
        .where(
            BackgroundJob.id == uuid.uuid4(),
            BackgroundJob.status == JobStatus.PENDING.value,
        )
        .values(status=JobStatus.RUNNING.value)
        .returning(BackgroundJob)
    )
    claim_sql = str(claim_stmt.compile(dialect=pg))
    assert "UPDATE background_jobs" in claim_sql
    assert "background_jobs.status = %(status_1)s" in claim_sql
    assert "RETURNING background_jobs.id" in claim_sql

    progress_stmt = (
        update(BackgroundJob)
        .where(
            BackgroundJob.id == uuid.uuid4(),
            BackgroundJob.status.notin_(TERMINAL_JOB_STATUSES),
        )
        .values(processed_items=1)
    )
    progress_sql = str(progress_stmt.compile(dialect=pg))
    assert "background_jobs.status NOT IN" in progress_sql


async def test_two_phase_dispatch_commits_db_before_broker_and_recovers_on_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = _InMemoryJobStore()
    fake_session = _FakeAsyncSession(store.events)

    class _FakeAsyncRepo:
        def __init__(self, _session: Any) -> None:
            pass

        async def create_pending_job(self, **kwargs: Any) -> BackgroundJob:
            now = datetime.now(UTC)
            job = BackgroundJob(
                id=kwargs["job_id"],
                celery_task_id=kwargs["celery_task_id"],
                dispatched_at=None,
                job_type=kwargs["job_type"],
                status=JobStatus.PENDING.value,
                total_items=kwargs["total_items"],
                processed_items=0,
                succeeded_items=0,
                failed_items=0,
                retry_count=0,
                current_stage=kwargs["current_stage"],
                parameters=kwargs["parameters"],
                error_details=[],
                cancel_requested=False,
                created_at=now,
                updated_at=now,
            )
            store.events.append("db_create")
            return store.add(job)

        async def mark_dispatched(
            self, job_id: UUID, *, dispatched_at: datetime
        ) -> BackgroundJob:
            job = store.jobs[job_id]
            job.dispatched_at = dispatched_at
            job.updated_at = dispatched_at
            store.events.append("db_mark_dispatched")
            return job

    monkeypatch.setattr("app.modules.jobs.service.AsyncJobRepository", _FakeAsyncRepo)

    # Happy path: Commit 1 precedes send_task, followed by mark_dispatched + Commit 2
    dispatcher = _RecordingDispatcher(events=store.events)
    service = BackgroundJobService(fake_session, dispatcher=dispatcher)  # type: ignore[arg-type]
    job = await service.create_and_dispatch_job(
        job_type="system_health_ping",
        parameters={"steps": 3},
        total_items=3,
    )

    assert store.events == ["db_create", "commit_1", "send_task", "db_mark_dispatched", "commit_2"]
    assert job.dispatched_at is not None
    assert len(dispatcher.calls) == 1
    assert dispatcher.calls[0]["name"] == "system.health_ping"
    assert dispatcher.calls[0]["queue"] == "default"
    assert dispatcher.calls[0]["task_id"] == job.celery_task_id

    # Broker outage case: DB row remains committed with dispatched_at=None
    fail_store = _InMemoryJobStore()
    fail_session = _FakeAsyncSession(fail_store.events)
    monkeypatch.setattr(
        "app.modules.jobs.service.AsyncJobRepository",
        lambda _s: _FakeRepoProxy(fail_store),
    )
    failing_dispatcher = _RecordingDispatcher(should_fail=True, events=fail_store.events)
    failing_service = BackgroundJobService(fail_session, dispatcher=failing_dispatcher)  # type: ignore[arg-type]

    with pytest.raises(ServiceUnavailableError) as exc_info:
        await failing_service.create_and_dispatch_job(job_type="system_health_ping")
    assert exc_info.value.code == "JOB_DISPATCH_FAILED"
    assert len(fail_store.jobs) == 1
    persisted = next(iter(fail_store.jobs.values()))
    assert persisted.status == JobStatus.PENDING.value
    assert persisted.dispatched_at is None


class _FakeRepoProxy:
    def __init__(self, store: _InMemoryJobStore) -> None:
        self._store = store

    async def create_pending_job(self, **kwargs: Any) -> BackgroundJob:
        now = datetime.now(UTC)
        job = BackgroundJob(
            id=kwargs["job_id"],
            celery_task_id=kwargs["celery_task_id"],
            dispatched_at=None,
            job_type=kwargs["job_type"],
            status=JobStatus.PENDING.value,
            total_items=kwargs["total_items"],
            processed_items=0,
            succeeded_items=0,
            failed_items=0,
            retry_count=0,
            current_stage=kwargs["current_stage"],
            parameters=kwargs["parameters"],
            error_details=[],
            cancel_requested=False,
            created_at=now,
            updated_at=now,
        )
        return self._store.add(job)

    async def mark_dispatched(
        self, job_id: UUID, *, dispatched_at: datetime
    ) -> BackgroundJob:
        job = self._store.jobs[job_id]
        job.dispatched_at = dispatched_at
        return job


def _make_sync_repo_factory(
    store: _InMemoryJobStore,
    *,
    cancel_after_step: int | None = None,
) -> type[SyncJobRepository]:
    step_updates = {"count": 0}

    class _FakeSyncRepo:
        def __init__(self, _session: Any) -> None:
            pass

        def claim_pending_job(
            self, job_id: UUID, *, now: datetime, initial_stage: str = "running"
        ) -> BackgroundJob | None:
            job = store.jobs.get(job_id)
            if job is None or job.status != JobStatus.PENDING.value:
                return None
            job.status = JobStatus.RUNNING.value
            job.started_at = job.started_at or now
            job.dispatched_at = job.dispatched_at or now
            job.current_stage = initial_stage
            job.updated_at = now
            return job

        def is_cancel_requested(self, job_id: UUID) -> bool:
            return bool(store.jobs[job_id].cancel_requested)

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
            job = store.jobs.get(job_id)
            if job is None or job.status in TERMINAL_JOB_STATUSES:
                return None
            job.processed_items = processed_items
            job.succeeded_items = succeeded_items
            job.failed_items = failed_items
            if total_items is not None:
                job.total_items = total_items
            if current_stage is not None:
                job.current_stage = current_stage
            job.updated_at = now
            if processed_items > 0:
                step_updates["count"] += 1
                if cancel_after_step is not None and step_updates["count"] == cancel_after_step:
                    job.cancel_requested = True
            return job

        def mark_completed(
            self, job_id: UUID, *, now: datetime, current_stage: str = "completed"
        ) -> BackgroundJob | None:
            job = store.jobs.get(job_id)
            if job is None or job.status in TERMINAL_JOB_STATUSES:
                return None
            job.status = JobStatus.COMPLETED.value
            job.current_stage = current_stage
            job.completed_at = now
            job.updated_at = now
            return job

        def mark_cancelled(
            self, job_id: UUID, *, now: datetime, current_stage: str = "cancelled"
        ) -> BackgroundJob | None:
            job = store.jobs.get(job_id)
            if job is None or job.status in TERMINAL_JOB_STATUSES:
                return None
            job.status = JobStatus.CANCELLED.value
            job.cancel_requested = True
            job.current_stage = current_stage
            job.completed_at = now
            job.updated_at = now
            return job

        def mark_failed(
            self,
            job_id: UUID,
            *,
            now: datetime,
            error_summary: str,
            current_stage: str = "failed",
        ) -> BackgroundJob | None:
            job = store.jobs.get(job_id)
            if job is None or job.status in TERMINAL_JOB_STATUSES:
                return None
            job.status = JobStatus.FAILED.value
            job.error_summary = error_summary
            job.current_stage = current_stage
            job.completed_at = now
            job.updated_at = now
            return job

        def find_undispatched_pending_jobs(
            self, *, created_before: datetime, limit: int = 100
        ) -> list[BackgroundJob]:
            return [
                job
                for job in store.jobs.values()
                if job.status == JobStatus.PENDING.value
                and job.dispatched_at is None
                and job.created_at < created_before
            ][:limit]

        def mark_dispatched(
            self,
            job_id: UUID,
            *,
            dispatched_at: datetime,
            celery_task_id: str | None = None,
        ) -> BackgroundJob | None:
            job = store.jobs.get(job_id)
            if job is None or job.dispatched_at is not None:
                return None
            job.dispatched_at = dispatched_at
            if celery_task_id is not None:
                job.celery_task_id = celery_task_id
            return job

    return _FakeSyncRepo  # type: ignore[return-value]


@contextmanager
def _fake_sync_scope(_factory: Any) -> Iterator[_FakeSyncSession]:
    yield _FakeSyncSession()


def test_health_ping_claims_once_skips_duplicates_and_honors_cancellation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = _InMemoryJobStore()
    now = datetime.now(UTC)
    job_id = uuid.uuid4()
    store.add(
        BackgroundJob(
            id=job_id,
            celery_task_id="task-123",
            dispatched_at=now,
            job_type="system_health_ping",
            status=JobStatus.PENDING.value,
            total_items=0,
            processed_items=0,
            succeeded_items=0,
            failed_items=0,
            retry_count=0,
            current_stage="queued",
            parameters={"steps": 3, "step_delay_seconds": 0.0},
            error_details=[],
            cancel_requested=False,
            created_at=now,
            updated_at=now,
        )
    )

    monkeypatch.setattr("app.workers.tasks.system.sync_session_scope", _fake_sync_scope)
    monkeypatch.setattr(
        "app.workers.tasks.system.SyncJobRepository",
        _make_sync_repo_factory(store),
    )

    # First delivery runs and completes
    result = execute_health_ping_job(None, job_id=job_id, sleep_fn=lambda _: None)  # type: ignore[arg-type]
    assert result == {"status": "completed", "job_id": str(job_id), "processed_items": 3}
    assert store.jobs[job_id].status == JobStatus.COMPLETED.value
    assert store.jobs[job_id].processed_items == 3

    # Duplicate delivery on same job_id is skipped without mutation
    duplicate = execute_health_ping_job(None, job_id=job_id, sleep_fn=lambda _: None)  # type: ignore[arg-type]
    assert duplicate == {"status": "skipped", "job_id": str(job_id)}
    assert store.jobs[job_id].status == JobStatus.COMPLETED.value

    # Cooperative cancellation halts between steps cleanly
    cancel_id = uuid.uuid4()
    store.add(
        BackgroundJob(
            id=cancel_id,
            celery_task_id="task-cancel",
            dispatched_at=now,
            job_type="system_health_ping",
            status=JobStatus.PENDING.value,
            total_items=0,
            processed_items=0,
            succeeded_items=0,
            failed_items=0,
            retry_count=0,
            current_stage="queued",
            parameters={"steps": 5, "step_delay_seconds": 0.0},
            error_details=[],
            cancel_requested=False,
            created_at=now,
            updated_at=now,
        )
    )
    monkeypatch.setattr(
        "app.workers.tasks.system.SyncJobRepository",
        _make_sync_repo_factory(store, cancel_after_step=2),
    )
    cancelled = execute_health_ping_job(None, job_id=cancel_id, sleep_fn=lambda _: None)  # type: ignore[arg-type]
    assert cancelled == {"status": "cancelled", "job_id": str(cancel_id), "processed_items": 2}
    assert store.jobs[cancel_id].status == JobStatus.CANCELLED.value
    assert store.jobs[cancel_id].completed_at is not None


def test_recovery_sweep_redispatches_stale_undispatched_jobs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = _InMemoryJobStore()
    now = datetime.now(UTC)

    stale_id = uuid.uuid4()
    fresh_id = uuid.uuid4()
    store.add(
        BackgroundJob(
            id=stale_id,
            celery_task_id="preassigned-stale-id",
            dispatched_at=None,
            job_type="system_health_ping",
            status=JobStatus.PENDING.value,
            total_items=3,
            processed_items=0,
            succeeded_items=0,
            failed_items=0,
            retry_count=0,
            current_stage="queued",
            parameters={"steps": 3},
            error_details=[],
            cancel_requested=False,
            created_at=now - timedelta(seconds=90),
            updated_at=now - timedelta(seconds=90),
        )
    )
    store.add(
        BackgroundJob(
            id=fresh_id,
            celery_task_id="preassigned-fresh-id",
            dispatched_at=None,
            job_type="system_health_ping",
            status=JobStatus.PENDING.value,
            total_items=3,
            processed_items=0,
            succeeded_items=0,
            failed_items=0,
            retry_count=0,
            current_stage="queued",
            parameters={"steps": 3},
            error_details=[],
            cancel_requested=False,
            created_at=now - timedelta(seconds=5),
            updated_at=now - timedelta(seconds=5),
        )
    )

    monkeypatch.setattr("app.workers.tasks.system.sync_session_scope", _fake_sync_scope)
    monkeypatch.setattr(
        "app.workers.tasks.system.SyncJobRepository",
        _make_sync_repo_factory(store),
    )
    dispatcher = _RecordingDispatcher()

    summary = recover_undispatched_jobs(
        None,  # type: ignore[arg-type]
        dispatcher=dispatcher,
        lease_seconds=30,
        clock=lambda: now,
    )

    assert summary == {"scanned": 1, "recovered": 1}
    assert len(dispatcher.calls) == 1
    assert dispatcher.calls[0]["task_id"] == "preassigned-stale-id"
    assert dispatcher.calls[0]["args"] == [str(stale_id)]
    assert store.jobs[stale_id].dispatched_at == now
    assert store.jobs[fresh_id].dispatched_at is None


async def test_request_cancel_raises_conflict_for_terminal_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    completed_job = BackgroundJob(
        id=uuid.uuid4(),
        celery_task_id="done-1",
        dispatched_at=datetime.now(UTC),
        job_type="system_health_ping",
        status=JobStatus.COMPLETED.value,
        total_items=1,
        processed_items=1,
        succeeded_items=1,
        failed_items=0,
        retry_count=0,
        current_stage="completed",
        parameters={},
        error_details=[],
        cancel_requested=False,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )

    class _CompletedOnlyRepo:
        def __init__(self, _session: Any) -> None:
            pass

        async def get_by_id(self, job_id: UUID) -> BackgroundJob | None:
            return completed_job if job_id == completed_job.id else None

    monkeypatch.setattr("app.modules.jobs.service.AsyncJobRepository", _CompletedOnlyRepo)
    service = BackgroundJobService(_FakeAsyncSession([]))  # type: ignore[arg-type]

    with pytest.raises(ConflictError) as exc_info:
        await service.request_cancel(completed_job.id)
    assert exc_info.value.code == "JOB_ALREADY_TERMINAL"
    assert AsyncJobRepository is not None
