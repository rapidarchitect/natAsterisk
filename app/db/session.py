from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.settings import get_settings

engine: AsyncEngine | None = None
async_session_factory: async_sessionmaker[AsyncSession] | None = None


def configure_engine(url: str | None = None) -> async_sessionmaker[AsyncSession]:
    global engine, async_session_factory
    database_url = url or get_settings().database_url
    engine = create_async_engine(database_url, echo=False, pool_pre_ping=True)
    async_session_factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    return async_session_factory


def get_engine() -> AsyncEngine:
    if engine is None:
        configure_engine()
    assert engine is not None
    return engine


def get_factory() -> async_sessionmaker[AsyncSession]:
    if async_session_factory is None:
        configure_engine()
    assert async_session_factory is not None
    return async_session_factory


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    factory = get_factory()
    async with factory() as session:
        yield session


async def init_db() -> None:
    from app.models.base import Base
    import app.models  # noqa: F401 — register models

    eng = get_engine()
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
