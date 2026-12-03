from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi import Request

from app.api import admin_min, hud, v1
from app.db.session import init_db
from app.rwi.gateway import router as rwi_router
from app.seed import seed_defaults
from app.services.asterisk_ari import get_ari
from app.settings import get_settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("natasterisk")

ROOT = Path(__file__).resolve().parents[1]
templates = Jinja2Templates(directory=str(ROOT / "templates"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    logger.info("Starting %s", settings.app_name)
    await init_db()
    await seed_defaults()
    ari = get_ari()
    try:
        await ari.start()
        ok = await asyncio.wait_for(ari.ping(), timeout=5)
        logger.info("ARI reachable=%s url=%s", ok, settings.ari_url)
    except Exception as exc:
        logger.warning("ARI not ready at startup: %s", exc)
    yield
    try:
        await ari.stop()
    except Exception:
        pass


app = FastAPI(title="natAsterisk", version="0.1.0", lifespan=lifespan)

app.include_router(hud.router)
app.include_router(v1.router)
app.include_router(admin_min.router)
app.include_router(rwi_router)

static_dir = ROOT / "static"
static_dir.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


@app.get("/healthz")
async def healthz():
    ari_ok = False
    try:
        ari_ok = await get_ari().ping()
    except Exception:
        ari_ok = False
    return {"status": "ok", "ari": ari_ok}


@app.get("/", response_class=HTMLResponse)
async def root(request: Request):
    return templates.TemplateResponse(
        request,
        "index.html",
        {"title": "natAsterisk"},
    )


@app.get("/softphone/", response_class=HTMLResponse)
@app.get("/softphone", response_class=HTMLResponse)
async def softphone_dev(request: Request):
    return templates.TemplateResponse(request, "softphone_dev.html", {})


@app.get("/openapi-hud.json")
async def openapi_hud_stub():
    """Frozen HUD contract stub for swarm agents (design §6.3)."""
    return {
        "openapi": "3.0.3",
        "info": {"title": "natAsterisk HUD API", "version": "0.1.0"},
        "paths": {
            "/api/hud/me": {"get": {"summary": "Self card"}},
            "/api/hud/extensions": {"get": {"summary": "Roster cards"}},
            "/api/hud/presence": {"post": {"summary": "Set presence"}},
            "/api/hud/parking": {"get": {"summary": "Parking rows"}},
            "/api/hud/holds": {"get": {"summary": "Personal holds"}},
            "/api/hud/queues": {"get": {"summary": "Queue rows"}},
            "/api/hud/softphone/bootstrap": {"get": {"summary": "SIP bootstrap"}},
            "/api/hud/call/hangup": {"post": {"summary": "Hangup"}},
            "/api/hud/call/park": {"post": {"summary": "Park"}},
            "/api/hud/call/hold": {"post": {"summary": "Personal hold"}},
            "/api/hud/call/hold/answer": {"post": {"summary": "Answer hold"}},
            "/api/hud/call/take": {"post": {"summary": "Take/assign"}},
            "/api/hud/call/transfer": {"post": {"summary": "Blind transfer"}},
            "/api/hud/call/conference/consult": {"post": {"summary": "Conference consult"}},
            "/api/hud/call/conference/merge": {"post": {"summary": "Conference merge"}},
            "/api/hud/call/conference/cancel": {"post": {"summary": "Conference cancel"}},
            "/api/hud/call/listen": {"post": {"summary": "Supervisor listen"}},
            "/api/hud/messages": {"get": {"summary": "Chat"}, "post": {"summary": "DM"}},
            "/api/hud/blast": {"post": {"summary": "Blast"}},
            "/api/hud/voicemail": {"get": {"summary": "Voicemail list"}},
        },
        "x-stasis-apps": [
            "national-ivr",
            "national-hold",
            "national-agent",
            "national-supervisor",
            "national-rwi",
        ],
        "x-seed-extensions": ["801", "802"],
        "x-compose-services": ["asterisk", "api", "db", "coturn"],
    }
