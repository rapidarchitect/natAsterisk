from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient

from app import settings as settings_mod
from app.db.session import configure_engine, get_session, init_db
from app.main import app
from app.seed import seed_defaults


@pytest.fixture(autouse=True)
async def setup_db(tmp_path, monkeypatch):
    db_url = f"sqlite+aiosqlite:///{tmp_path}/ext.db"
    monkeypatch.setenv("DATABASE_URL", db_url)
    settings_mod.get_settings.cache_clear()
    configure_engine(db_url)
    await init_db()
    await seed_defaults()

    async def override_get_session():
        from app.db.session import get_factory

        async with get_factory()() as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    yield
    app.dependency_overrides.clear()
    settings_mod.get_settings.cache_clear()


@pytest.mark.asyncio
async def test_cdr_requires_scope():
    transport = ASGITransport(app=app)
    start = "2026-01-01T00:00:00Z"
    end = "2026-12-31T23:59:59Z"
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get(f"/api/v1/cdr?start={start}&end={end}")
        assert res.status_code == 401
        res = await client.get(
            f"/api/v1/cdr?start={start}&end={end}",
            headers={"Authorization": "Bearer docker-dev-external-api-token"},
        )
        assert res.status_code == 200


@pytest.mark.asyncio
async def test_transcripts_501():
    transport = ASGITransport(app=app)
    start = "2026-01-01T00:00:00Z"
    end = "2026-12-31T23:59:59Z"
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get(
            f"/api/v1/transcripts?start={start}&end={end}",
            headers={"Authorization": "Bearer docker-dev-external-api-token"},
        )
        assert res.status_code == 501


@pytest.mark.asyncio
async def test_click_to_call_scope():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.post(
            "/api/v1/click-to-call",
            headers={"Authorization": "Bearer docker-dev-readonly-token"},
            json={"extension": "801", "destination": "802"},
        )
        assert res.status_code == 403
        res = await client.post(
            "/api/v1/click-to-call",
            headers={"Authorization": "Bearer docker-dev-external-api-token"},
            json={"extension": "801", "destination": "802"},
        )
        assert res.status_code == 202
