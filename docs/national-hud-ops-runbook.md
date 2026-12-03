# National-HUD ops runbook (natAsterisk)

Port of the NationalPBX HUD happy path for the Asterisk + Python stack.

## Local Compose

```bash
docker compose up --build -d
./scripts/smoke-compose.sh
```

1. Open http://localhost:18080/hud/login — extension `801` / `801`
2. Open Softphone popup — confirm REGISTER (Asterisk `pjsip show contacts`)
3. Place call to `600` (echo) or `802`
4. **Hold** uses HUD HTTP API (agent leg drops; far end MOH; ON HOLD panel)
5. **Park** uses shared orbits; PARKING panel shows line = orbit % 1000
6. Take/assign idle targets with `HUD-AUTO` auto-answer
7. Break presence skips queue hunt / inbound (486 semantics in queue policy)

## Hold ≠ Park

- Hold: private multi-call queue per extension (`HoldManager`)
- Park: shared `7001–7099` + catch-all `7000` (`ParkOverlay` + `res_parking`)

## Poll order (~4s)

me → (force idle if offline) → extensions → parking → holds → queues → messages → voicemail → ringtones
