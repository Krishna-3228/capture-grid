"""Task routing table and broker dispatch protocol for background jobs."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class JobTaskRoute:
    """Maps a persistent BackgroundJob.job_type to its Celery task and queue."""

    task_name: str
    queue: str


JOB_TASK_ROUTES: dict[str, JobTaskRoute] = {
    "system_health_ping": JobTaskRoute(
        task_name="system.health_ping",
        queue="default",
    ),
}


class TaskDispatcher(Protocol):
    """Provider interface decoupling job dispatch from concrete Celery broker calls."""

    def send_task(
        self,
        name: str,
        *,
        args: Sequence[Any],
        task_id: str,
        queue: str,
    ) -> Any:
        """Enqueue a named task onto the target Celery queue."""
        ...


class CeleryTaskDispatcher:
    """Production TaskDispatcher delegating to the shared Celery application."""

    def send_task(
        self,
        name: str,
        *,
        args: Sequence[Any],
        task_id: str,
        queue: str,
    ) -> Any:
        from app.workers.celery_app import celery_app

        return celery_app.send_task(
            name,
            args=list(args),
            task_id=task_id,
            queue=queue,
        )


def resolve_job_route(job_type: str) -> JobTaskRoute:
    """Return the Celery task/queue mapping for a registered job_type."""
    route = JOB_TASK_ROUTES.get(job_type)
    if route is None:
        raise ValueError(f"Unsupported background job_type: {job_type!r}")
    return route
