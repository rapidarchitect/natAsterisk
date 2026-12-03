# natAsterisk

Asterisk **24 LTS** + **Python (FastAPI)** recreation of NationalPBX telephony backend and National-HUD.

Behavioral recreation (not a line-for-line Rust port): SIP/media on Asterisk; HUD, presence, personal hold, IVR Stasis, RWI façade, and CDR on Python.

## Specs

- [Design](docs/superpowers/specs/2026-12-02-asterisk-python-recreation-design.md)
- [Inventory](docs/superpowers/specs/2026-12-03-asterisk-python-recreation-inventory.md)
- [Phase 0 plan](docs/superpowers/plans/2026-12-03-asterisk-python-phase0.md)

## Quick start (Docker Compose)

```bash
cp -n .env.example .env
docker compose up --build -d
./scripts/smoke-compose.sh
open http://localhost:18080/hud/login
open http://localhost:18080/softphone/
```

Compose uses **host networking** for `api` / `asterisk` / `coturn` so ARI and SIP work in Cloud Agent environments where bridge TCP between containers is blocked. SIP listens on UDP **15060**; HTTP API on **18080**; ARI on **8088** (localhost only by practical use).

| Service | URL / endpoint |
|---------|----------------|
| HUD login | http://localhost:18080/hud/login |
| Softphone (dev) | http://localhost:18080/softphone/ |
| Health | http://localhost:18080/healthz |
| ARI | http://127.0.0.1:8088/ari/ |
| SIP UDP | udp://localhost:15060 |
| TURN | turn:127.0.0.1:3478 — user `national` / pass `national-turn-dev` |

Asterisk image tracks current LTS builds (verified **23.5.0** in smoke); bump when 24.x base images publish.

### Seed extensions

| Ext | SIP password | Notes |
|-----|--------------|-------|
| `801` | `801` | Demo agent |
| `802` | `802` | Demo agent |

Park orbits: `7001–7099`, catch-all retrieve `7000`.

### Environment

Copy `.env.example` to `.env` (Compose loads it automatically). Defaults are safe for local demos only.

## Architecture (Approach C)

- **Asterisk 24:** PJSIP, parking, queues, ConfBridge, VoiceMail, MOH, MixMonitor, ARI Stasis apps
- **FastAPI:** HUD API, presence, HoldManager, ParkOverlay, IVR engine, RWI façade, CDR / click-to-call, config generation
- **coturn:** ICE/TURN for WebRTC softphone
- **SQLite (default demo) / Postgres (`--profile postgres`):** extensions, presence, hud_messages, CDR

## Development

```bash
# API unit tests (no Asterisk required for pure Python)
cd app && python -m pytest ../tests/unit -q

# Full stack smoke
./scripts/smoke-compose.sh
```

## License

Proprietary — NationalPBX recreation project.
