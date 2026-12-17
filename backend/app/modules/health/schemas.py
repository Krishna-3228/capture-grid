"""Pydantic response schemas for liveness and readiness health endpoints."""

from typing import Literal

from pydantic import BaseModel

DependencyStatus = Literal["ok", "error"]


class HealthLiveResponse(BaseModel):
    """Liveness check payload (no dependency probes)."""

    status: Literal["alive"] = "alive"
    version: str


class HealthReadyResponse(BaseModel):
    """Readiness check payload reflecting PostgreSQL and Redis status."""

    status: Literal["ready", "not_ready"]
    database: DependencyStatus
    redis: DependencyStatus
