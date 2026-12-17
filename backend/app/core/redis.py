"""Redis client helpers for FastAPI (async) and Celery/background helpers (sync)."""

from fastapi import Request
from redis import Redis as SyncRedis
from redis.asyncio import Redis as AsyncRedis


def build_async_redis_client(redis_url: str) -> AsyncRedis:
    """Create an async Redis client with UTF-8 string decoding."""
    client: AsyncRedis = AsyncRedis.from_url(
        redis_url,
        decode_responses=True,
        socket_connect_timeout=2.0,
        socket_timeout=2.0,
    )
    return client


def build_sync_redis_client(redis_url: str) -> SyncRedis:
    """Create a synchronous Redis client."""
    client: SyncRedis = SyncRedis.from_url(
        redis_url,
        decode_responses=True,
        socket_connect_timeout=2.0,
        socket_timeout=2.0,
    )
    return client


def get_redis(request: Request) -> AsyncRedis:
    """FastAPI dependency returning the app-scoped async Redis client."""
    client: AsyncRedis = request.app.state.redis
    return client
