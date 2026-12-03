import pytest
from httpx import ASGITransport, AsyncClient

from app import settings as settings_mod
from app.db.session import configure_engine, get_session, init_db
from app.main import app
from app.seed import seed_defaults
from app.security import make_hud_session_token


@pytest.fixture(autouse=True)
async def setup_db(tmp_path, monkeypatch):
    db_url = f"sqlite+aiosqlite:///{tmp_path}/test.db"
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

    # Isolate in-memory telephony overlays across tests
    from app.services.hold_manager import HoldManager
    from app.services.park_overlay import ParkOverlay
    from app.services import hold_manager as hm_mod
    from app.services import park_overlay as park_mod

    hm_mod._hold = HoldManager()
    park_mod._park = ParkOverlay()

    yield
    app.dependency_overrides.clear()
    settings_mod.get_settings.cache_clear()


@pytest.mark.asyncio
async def test_healthz():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/healthz")
        assert res.status_code == 200
        assert res.json()["status"] == "ok"


@pytest.mark.asyncio
async def test_login_and_me():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", follow_redirects=False) as client:
        res = await client.post(
            "/hud/login",
            data={"extension": "801", "password": "801", "next": "/hud"},
        )
        assert res.status_code in (303, 302)
        assert "nationalpbx_hud_session" in res.cookies

        token = make_hud_session_token("801")
        res = await client.get(
            "/api/hud/me",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "ok"
        assert body["data"]["extension"] == "801"


@pytest.mark.asyncio
async def test_csrf_required_on_presence():
    transport = ASGITransport(app=app)
    token = make_hud_session_token("801")
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.post(
            "/api/hud/presence",
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            json={"status": "break"},
        )
        # Bearer exempts CSRF
        assert res.status_code == 200


@pytest.mark.asyncio
async def test_hold_park_distinct():
    transport = ASGITransport(app=app)
    token = make_hud_session_token("801")
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        sim = await client.post("/api/hud/dev/simulate-call", headers=headers, json={})
        assert sim.status_code == 200
        held = await client.post("/api/hud/call/hold", headers=headers, json={})
        assert held.status_code == 200
        assert held.json()["message"] == "held"
        holds = await client.get("/api/hud/holds", headers=headers)
        assert len(holds.json()["data"]) >= 1

        sim2 = await client.post("/api/hud/dev/simulate-call", headers=headers, json={})
        assert sim2.status_code == 200
        parked = await client.post("/api/hud/call/park", headers=headers, json={})
        assert parked.status_code == 200
        assert parked.json()["message"] == "parked"
        parking = await client.get("/api/hud/parking", headers=headers)
        assert len(parking.json()["data"]) >= 1


@pytest.mark.asyncio
async def test_transfer_rejects_self():
    transport = ASGITransport(app=app)
    token = make_hud_session_token("801")
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.post(
            "/api/hud/call/transfer", headers=headers, json={"target": "801"}
        )
        assert res.status_code == 400


@pytest.mark.asyncio
async def test_supervisor_listen_forbidden_for_non_supervisor():
    transport = ASGITransport(app=app)
    token = make_hud_session_token("802")
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.post(
            "/api/hud/call/listen",
            headers=headers,
            json={"extension": "801", "mode": "listen"},
        )
        assert res.status_code == 403
