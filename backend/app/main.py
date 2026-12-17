"""FastAPI application factory, lifespan, middleware, and router wiring."""

import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import RequestResponseEndpoint

from app.core.config import Settings, get_settings
from app.core.database import build_async_engine_and_session_factory
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging, set_request_id
from app.core.redis import build_async_redis_client
from app.modules.auth.router import router as auth_router
from app.modules.health.router import router as health_router
from app.modules.jobs.router import router as jobs_router


def _build_lifespan(
    settings: Settings,
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async_engine, async_session_factory = build_async_engine_and_session_factory(
            settings.DATABASE_URL
        )
        redis_client = build_async_redis_client(settings.REDIS_URL)

        app.state.settings = settings
        app.state.async_engine = async_engine
        app.state.async_session_factory = async_session_factory
        app.state.redis = redis_client

        try:
            yield
        finally:
            await redis_client.aclose()
            await async_engine.dispose()

    return lifespan


def create_app(settings_override: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    settings = settings_override or get_settings()
    configure_logging(settings)

    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        lifespan=_build_lifespan(settings),
        docs_url="/docs" if settings.APP_ENV != "production" else None,
        redoc_url="/redoc" if settings.APP_ENV != "production" else None,
    )
    app.state.settings = settings

    @app.middleware("http")
    async def request_id_middleware(
        request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        incoming_id = request.headers.get("X-Request-ID", "").strip()
        request_id = incoming_id[:64] if incoming_id else f"req_{uuid.uuid4().hex[:16]}"
        set_request_id(request_id)
        try:
            response = await call_next(request)
        finally:
            set_request_id("-")
        response.headers["X-Request-ID"] = request_id
        return response

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Content-Type",
            "X-CSRF-Token",
            "Idempotency-Key",
            "X-Request-ID",
        ],
    )

    register_exception_handlers(app)
    app.include_router(health_router, prefix=settings.API_V1_PREFIX)
    app.include_router(auth_router, prefix=settings.API_V1_PREFIX)
    app.include_router(jobs_router, prefix=settings.API_V1_PREFIX)
    return app
