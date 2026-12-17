"""Pydantic schemas for background job API responses."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.modules.jobs.models import JobStatus


class BackgroundJobSummary(BaseModel):
    """Summary representation of a background job used in listings."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    job_type: str
    status: JobStatus | str
    total_items: int
    processed_items: int
    succeeded_items: int
    failed_items: int
    retry_count: int
    current_stage: str | None
    cancel_requested: bool
    error_summary: str | None
    dispatched_at: datetime | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class BackgroundJobDetail(BackgroundJobSummary):
    """Full detail representation of a background job."""

    celery_task_id: str | None
    parameters: dict[str, Any]
    error_details: list[dict[str, Any]]


class PaginatedJobsResponse(BaseModel):
    """Standard paginated envelope for background jobs."""

    items: list[BackgroundJobSummary]
    total: int
    page: int
    page_size: int
    total_pages: int


class CancelJobResponse(BaseModel):
    """Response returned when requesting cancellation of a background job."""

    job_id: UUID
    cancel_requested: bool
    status: JobStatus | str
