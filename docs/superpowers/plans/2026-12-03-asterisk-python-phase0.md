# Phase 0 — Container Skeleton Implementation Plan

> **For agentic workers:** Use subagent-driven-development. Steps use checkbox syntax.

**Goal:** Bring up Asterisk 24 + FastAPI + Postgres + coturn via Compose with one JsSIP softphone registration and a health gate.

**Architecture:** Hybrid Approach C — Asterisk owns SIP/WebRTC; FastAPI owns control plane stubs.

**Tech Stack:** Asterisk 24 LTS, Python 3.12, FastAPI, Uvicorn, PostgreSQL 16, coturn, Docker Compose.

## Global Constraints

- Asterisk 24 LTS + PJSIP only (no chan_sip)
- ARI primary control; FastAPI proxies ARI (ARI not exposed publicly)
- Host HTTP **18080**, SIP UDP **15060**, TURN **3478**
- Seed extensions **801** / **802** (passwords = extension)
- Park orbits **7001–7099**, catch-all **7000**
- Compose service DNS: `asterisk`, `api`, `db`, `coturn`

### Task 1: Relocate specs + README

- [x] Move design/inventory under `docs/superpowers/specs/`
- [x] Write root README with compose quickstart

### Task 2: Compose + Asterisk + API skeleton

- [ ] `docker-compose.yml`, `.env.example`
- [ ] `asterisk/Dockerfile` + base conf (PJSIP, ARI, parking, MOH, dialplan Stasis stub)
- [ ] FastAPI app with `/healthz`, settings, DB ping
- [ ] coturn config

### Task 3: Softphone smoke

- [ ] Seed PJSIP endpoints 801/802
- [ ] Static softphone page (JsSIP) at `/softphone/`
- [ ] Echo/bridge dialplan for extension-to-extension

### Task 4: Gate

- [ ] `scripts/smoke-compose.sh`: healthz, ARI from api container, document REGISTER check
