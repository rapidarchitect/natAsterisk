# Phase 0 — Container Skeleton Implementation Plan

> Status: **complete** (merged to `main` via PR #1). Follow-on cleanup/docs/tests on later branches.

**Goal:** Bring up Asterisk LTS + FastAPI + coturn via Compose with JsSIP softphone registration path and a health gate.

**Architecture:** Hybrid Approach C — Asterisk owns SIP/WebRTC; FastAPI owns control plane.

**Tech Stack:** Asterisk LTS (verified 23.5.x image), Python 3.12, FastAPI, Uvicorn, SQLite demo / optional Postgres, coturn, Docker Compose (host networking).

## Global Constraints

- PJSIP only (no chan_sip)
- ARI primary control
- Host HTTP **18080**, SIP UDP **15060**, TURN **3478**, ARI **8088**
- Seed extensions **801** / **802**
- Park orbits **7001–7099**, catch-all **7000**

### Task 1: Relocate specs + README

- [x] Move design/inventory under `docs/superpowers/specs/`
- [x] Write root README with compose quickstart

### Task 2: Compose + Asterisk + API skeleton

- [x] `docker-compose.yml`, `.env.example`
- [x] `asterisk/Dockerfile` + base conf
- [x] FastAPI app with `/healthz`, settings, DB
- [x] coturn config

### Task 3: Softphone smoke

- [x] Seed PJSIP endpoints 801/802
- [x] Static softphone page at `/softphone/`
- [x] Echo dialplan (`600`) + extension dial

### Task 4: Gate

- [x] `scripts/smoke-compose.sh`: healthz + ARI + HUD login + hold/park + CDR
