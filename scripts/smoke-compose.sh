#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

echo "==> compose up"
docker compose up --build -d

echo "==> wait for api healthz"
for i in $(seq 1 60); do
  if curl -fsS "http://localhost:18080/healthz" >/tmp/natasterisk-health.json; then
    cat /tmp/natasterisk-health.json
    echo
    break
  fi
  sleep 2
  if [[ "$i" -eq 60 ]]; then
    echo "API healthz timed out" >&2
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
    await c.stop()

asyncio.run(main())
PY

echo "==> PJSIP endpoints"
docker compose exec -T asterisk asterisk -rx 'pjsip show endpoints' | head -n 40

echo "==> HUD login cookie"
curl -fsS -c /tmp/natasterisk.jar -b /tmp/natasterisk.jar \
  -X POST http://localhost:18080/hud/login \
  -d 'extension=801&password=801&next=/hud' -o /dev/null -w 'login:%{http_code}\n'

echo "==> softphone bootstrap"
curl -fsS -b /tmp/natasterisk.jar http://localhost:18080/api/hud/softphone/bootstrap | head -c 300
echo

echo "Smoke OK. Softphone REGISTER: open http://localhost:18080/softphone/ and click Register; check Asterisk with:"
echo "  docker compose exec asterisk asterisk -rx 'pjsip show contacts'"
