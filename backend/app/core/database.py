"""SQLAlchemy 2.0 declarative base, async FastAPI engine, and sync Celery engine."""

from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager

from fastapi import Request
from sqlalchemy import Engine, MetaData, create_engine
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Shared declarative base for both async FastAPI services and sync Celery tasks."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def build_async_engine_and_session_factory(
    database_url: str,
) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    """Create an async SQLAlchemy engine and session factory for FastAPI."""
    engine = create_async_engine(
        database_url,
        pool_pre_ping=True,
        future=True,
    )
    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    return engine, session_factory


def build_sync_engine_and_session_factory(
    sync_database_url: str,
) -> tuple[Engine, sessionmaker[Session]]:
    """Create a synchronous SQLAlchemy engine and session factory for Celery/Alembic."""
    engine = create_engine(
        sync_database_url,
        pool_pre_ping=True,
        future=True,
    )
    session_factory = sessionmaker(
        bind=engine,
        class_=Session,
        expire_on_commit=False,
        autoflush=False,
    )
    return engine, session_factory


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    """FastAPI dependency yielding an AsyncSession from app state."""
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.async_session_factory
    async with session_factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


@contextmanager
def sync_session_scope(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    """Context manager providing rollback-safe synchronous sessions for Celery tasks."""
    session = session_factory()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
