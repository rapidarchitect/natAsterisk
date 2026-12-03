# Swarm shared contracts (frozen for Wave 1+)

## Stasis application names

| App | Role |
|-----|------|
| `national-ivr` | DID / IVR sequence |
| `national-hold` | Personal hold |
| `national-agent` | Softphone feature hooks |
| `national-supervisor` | Listen / whisper / barge / takeover |
| `national-rwi` | External RWI control sessions |

## Compose DNS

`asterisk`, `api`, `db`, `coturn`

## Seed extensions

`801` / `802` (password = extension). Park orbits `7001–7099`, catch-all `7000`.

## Env schema

See `.env.example`: `SESSION_SECRET`, `ARI_USER`, `ARI_PASSWORD`, `ARI_URL`, `DATABASE_URL`, `TURN_*`, `PUBLIC_HTTP_*`.

## HUD OpenAPI stub

`GET /openapi-hud.json` — path list + `x-stasis-apps` + seed metadata.

## Envelope

`{ "status": "ok"|"error", "data"?: ..., "message"?: ... }`
