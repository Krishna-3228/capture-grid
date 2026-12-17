"""Background jobs API routes (/jobs, /jobs/{job_id}, /jobs/{job_id}/cancel)."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.modules.auth.dependencies import require_authenticated_operator
from app.modules.auth.service import OperatorSession
from app.modules.jobs.models import JobStatus
from app.modules.jobs.schemas import (
    BackgroundJobDetail,
    CancelJobResponse,
    PaginatedJobsResponse,
)
from app.modules.jobs.service import BackgroundJobService

router = APIRouter(prefix="/jobs", tags=["Background Jobs"])


def get_job_service(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> BackgroundJobService:
    """Construct BackgroundJobService for the current async DB session."""
    return BackgroundJobService(session=session)


@router.get("", response_model=PaginatedJobsResponse)
async def list_jobs(
    _session: Annotated[OperatorSession, Depends(require_authenticated_operator)],
    service: Annotated[BackgroundJobService, Depends(get_job_service)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
    status: Annotated[JobStatus | None, Query()] = None,
    job_type: Annotated[str | None, Query(min_length=1, max_length=50)] = None,
) -> PaginatedJobsResponse:
    """List background jobs with pagination and optional status/job_type filters."""
    return await service.list_jobs(
        page=page,
        page_size=page_size,
        status=status.value if status is not None else None,
        job_type=job_type,
    )


@router.get("/{job_id}", response_model=BackgroundJobDetail)
async def get_job(
    job_id: UUID,
    _session: Annotated[OperatorSession, Depends(require_authenticated_operator)],
    service: Annotated[BackgroundJobService, Depends(get_job_service)],
) -> BackgroundJobDetail:
    """Retrieve full status and progress details for a single background job."""
    return await service.get_job(job_id)


@router.post("/{job_id}/cancel", response_model=CancelJobResponse)
async def cancel_job(
    job_id: UUID,
    _session: Annotated[OperatorSession, Depends(require_authenticated_operator)],
    service: Annotated[BackgroundJobService, Depends(get_job_service)],
) -> CancelJobResponse:
    """Cancel a pending job or request cooperative cancellation on a running job."""
    return await service.request_cancel(job_id)
