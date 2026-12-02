"""Asynchronous SQLAlchemy 2.x engine and session management for MySQL 8.4 LTS."""

from __future__ import annotations

import asyncio
import ssl
from collections.abc import AsyncIterator
from contextlib import suppress
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import get_settings
from app.core.telemetry import DATABASE_CONNECTION_POOL_USAGE


class Base(DeclarativeBase):
    """Declarative base shared across infrastructure persistence models."""


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None
_engine_loop_id: int | None = None


def build_db_connect_args() -> dict[str, Any]:
    """Build asyncmy connect_args with verified RDS TLS CA bundle when DB_SSL_CA is configured."""
    settings = get_settings()
    connect_args: dict[str, Any] = {"connect_timeout": settings.DB_CONNECT_TIMEOUT}
    if settings.DB_SSL_CA:
        ca_path = Path(settings.DB_SSL_CA)
        if not ca_path.exists():
            raise FileNotFoundError(
                f"Configured DB_SSL_CA certificate bundle does not exist: {settings.DB_SSL_CA}"
            )
        ssl_ctx = ssl.create_default_context(cafile=str(ca_path))
        ssl_ctx.check_hostname = True
        ssl_ctx.verify_mode = ssl.CERT_REQUIRED
        connect_args["ssl"] = ssl_ctx
    return connect_args


def _current_loop_id() -> int | None:
    try:
        return id(asyncio.get_running_loop())
    except RuntimeError:
        return None


def get_engine() -> AsyncEngine:
    global _engine, _session_factory, _engine_loop_id
    loop_id = _current_loop_id()
    if _engine is not None and _engine_loop_id is not None and loop_id != _engine_loop_id:
        # Event loop changed (e.g., pytest-asyncio function-scoped loops); rebind cleanly
        _engine = None
        _session_factory = None
    if _engine is None:
        settings = get_settings()
        _engine = create_async_engine(
            settings.DATABASE_URL,
            echo=False,
            pool_size=settings.DB_POOL_SIZE,
            max_overflow=settings.DB_MAX_OVERFLOW,
            pool_recycle=settings.DB_POOL_RECYCLE,
            pool_timeout=settings.DB_POOL_TIMEOUT,
            pool_pre_ping=True,
            isolation_level="READ COMMITTED",
            connect_args=build_db_connect_args(),
        )
        _engine_loop_id = loop_id
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    engine = get_engine()
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
            autocommit=False,
        )
    return _session_factory


async def dispose_engine() -> None:
    global _engine, _session_factory, _engine_loop_id
    engine = _engine
    loop_id = _engine_loop_id
    _engine = None
    _session_factory = None
    _engine_loop_id = None
    if engine is not None and (loop_id is None or loop_id == _current_loop_id()):
        with suppress(RuntimeError):
            await engine.dispose()


async def get_db_session() -> AsyncIterator[AsyncSession]:
    factory = get_session_factory()
    async with factory() as session:
        try:
            pool = get_engine().pool
            if hasattr(pool, "checkedout"):
                DATABASE_CONNECTION_POOL_USAGE.set(pool.checkedout())
            yield session
        finally:
            await session.close()


async def check_database_health() -> bool:
    try:
        async with get_engine().connect() as conn:
            result = await conn.execute(text("SELECT 1"))
            return result.scalar() == 1
    except Exception:
        return False
