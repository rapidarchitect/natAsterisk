# natAsterisk

Asterisk **LTS** (PJSIP + ARI) + **Python FastAPI** recreation of NationalPBX telephony backend and **National-HUD**.

Behavioral recreation (not a line-for-line Rust port): SIP/media on Asterisk; HUD, presence, personal hold, IVR Stasis, RWI façade, and CDR on Python.

## Quick start

```bash
cp -n .env.example .env
docker compose up --build -d
./scripts/smoke-compose.sh
```

Then open:

- HUD: http://localhost:18080/hud/login (`801` / `801`)
- Softphone: http://localhost:18080/softphone/
- API docs: http://localhost:18080/docs

| Endpoint | Address |
|----------|---------|
| Health | http://localhost:18080/healthz |
| ARI | http://127.0.0.1:8088/ari/ |
| SIP UDP | udp://localhost:15060 |
| TURN | turn:127.0.0.1:3478 (`national` / `national-turn-dev`) |

Park orbits: `7001–7099`, catch-all `7000`. Seed agents: `801`, `802`.

## Documentation

| Doc | Purpose |
|-----|---------|
| [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | Dev setup, tests, Compose notes |
| [docs/contracts.md](docs/contracts.md) | Frozen API / Stasis / env contracts |
| [docs/national-hud-ops-runbook.md](docs/national-hud-ops-runbook.md) | HUD happy-path ops |
| [docs/aws-ports.md](docs/aws-ports.md) | SIP 15060 / AWS parity |
| [Design spec](docs/superpowers/specs/2026-12-02-asterisk-python-recreation-design.md) | Architecture + HUD freeze |
| [Feature inventory](docs/superpowers/specs/2026-12-03-asterisk-python-recreation-inventory.md) | Asterisk/Python mapping |

## Architecture (Approach C)

```
Browser HUD / JsSIP ──HTTP──► FastAPI (auth, hold, park, IVR, RWI, CDR)
                           │
                           └──ARI──► Asterisk LTS (PJSIP, parking, queues, ConfBridge, VM, MOH)
coturn ◄── TURN/ICE ── softphone
SQLite (demo) or Postgres ── FastAPI
```

Compose uses **host networking** for `api` / `asterisk` / `coturn` in environments where bridge TCP between containers is blocked. See [DEVELOPMENT.md](docs/DEVELOPMENT.md).

## Development

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt && pip install -e .
pytest tests/unit -q
./scripts/smoke-compose.sh
```

## License

Proprietary — NationalPBX recreation project.
