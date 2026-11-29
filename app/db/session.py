from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import settings


def _build_connect_args(database_url: str) -> dict[str, Any]:
    if database_url.startswith("postgresql+asyncpg"):
        return {
            "timeout": settings.db_command_timeout_seconds,
            "command_timeout": settings.db_command_timeout_seconds,
        }
    return {}


engine = create_async_engine(
    settings.database_url,
    pool_pre_ping=True,
    pool_size=settings.db_pool_size,
    max_overflow=settings.db_max_overflow,
    pool_timeout=settings.db_pool_timeout_seconds,
    connect_args=_build_connect_args(settings.database_url),
)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        yield session
