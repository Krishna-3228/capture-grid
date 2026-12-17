"""Celery worker/Beat app configuration with four isolated queues."""

import os
from typing import Any

from celery import Celery
from celery.signals import beat_init, task_postrun, task_prerun, worker_process_init
from kombu.entity import Queue
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging, set_task_id


def _resolve_broker_and_backend(settings: Settings | None) -> tuple[str, str]:
    if settings is not None:
        return settings.CELERY_BROKER_URL, settings.CELERY_RESULT_BACKEND
    try:
        resolved = get_settings()
        return resolved.CELERY_BROKER_URL, resolved.CELERY_RESULT_BACKEND
    except ValidationError:
        # Allow unit tests to import task definitions without full runtime .env secrets.
        return (
            os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/0"),
            os.getenv("CELERY_RESULT_BACKEND", "redis://localhost:6379/1"),
        )


def create_celery_app(settings: Settings | None = None) -> Celery:
    """Create and configure the CaptureGrid Celery instance."""
    broker_url, backend_url = _resolve_broker_and_backend(settings)

    app = Celery(
        "capturegrid",
        broker=broker_url,
        backend=backend_url,
        include=["app.workers.tasks.system"],
    )
    app.conf.update(
        task_default_queue="default",
        task_queues=(
            Queue("default"),
            Queue("discovery"),
            Queue("enrichment"),
            Queue("outreach"),
        ),
        task_routes={
            "system.health_ping": {"queue": "default"},
            "system.recover_undispatched_jobs": {"queue": "default"},
        },
        task_acks_late=True,
        worker_prefetch_multiplier=1,
        task_reject_on_worker_lost=True,
        broker_connection_retry_on_startup=True,
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        timezone="UTC",
        enable_utc=True,
        beat_schedule={
            "recover-undispatched-jobs-every-60s": {
                "task": "system.recover_undispatched_jobs",
                "schedule": 60.0,
                "options": {"queue": "default"},
            }
        },
    )
    return app


celery_app = create_celery_app()


@worker_process_init.connect
def _on_worker_process_init(**_kwargs: Any) -> None:
    from app.workers.tasks.system import init_worker_session_factory

    settings = get_settings()
    configure_logging(settings)
    init_worker_session_factory(settings.SYNC_DATABASE_URL)


@beat_init.connect
def _on_beat_init(**_kwargs: Any) -> None:
    settings = get_settings()
    configure_logging(settings)


@task_prerun.connect
def _on_task_prerun(task_id: str | None = None, **_kwargs: Any) -> None:
    set_task_id(task_id or "-")


@task_postrun.connect
def _on_task_postrun(**_kwargs: Any) -> None:
    set_task_id("-")
