"""Health endpoints for container orchestration liveness and readiness probes."""

import logging

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.modules.health.schemas import (
    DependencyStatus,
    HealthLiveResponse,
    HealthReadyResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/health", tags=["Health"])


@router.get("/live", response_model=HealthLiveResponse)
async def get_liveness(request: Request) -> HealthLiveResponse:
    """Confirm the API process is running without checking external dependencies."""
    settings: Settings = request.app.state.settings
    return HealthLiveResponse(status="alive", version=settings.APP_VERSION)


@router.get(
    "/ready",
    response_model=HealthReadyResponse,
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": HealthReadyResponse}},
)
async def get_readiness(request: Request) -> JSONResponse:
    """Verify PostgreSQL and Redis connectivity for service readiness."""
    db_status: DependencyStatus = "error"
    redis_status: DependencyStatus = "error"

    try:
        session_factory: async_sessionmaker[AsyncSession] = (
            request.app.state.async_session_factory
        )
        async with session_factory() as session:
            await session.execute(text("SELECT 1"))
        db_status = "ok"
    except Exception as exc:
        logger.warning("Readiness database probe failed: %s", exc)

    try:
        redis_client = request.app.state.redis
        ping_result = await redis_client.ping()
        if ping_result:
            redis_status = "ok"
    except Exception as exc:
        logger.warning("Readiness Redis probe failed: %s", exc)

    is_ready = db_status == "ok" and redis_status == "ok"
    payload = HealthReadyResponse(
        status="ready" if is_ready else "not_ready",
        database=db_status,
        redis=redis_status,
    )
    status_code = status.HTTP_200_OK if is_ready else status.HTTP_503_SERVICE_UNAVAILABLE
    return JSONResponse(status_code=status_code, content=payload.model_dump())
