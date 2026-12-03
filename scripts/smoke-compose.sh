#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ ! -f .env ]]; then
  cp .env.example .env
  echo "==> wrote .env from .env.example"
fi

echo "==> compose up"
docker compose up --build -d

echo "==> wait for api healthz (ari:true)"
for i in $(seq 1 60); do
  if body="$(curl -fsS "http://localhost:18080/healthz" 2>/dev/null)"; then
    echo "$body"
    if echo "$body" | grep -q '"ari":true'; then
      break
    fi
  fi
  sleep 2
  if [[ "$i" -eq 60 ]]; then
    echo "API healthz timed out or ARI not ready" >&2
    docker compose logs api asterisk | tail -n 200
    exit 1
  fi
done

echo "==> openapi hud stub"
curl -fsS "http://localhost:18080/openapi-hud.json" | head -c 200
echo

echo "==> ARI from api container"
docker compose exec -T api python - <<'PY'
import asyncio
from app.services.asterisk_ari import AriClient

async def main():
    c = AriClient()
    await c.start()
    ok = await c.ping()
    print("ari_ping", ok)
    if not ok:
        raise SystemExit("ARI not reachable")
    eps = await c.list_endpoints()
    print("endpoints", len(eps))
    if len(eps) < 2:
        raise SystemExit("expected seed PJSIP endpoints")
    await c.stop()

asyncio.run(main())
PY

echo "==> PJSIP endpoints"
docker compose exec -T asterisk asterisk -rx 'pjsip show endpoints' | head -n 40

echo "==> HUD login"
curl -fsS -c /tmp/natasterisk.jar -b /tmp/natasterisk.jar \
  -X POST http://localhost:18080/hud/login \
  -d 'extension=801&password=801&next=/hud' -o /dev/null -w 'login:%{http_code}\n'

CSRF="$(awk '$6=="csrf_token"{print $7}' /tmp/natasterisk.jar)"
AUTH_HDR=(-H "X-CSRF-Token: ${CSRF}" -H "Content-Type: application/json" -b /tmp/natasterisk.jar)

echo "==> softphone bootstrap"
curl -fsS -b /tmp/natasterisk.jar http://localhost:18080/api/hud/softphone/bootstrap | head -c 300
echo

echo "==> hold / park (Hold ≠ Park)"
curl -fsS "${AUTH_HDR[@]}" -X POST http://localhost:18080/api/hud/dev/simulate-call -d '{}' >/tmp/sim1.json
curl -fsS "${AUTH_HDR[@]}" -X POST http://localhost:18080/api/hud/call/hold -d '{}' >/tmp/hold.json
curl -fsS -b /tmp/natasterisk.jar http://localhost:18080/api/hud/holds | tee /tmp/holds.json | grep -q hold_id
curl -fsS "${AUTH_HDR[@]}" -X POST http://localhost:18080/api/hud/dev/simulate-call -d '{}' >/tmp/sim2.json
curl -fsS "${AUTH_HDR[@]}" -X POST http://localhost:18080/api/hud/call/park -d '{}' >/tmp/park.json
curl -fsS -b /tmp/natasterisk.jar http://localhost:18080/api/hud/parking | tee /tmp/parking.json | grep -q orbit
echo "hold+park panels OK"

echo "==> external CDR API"
curl -fsS -H "Authorization: Bearer docker-dev-external-api-token" \
  "http://localhost:18080/api/v1/cdr?start=2026-01-01T00:00:00Z&end=2026-12-31T23:59:59Z" | grep -q '"status":"ok"'

echo "Smoke OK."
echo "Softphone REGISTER: open http://localhost:18080/softphone/ then:"
echo "  docker compose exec asterisk asterisk -rx 'pjsip show contacts'"
