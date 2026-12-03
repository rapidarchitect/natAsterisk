# Development guide

## Prerequisites

- Python **3.12+**
- Docker + Docker Compose
- Optional: Node 20+ for Playwright HUD smoke (`e2e/`)

## Local Python tests

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -e .
pytest tests/unit -q
```

Unit tests use SQLite and do not require Asterisk.

## Compose stack

```bash
cp -n .env.example .env
docker compose up --build -d
./scripts/smoke-compose.sh
```

Host ports (host networking):

| Port | Service |
|------|---------|
| 18080 | FastAPI (HUD, APIs, static) |
| 15060/udp | PJSIP SIP |
| 8088 | Asterisk ARI HTTP |
| 8089 | PJSIP WSS |
| 3478 | coturn TURN |
| 10000–10100/udp | RTP |

### Why host networking?

Some Cloud Agent / restricted Docker environments block bridge-network TCP between containers. `api`, `asterisk`, and `coturn` use `network_mode: host` so ARI (`127.0.0.1:8088`) and SIP work reliably. Prefer publishing ports via a bridge network in production VPCs once networking allows it.

### Postgres profile

Default demo DB is SQLite at `/data/nationalpbx.sqlite3` inside the API container.

```bash
DATABASE_URL=postgresql+asyncpg://national:national@127.0.0.1:5432/nationalpbx \
  docker compose --profile postgres up --build -d
```

## Layout

| Path | Role |
|------|------|
| `app/` | FastAPI control plane |
| `asterisk/conf/` | PJSIP, ARI, parking, dialplan, MOH, queues |
| `templates/hud/`, `static/` | HUD + softphone UI |
| `tests/unit/` | pytest coverage for presence, IVR, HUD, external API |
| `e2e/` | Playwright HUD smoke (requires running stack) |
| `docs/superpowers/specs/` | Design + inventory source of truth |
| `docs/contracts.md` | Frozen swarm contracts (Stasis names, seeds, env) |

## Key contracts

- Cookie `nationalpbx_hud_session`; CSRF on HUD mutations (Bearer exempt)
- Hold ≠ Park; park orbits `7001–7099`, catch-all `7000`
- Seed extensions `801`/`802` (password = extension)
- Stasis apps: `national-ivr`, `national-hold`, `national-agent`, `national-supervisor`, `national-rwi`
- Envelope: `{ "status": "ok"|"error", "data"?: ..., "message"?: ... }`

See [contracts.md](contracts.md) and [national-hud-ops-runbook.md](national-hud-ops-runbook.md).

## Playwright (optional)

```bash
docker compose up -d
cd e2e && npm i && npx playwright install chromium
HUD_URL=http://127.0.0.1:18080 npm test
```
