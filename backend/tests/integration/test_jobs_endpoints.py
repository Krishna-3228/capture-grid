"""Integration tests for /api/v1/jobs endpoints (list, detail, cancel, auth, UUID 422)."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.core.security import hash_password
from app.main import create_app
from app.modules.jobs.models import TERMINAL_JOB_STATUSES, BackgroundJob, JobStatus
from app.modules.jobs.router import get_job_service
from app.modules.jobs.service import BackgroundJobService
from tests.conftest import make_test_settings


class _FakeAsyncRedis:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    async def exists(self, key: str) -> int:
        return 1 if key in self.store else 0

    async def setex(self, key: str, _ttl: int, value: str) -> bool:
        self.store[key] = value
        return True


class _FakeJobsSession:
    def __init__(self) -> None:
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1


class _InMemoryAsyncRepo:
    def __init__(self, jobs: dict[UUID, BackgroundJob]) -> None:
        self._jobs = jobs

    async def get_by_id(self, job_id: UUID) -> BackgroundJob | None:
        return self._jobs.get(job_id)

    async def list_jobs(
        self,
        *,
        page: int,
        page_size: int,
        status: str | None = None,
        job_type: str | None = None,
    ) -> tuple[list[BackgroundJob], int]:
        filtered = [
            job
            for job in self._jobs.values()
            if (status is None or job.status == status)
            and (job_type is None or job.job_type == job_type)
        ]
        filtered.sort(key=lambda j: (j.created_at, j.id), reverse=True)
        start = (page - 1) * page_size
        return filtered[start : start + page_size], len(filtered)

    async def cancel_if_pending(
        self, job_id: UUID, *, now: datetime
    ) -> BackgroundJob | None:
        job = self._jobs.get(job_id)
        if job is None or job.status != JobStatus.PENDING.value:
            return None
        job.status = JobStatus.CANCELLED.value
        job.cancel_requested = True
        job.current_stage = "cancelled"
        job.completed_at = now
        job.updated_at = now
        return job

    async def flag_cancel_if_running(
        self, job_id: UUID, *, now: datetime
    ) -> BackgroundJob | None:
        job = self._jobs.get(job_id)
        if job is None or job.status != JobStatus.RUNNING.value:
            return None
        job.cancel_requested = True
        job.updated_at = now
        return job


def _make_job(
    *,
    status: JobStatus,
    offset_seconds: int = 0,
    job_type: str = "system_health_ping",
) -> BackgroundJob:
    ts = datetime.now(UTC) - timedelta(seconds=offset_seconds)
    completed_at = ts if status.value in TERMINAL_JOB_STATUSES else None
    return BackgroundJob(
        id=uuid.uuid4(),
        celery_task_id=f"celery-{uuid.uuid4().hex[:8]}",
        dispatched_at=ts,
        job_type=job_type,
        status=status.value,
        total_items=3,
        processed_items=3 if status == JobStatus.COMPLETED else 1,
        succeeded_items=3 if status == JobStatus.COMPLETED else 1,
        failed_items=0,
        retry_count=0,
        current_stage=status.value,
        parameters={"steps": 3},
        error_summary=None,
        error_details=[],
        cancel_requested=status == JobStatus.CANCELLED,
        started_at=ts if status != JobStatus.PENDING else None,
        completed_at=completed_at,
        created_at=ts,
        updated_at=ts,
    )


def _setup_app_with_jobs(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[Any, dict[UUID, BackgroundJob]]:
    pending_job = _make_job(status=JobStatus.PENDING, offset_seconds=10)
    running_job = _make_job(status=JobStatus.RUNNING, offset_seconds=20)
    completed_job = _make_job(status=JobStatus.COMPLETED, offset_seconds=30)
    jobs = {
        pending_job.id: pending_job,
        running_job.id: running_job,
        completed_job.id: completed_job,
    }

    monkeypatch.setattr(
        "app.modules.jobs.service.AsyncJobRepository",
        lambda _session: _InMemoryAsyncRepo(jobs),
    )

    settings = make_test_settings(
        APP_ENV="development",
        AUTH_MODE="single_user",
        ADMIN_USERNAME="operator",
        ADMIN_PASSWORD_HASH=hash_password("operator-pass"),
    )
    app = create_app(settings_override=settings)
    app.dependency_overrides[get_job_service] = lambda: BackgroundJobService(_FakeJobsSession())  # type: ignore[arg-type]
    return app, jobs


def test_jobs_endpoints_require_auth_and_support_pagination_filtering_and_uuid_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, jobs = _setup_app_with_jobs(monkeypatch)
    fake_redis = _FakeAsyncRedis()

    with TestClient(app) as client:
        app.state.redis = fake_redis

        # Unauthenticated request rejected
        unauth = client.get("/api/v1/jobs")
        assert unauth.status_code == 401

        login = client.post(
            "/api/v1/auth/login",
            json={"username": "operator", "password": "operator-pass"},
        )
        assert login.status_code == 200

        # List with pagination
        page1 = client.get("/api/v1/jobs?page=1&page_size=2")
        assert page1.status_code == 200
        body = page1.json()
        assert body["total"] == 3
        assert body["page"] == 1
        assert body["page_size"] == 2
        assert body["total_pages"] == 2
        assert len(body["items"]) == 2

        # Filter by status
        only_running = client.get("/api/v1/jobs?status=running")
        assert only_running.status_code == 200
        assert only_running.json()["total"] == 1
        assert only_running.json()["items"][0]["status"] == "running"

        # Malformed UUID returns 422
        invalid_uuid = client.get("/api/v1/jobs/not-a-uuid")
        assert invalid_uuid.status_code == 422
        assert invalid_uuid.json()["error"]["code"] == "VALIDATION_ERROR"

        # Unknown UUID returns 404
        missing_id = uuid.uuid4()
        not_found = client.get(f"/api/v1/jobs/{missing_id}")
        assert not_found.status_code == 404
        assert not_found.json()["error"]["code"] == "JOB_NOT_FOUND"

        # Valid UUID returns detail
        target = next(iter(jobs.values()))
        detail = client.get(f"/api/v1/jobs/{target.id}")
        assert detail.status_code == 200
        assert detail.json()["id"] == str(target.id)
        assert detail.json()["parameters"] == {"steps": 3}


def test_cancel_endpoint_enforces_csrf_and_terminal_409_conflict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, jobs = _setup_app_with_jobs(monkeypatch)
    fake_redis = _FakeAsyncRedis()
    pending = next(j for j in jobs.values() if j.status == JobStatus.PENDING.value)
    running = next(j for j in jobs.values() if j.status == JobStatus.RUNNING.value)
    completed = next(j for j in jobs.values() if j.status == JobStatus.COMPLETED.value)

    with TestClient(app) as client:
        app.state.redis = fake_redis
        client.post(
            "/api/v1/auth/login",
            json={"username": "operator", "password": "operator-pass"},
        )
        csrf_token = client.cookies.get("csrf_token")
        assert csrf_token is not None

        # Missing CSRF header -> 403
        no_csrf = client.post(f"/api/v1/jobs/{pending.id}/cancel")
        assert no_csrf.status_code == 403
        assert no_csrf.json()["error"]["code"] == "CSRF_VALIDATION_FAILED"

        # Pending job transitions immediately to cancelled
        cancel_pending = client.post(
            f"/api/v1/jobs/{pending.id}/cancel",
            headers={"X-CSRF-Token": csrf_token},
        )
        assert cancel_pending.status_code == 200
        assert cancel_pending.json() == {
            "job_id": str(pending.id),
            "cancel_requested": True,
            "status": "cancelled",
        }

        # Cancelling already-cancelled pending job returns 409 Conflict
        cancel_twice = client.post(
            f"/api/v1/jobs/{pending.id}/cancel",
            headers={"X-CSRF-Token": csrf_token},
        )
        assert cancel_twice.status_code == 409
        assert cancel_twice.json()["error"]["code"] == "JOB_ALREADY_TERMINAL"

        # Running job sets cancel_requested=True while keeping status="running"
        cancel_running = client.post(
            f"/api/v1/jobs/{running.id}/cancel",
            headers={"X-CSRF-Token": csrf_token},
        )
        assert cancel_running.status_code == 200
        assert cancel_running.json() == {
            "job_id": str(running.id),
            "cancel_requested": True,
            "status": "running",
        }

        # Completed terminal job returns 409 Conflict
        cancel_completed = client.post(
            f"/api/v1/jobs/{completed.id}/cancel",
            headers={"X-CSRF-Token": csrf_token},
        )
        assert cancel_completed.status_code == 409
        assert cancel_completed.json()["error"]["code"] == "JOB_ALREADY_TERMINAL"
