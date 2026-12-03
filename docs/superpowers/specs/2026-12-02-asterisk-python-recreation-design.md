# NationalPBX Recreation — Asterisk LTS + Python Design Spec

**Date:** 2026-12-02  
**Status:** Draft for review  
**Product:** NationalPBX backend telephony + National-HUD  
**Target stack:** Asterisk **24 LTS** (current LTS as of 2026-11) + **Python 3.12+** control plane  
**Source of truth for behavior:** this repository’s current Rust NationalPBX + HUD docs/APIs

---

## 1. Purpose

Produce a Cursor-ready recreation blueprint so a later implementation can rebuild **NationalPBX call backend behavior** and the **National-HUD agent workspace** without the current Rust SIP/media stack.

This is a **behavioral recreation**, not a line-for-line port. Telephony media and SIP move to Asterisk. Application logic, HUD contracts, presence, chat/blast, personal hold, and ops APIs move to Python.

### Success criteria

1. An agent can sign in to `/hud`, open the softphone, place/receive calls, Hold / Park / Transfer / Conference / Voicemail, and see roster + ON HOLD / PARKING / QUEUE update on the ~4s poll.
2. Inbound DIDs answer through IVR → queue/extension with calendars, MOH, and voicemail equivalent to today’s fixtures.
3. Park orbits `7001–7099` + catch-all `7000`, personal Hold (multi-call, agent detach), and take/assign (`HUD-AUTO`) match current HUD semantics.
4. External integrators can use a documented JSON control surface (RWI-compatible subset) and `/api/v1` CDR + click-to-call.
5. Docker Compose brings up Asterisk + Python API + coturn + Postgres/SQLite for local demos.

### Non-goals (v1)

- Full admin **console UI** parity (`/console/*` pages, flow editor, wholesale, licenses, ACME UI).
- SipFlow ladder / FlowDB capture engine.
- SenseVoice / offline transcript addon.
- Commercial addon submodules (`contact-center-commercial`, etc.).
- Cluster / multi-node home-proxy.
- Exact Rust RWI binary PCM media WebSocket (v1 uses Asterisk ExternalMedia / ARI play/record where needed).

Admin needs in v1 are covered by a **minimal ops API + seed config**, not the full console SPA.

---

## 2. Locked decisions

| Topic | Choice | Rationale |
|-------|--------|-----------|
| Asterisk series | **24 LTS** (track latest 24.x) | Current LTS; 4-year support window |
| SIP stack in Asterisk | **PJSIP** only (no `chan_sip`) | Supported path for WebRTC + trunks |
| Control API | **ARI** primary; AMI only for ops/reload where ARI lacks coverage | Matches programmable PBX model |
| Python web framework | **FastAPI** + Uvicorn | Async, OpenAPI, WebSockets |
| DB | **PostgreSQL** preferred; SQLite allowed for single-node demos | SeaORM tables map cleanly; Postgres for multi-worker |
| Softphone | Keep **JsSIP** WebRTC client pattern; register to Asterisk WSS | Preserves HUD softphone UX |
| HUD transport | REST + cookie auth + CSRF; **~4s poll** (no WS push in v1) | Match current contract |
| Config language | YAML/TOML for app; Asterisk `.conf` generated from DB/files | Operators edit app config; dialplan generated |
| Dialplan ownership | Thin static dialplan + **Stasis** apps for IVR/queue/hold/park retrieve/supervisor | Custom Hold ≠ Asterisk local hold |
| Personal Hold | Custom Python + ARI bridges (not `ChanSpy`/`Park()` alone) | Agent BYE + far-end MOH + multi-call queue |
| Shared Park | Asterisk **res_parking** orbits aligned to `7001–7099`, catch-all `7000`, with Python metadata overlay for HUD | Prefer native park; HUD metadata in Python |
| Queues | Asterisk `app_queue` for sequential/ringall; **longest-idle** via Python agent selection before Queue/Originate | Matches Break + idle clock semantics |
| Repo layout | New top-level tree `asterisk-python/` in this repository; this spec lives in `docs/superpowers/specs/` | Avoid breaking the current Rust product during build-out |
| Phasing | Four delivery phases (see §12) | System is multi-subsystem; one mega-PR is unsafe |

---

## 3. Approaches considered

### A — Asterisk-native dialplan heavy (rejected as primary)

**Idea:** Encode IVR, queues, park, hold, transfers mostly in dialplan + `app_queue` / `Park` / `VoiceMail`. Python only serves HUD HTML/JSON.

| Pros | Cons |
|------|------|
| Fast first dial-tone | Personal Hold + agent detach + take/assign are awkward |
| Less Python call-state code | Longest-idle + Break gates fight QueueMember state |
| | Hard to keep HUD session_id / ownership model |

### B — Python owns almost all call state via ARI Stasis (viable, heavier)

**Idea:** Every call enters Stasis immediately. Python bridges, MOH, queues, park slots, conferences.

| Pros | Cons |
|------|------|
| Closest to current Rust `CallController` | Reimplements parking/queue reliability |
| Maximum control | More failure modes; slower to harden |

### C — Hybrid (recommended)

**Idea:** Asterisk owns SIP/WebRTC/RTP, native parking, ConfBridge, VoiceMail, basic Queue. Python owns HUD, presence, personal Hold, longest-idle selection, IVR Stasis, RWI façade, CDR export, config generation.

| Pros | Cons |
|------|------|
| Uses Asterisk strengths | Two sources of truth unless carefully bordered |
| Recreates HUD-critical custom behaviors | Need sync layer (ARI events → Python state) |
| Incremental delivery | Mapping docs required (this spec) |

**Recommendation: Approach C.**

---

## 4. Target architecture

```
┌─────────────────────────────────────────────────────────────┐
│ Browser                                                      │
│  /hud (+ popup) ──poll──► FastAPI HUD API                    │
│  /hud/softphone (JsSIP) ──WSS SIP──► Asterisk PJSIP WebRTC  │
└───────────────┬─────────────────────────────┬───────────────┘
                │ HTTP/JSON                   │ RTP / DTLS-SRTP
                ▼                             ▼
┌──────────────────────────┐     ┌────────────────────────────┐
│ nationalpbx-py (FastAPI) │◄───►│ Asterisk 24 LTS            │
│  - HUD auth/API          │ ARI │  - PJSIP endpoints/trunks  │
│  - Presence / chat/blast │ AMI │  - Parking 7000–7099       │
│  - HoldManager           │     │  - Queues / ConfBridge     │
│  - IVR Stasis apps       │     │  - VoiceMail / MOH         │
│  - RWI WS façade         │     │  - MixMonitor recordings   │
│  - Config generator      │     │  - WebRTC transport        │
│  - CDR / click-to-call   │     └────────────────────────────┘
└──────────┬───────────────┘
           │
           ▼
   PostgreSQL (or SQLite)
   extensions, presence, hud_messages,
   unavailable_intervals, call_records,
   routes/trunks/queues metadata
```

### Process topology (Compose)

| Service | Role |
|---------|------|
| `asterisk` | Telephony |
| `api` | FastAPI control plane + static HUD |
| `coturn` | TURN for softphone ICE |
| `db` | Postgres (optional SQLite bind-mount for demos) |
| `redis` (optional) | Presence/pub-sub if multi-worker API |

---

## 5. Feature inventory → Asterisk/Python mapping

| Current NationalPBX capability | Recreation home | Notes |
|--------------------------------|-----------------|-------|
| SIP UDP/TCP/TLS/WSS | Asterisk PJSIP | Realms → `endpoint`/`aor` domain; pin public identity |
| Registrar + digest | PJSIP auth + AOR contacts | Softphone REGISTER via WSS |
| JWT / HTTP token fast auth | Deferred or custom `res_pjsip` auth hook | v1: digest only for softphone |
| Extensions DB | Python models + generate `pjsip_wizard`/`pjsip.conf` fragments | Fields from `nationalpbx_extensions` |
| Trunks (IP-auth inbound, digest outbound) | PJSIP trunks + identify | DIDWW `inbound_hosts` → `identify` match |
| Routes / dial patterns | Python router → dialplan/`Goto`/Stasis start | NANP 10-digit → E.164 rewrite preserved |
| IVR sequence + keypresses | Python Stasis IVR app | Preserve `dest_type` + `dest` TOML semantics |
| Shared calendars | Python evaluate at IVR/route time | Port `calendar/evaluate` rules |
| Queues sequential / parallel | `app_queue` strategies | Map targets to QueueMembers |
| Queues longest-idle | Python picks one Idle agent, then Originate/Queue | Use `last_call_end` memory clock |
| Break → 486 / skip hunt | Python presence gate before dial | Log `unavailable_intervals` |
| Shared parking 7001–7099 / 7000 | `res_parking` + Python metadata | HUD Line = `orbit % 1000` |
| Personal Hold + agent detach | Python HoldManager + ARI MOH bridge + hangup agent | **Not** softphone local hold |
| Take/assign hold|park|queue | Python originate to target; `HUD-AUTO` callerid | Auto-answer in softphone JS |
| Blind transfer | ARI redirect / `Transfer` / REFER | Softphone double-click + API |
| Conference consult/merge | ConfBridge + Python consult state | Softphone single JsSIP session |
| Supervisor listen/whisper/barge/takeover | ChanSpy / ConfBridge coach / bridge replace | Supervisors list in config |
| Voicemail | `app_voicemail` + Python mailbox API | HUD list/play/delete scoped |
| Drop VMS/VML clips | ARI Playback then hangup far end | Files under `messages/{ext}/` |
| MOH Mozart playlist | Asterisk MOH class from `sounds/moh` | Loop while Held/Parked |
| RTP timeout ignore while held/parked | Disable silence kill on those bridges | Critical for PSTN |
| CDR | Asterisk CDR/CEL → Python normalize → DB + `/api/v1/cdr` | Stable `call_id` |
| Recording | MixMonitor / ARI recording | WAV path in CDR |
| RWI JSON WS | FastAPI WS mapping to ARI | Subset first (see §9) |
| External click-to-call | Python originate via ARI | Scope `call:originate` |
| HUD chat / blast | Python + `hud_messages` table | 365-day purge; blast TTL 5 min |
| Presence Online/Lunch/Break/Away/Outbound/Custom | Python PresenceManager | Pumpkin timer via `break_since` |
| hide_from_dashboard | Extension flag | Filter `/api/hud/extensions` |
| Softphone bootstrap | `/api/hud/softphone/bootstrap` | Returns sip_password + ICE/WS |
| Ringtone catalog | Filesystem + selected id | Global ring on softphone |
| Console admin UI | Out of scope v1 | Minimal CRUD API instead |
| SipFlow / transcript | Out of scope v1 | — |

---

## 6. National-HUD contract (must preserve)

Reference implementations: `src/hud/`, `templates/hud/`, `static/js/hud.js`, `static/js/softphone/`, `docs/national-hud-ops-runbook.md`, `docs/national-hud-agent-tips.md`.

### 6.1 Pages

| Path | Behavior |
|------|----------|
| `GET/POST /hud/login` | Extension + SIP password; popup `national-hud` (~⅓ width); set HttpOnly cookie `nationalpbx_hud_session` |
| `POST/GET /hud/logout` | Clear cookie; presence → Offline |
| `GET /hud` | Stacked workspace |
| `GET /hud/softphone` | Softphone popup/PiP page |

### 6.2 Auth / CSRF

- Cookie `nationalpbx_hud_session` = `{extension}:{expires_unix}:{hmac}`; HMAC key = app `session_secret` with domain prefix `hud-session:`; TTL **12h**; `HttpOnly; SameSite=Lax; Path=/`; `Secure` when TLS / `X-Forwarded-Proto: https`.
- Also accept `Authorization: Bearer <same token>` (softphone/popout).
- HUD cookie **not** reused as admin/console session. `CC_PHONE_AUTH_SECRET` SIP token injector is a **separate** mechanism from the HUD cookie.
- Mutations require CSRF (`csrf_token` cookie ↔ `X-CSRF-Token` header) via the same pattern as `csrf_guard` / `api.js`. **Exempt:** GET/HEAD/OPTIONS, login/logout, and requests already authenticated with Bearer.
- Unauth HTML → redirect `/hud/login?next=…` (`next` must start with `/hud`, not `//`). Unauth JSON / `Accept: application/json` → **401**.
- Login checks `extensions.sip_password` (constant-time); rejects `login_disabled`.

### 6.3 JSON API (`console.api_prefix` default `/api` → `/api/hud/*`)

Envelope: `{ "status": "ok"|"error", "data"?: ..., "message"?: ... }`.

| Method | Path | Request | Success notes |
|--------|------|---------|---------------|
| GET | `/api/hud/me` | — | Self `HudExtensionCard` |
| GET | `/api/hud/extensions` | — | Card array (hide_from_dashboard filtered) |
| POST | `/api/hud/presence` | `{ status, note? }` | Maps Online→Idle; Lunch/Outbound/Custom→Away detail; Custom `note` ≤8 |
| GET | `/api/hud/parking` | — | `HudParkingRow[]` |
| GET | `/api/hud/holds` | — | Own-extension `HudHoldRow[]` only |
| GET | `/api/hud/queues` | — | Merged waiting/ringing/talking |
| GET | `/api/hud/sessions/{session_id}/owned` | — | `{ owned: bool }` |
| GET | `/api/hud/softphone/bootstrap` | — | SIP password + WS/ICE (see §8.4) |
| GET | `/api/hud/ringtones` | — | `{ files:[{id,label}], selected }` |
| GET | `/api/hud/ringtone/{file}` | — | `audio/wav` |
| GET | `/api/hud/call/active` | — | `{ session_id, active }` |
| POST | `/api/hud/call/hangup` | `{ session_id? }` | `message: "hangup requested"` |
| POST | `/api/hud/call/park` | `{ session_id? }` | `message: "parked"`; wait ≤800ms for orbit else 409 |
| POST | `/api/hud/call/hold` | `{ session_id? }` | `message: "held"`; wait ≤800ms else 409 |
| POST | `/api/hud/call/hold/answer` | `{ hold_id }` | Same bridge path as take-hold |
| POST | `/api/hud/call/take` | `{ source, id, target_extension? }` | `{ session_id, source, target_extension, auto_answer }`; originate wait ≤25s |
| POST | `/api/hud/call/transfer` | `{ session_id?, target }` | Blind; no self; `voicemail:{ext}` OK |
| POST | `/api/hud/call/conference/consult` | `{ session_id?, target }` | `{ consultation_call_id, conf_phase: "consulting" }` |
| POST | `/api/hud/call/conference/merge` | `{ session_id? }` | `{ conf_phase: "conferenced" }` |
| POST | `/api/hud/call/conference/cancel` | `{ session_id? }` | `message: "consultation canceled"` |
| GET | `/api/hud/call/drop-messages` | — | `{ short, long }` file-exists flags for `messages/{ext}/{short\|long}.wav` |
| POST | `/api/hud/call/drop-message` | `{ session_id?, which }` | `which`: `short`\|`long`; play then disconnect |
| POST | `/api/hud/call/listen` | `{ extension, mode? }` | `mode`: `listen`\|`whisper`\|`barge`\|`takeover`; `{ supervisor_session_id, mode }` |
| GET | `/api/hud/voicemail` | — | `{ messages: [...] }` |
| GET/DELETE | `/api/hud/voicemail/{id}` | — | WAV / `{ message: "deleted" }` |
| GET | `/api/hud/messages` | `?peer=&limit=` | `HudChatMessage[]` (`id, from, to, body, kind, ts`) |
| POST | `/api/hud/messages` | `{ to, body }` | One DM; body max **2000**; rate **30/min/ext** → 429 |
| POST | `/api/hud/blast` | `{ body }` | Insert `to="*"` + fan-out online peers; no rate limit; `{ recipients, messages }` |

### 6.4 Card / panel DTOs

**Extension card** (`HudExtensionCard`):

```json
{
  "extension": "801",
  "display_name": "Alice",
  "online": true,
  "status": "idle",
  "presence": "idle",
  "break_since": null,
  "engaged_did": null,
  "call_since": null,
  "idle_since": 1730000000,
  "call_direction": null,
  "session_id": null,
  "is_self": true,
  "is_supervisor": true
}
```

`status`: `offline` | `idle` | `in_call` | `on_hold`  
`call_direction`: `inbound` | `outbound` | `internal`  
Card colors: inbound orange, outbound green, inter-office purple; non-online pumpkin; logout grey; idle-since orange at ≥10 minutes.

**Parking row:** `line`, `parked_secs`, `parker`, `caller_name`, `caller_number`, `session_id`  
**Hold row:** `hold_id`, `held_secs`, `holder`, `caller_name`, `caller_number`, `session_id`  
**Queue row:** `queue_id`, `wait_secs`, `caller_name`, `caller_number`, `session_id`, `state` (`waiting`|`ringing`|`talking`) — merge by session keeping higher rank.

### 6.5 Behavioral rules (non-negotiable)

1. **Hold ≠ Park.** Hold is private multi-call queue per extension; Park is shared orbits.
2. Softphone Hold/Park **release the agent leg** so the roster card returns idle; far end hears looping MOH. Softphone Hold uses the HUD HTTP API — **not** local JsSIP hold.
3. Park timeout: re-bridge to parker if still up; if softphone gone, **stay parked** (no hangup).
4. Take/assign: omit target = self; idle registered targets get caller id / header **`HUD-AUTO`** for auto-answer.
5. Live transfer cannot target self; `voicemail:{own-ext}` allowed.
6. Supervisor modes only for configured `[console.hud] supervisors`; listen/whisper attach to **agent** leg; takeover keeps customer; listener must be Idle+registered; target InCall/OnHold; ring wait ≤25s.
7. Break skips queue hunt and direct inbound (486) unless forwarding set. `queue_eligible` = Idle only.
8. Chat retention 365 days (daily purge); blast orange 5 minutes (include active blasts for late login); blasts not in CHAT; max five chat tabs client-side (`localStorage` keys `national-hud-chat-tabs:{ext}` / `national-hud-chat-tabs-v2`).
9. HUD poll **~4s** order: me → (if Offline, POST presence idle once) → extensions → parking → holds → queues → messages → voicemail unread → ringtones. Softphone voicemail inbox polls **~8s**. No roster/chat WebSocket push in v1.
10. HTTP **409** when HoldManager/ParkManager slot not ready within ~800ms (client may retry park once).
11. Online for cards = SIP registered **or** soft-online (presence not Offline). Parked/personally held sessions do **not** paint the agent card.
12. Conference consult/merge state machine phases: `consulting` → `conferenced` (cancel returns to active). Single JsSIP dialog throughout.

### 6.6 UI layout requirements

Stacked column (not side rail): title → status bar → dialer/action bar → Blast strip → roster (6×6 lock) → CHAT → ON HOLD → PARKING → QUEUE.  
Panel height locks: Blast 3 rows; CHAT ~3 messages + 3-line composer; ON HOLD 2; PARKING/QUEUE 4.  
Softphone controls: row1 Answer/Hold/Park; row2 Mute/Reject/Voicemail; Transfer; Conference (+ Merge/Cancel while consulting).  
Login popup name `national-hud` (~⅓ width); softphone `national-hud-softphone` (~400×820); PiP only when HUD is a normal tab.  
Port existing templates/JS where practical; visual parity over redesign. Font: Source Sans 3.

---

## 7. Asterisk configuration blueprint

### 7.1 Modules (minimum)

`res_pjsip*`, `res_http_websocket`, `res_ari*`, `res_stasis*`, `res_parking`, `app_queue`, `app_confbridge`, `app_voicemail`, `res_musiconhold`, `app_mixmonitor`, `chan_bridge_media`, `res_rtp_asterisk`, plus codecs **opus, g722, ulaw, alaw** (match current softphone/trunk allowlists; strip WebRTC-only video from PSTN legs).

### 7.2 PJSIP

- One endpoint per extension; `webrtc=yes` for softphone endpoints; `rtp_symmetric`, `rewrite_contact`, `force_rport`.
- Trunk endpoints: IP identify for inbound carriers; outbound auth for Telnyx-style credential trunks.
- Transports: UDP (carrier port — keep **15060** option for AWS parity), WSS for softphone.
- Dial normalization: accept `NXXNXXXXXX`, `1NXXNXXXXXX`, `+1…` → trunk E.164.

### 7.3 Parking

```ini
[general]
parkext = 7000
parkpos = 7001-7099
context = parkedcalls
parkingtime = 60
comebacktoorigin = yes
; When origin gone, do not destroy — configure/follow with Python so call stays parked
```

Python must reconcile Asterisk park events with HUD metadata (parker name/extension, CID). If native `comebacktoorigin` hangs up when origin missing, Python park timeout handler overrides to keep MOH bridge.

### 7.4 MOH

Class `national` from `sounds/moh/*.wav` playlist (Mozart tracks shipped today). Use for Queue hold, Park, and Personal Hold.

### 7.5 Queues

Generate `queues.conf` members from DB. Strategies:

| NationalPBX mode | Asterisk / Python |
|------------------|-------------------|
| `sequential` | Python linear dial of members in configured order (timeout per target), not Asterisk `rrmemory` |
| `parallel` | Asterisk Queue `strategy=ringall` |
| `longest_idle` | Python selects one Idle winner from `last_call_end`, then ARI Originate to that agent |

### 7.6 VoiceMail

Mailbox per extension; HUD API lists files under spool; delete removes file. Unread blink driven by API flag + softphone play.

### 7.7 ARI applications

| Stasis app name | Responsibility |
|-----------------|----------------|
| `national-ivr` | Sequence play, DTMF keypress, calendar jump, queue handoff |
| `national-hold` | Personal hold bridge + MOH + resume/take |
| `national-agent` | Softphone feature hooks if needed |
| `national-supervisor` | Listen/whisper/barge/takeover |
| `national-rwi` | External control sessions |

Inbound DID dialplan example:

```
exten => _X.,1,NoOp(DID ${EXTEN})
 same => n,Stasis(national-ivr,${EXTEN})
 same => n,Hangup()
```

---

## 8. Python control plane design

### 8.1 Package layout (proposed)

```
asterisk-python/
  pyproject.toml
  README.md
  docker-compose.yml
  asterisk/
    Dockerfile
    conf/          # base conf + templates
  app/
    main.py
    settings.py
    db/
    models/
    api/
      hud/
      v1/
      admin_min/
    services/
      asterisk_ari.py
      presence.py
      hold_manager.py
      park_overlay.py
      queue_policy.py
      ivr_engine.py
      calendar.py
      cdr.py
      config_gen.py
    rwi/
    static/        # ported hud.js, softphone
    templates/hud/
  tests/
  docs/
```

### 8.2 Core services

**ARI client:** connect, subscribe, originate, hangup, bridges, MOH, playback, recording, continueInDialplan. Reconnect with backoff.

**PresenceManager:** in-memory + DB mirror; statuses Online/Idle, Lunch, Break, Away, Outbound, Custom(≤8); `last_call_end`; Break opens/closes `unavailable_intervals`.

**HoldManager:** multi-slot per extension; create on Hold; destroy on answer/take/far hangup; ignore RTP timeout.

**ParkOverlay:** map Asterisk parking space → HUD row fields; park API parks far channel, hangs agent, stores meta.

**QueuePolicy:** Break filter; longest-idle pick; expose queue rows for HUD (waiting + ringing/talking from active calls).

**IvrEngine:** load TOML/YAML IVR definitions compatible with `tests/fixtures/ivr/nationalpbx/` (`dest_type` required on keypresses).

**ConfigGen:** write PJSIP/queue/parking fragments atomically and `asterisk -rx 'module reload …'` / ARI reload.

### 8.3 Data model (v1 tables)

Port/adapt:

- `extensions` (from `nationalpbx_extensions`) including `hide_from_dashboard`, forwarding, `sip_password`
- `departments`, `extension_department`
- `hud_messages` (`direct`|`blast`)
- `unavailable_intervals`
- `presence` (optional persistence)
- `call_records` (normalized CDR)
- `sip_trunks`, `routing_rules`, `queues` metadata (or file-backed with DB index)
- `users` / RBAC only if minimal admin auth needed

Migrations: Alembic.

### 8.4 Softphone bootstrap

`GET /api/hud/softphone/bootstrap` returns:

```json
{
  "status": "ok",
  "data": {
    "extension": "801",
    "display_name": "Alice",
    "sip_password": "***",
    "ws_path": "/ws",
    "ice_servers_path": "/iceservers",
    "ice_servers": [{ "urls": ["turn:…"], "username": "…", "credential": "…" }]
  }
}
```

Asterisk WSS URL must be reachable from the browser (same host reverse-proxy or explicit ICE/WSS endpoints).

---

## 9. RWI façade (phase 2, contract preserved)

Keep path `/rwi/v1`, Bearer token scopes, async `action_id` → `command_completed` / `command_failed`.

**v1 subset (must):**

- `call.originate`, `call.answer`, `call.hangup`, `call.bridge`
- `call.transfer`, `call.hold` (maps to personal hold semantics when from HUD integration), `call.park`, `call.park_retrieve`
- `queue.enqueue`, `queue.dequeue`, `queue.assign_agent`
- `conference.create|add|remove|mute|destroy`
- Events: `call.incoming`, `call.state`, `call.hangup`, DTMF, bridge events

**Defer:** binary PCM inject WebSocket, full supervisor parity beyond HUD listen API.

Implementation: translate actions to ARI; do not reintroduce Rust CallController.

---

## 10. External API (phase 2)

Preserve `/api/v1`:

| Endpoint | Scope |
|----------|-------|
| `GET /api/v1/cdr` | `cdr:read` |
| `GET /api/v1/transcripts` | `transcript:read` (stub 501 until transcript exists) |
| `POST /api/v1/click-to-call` | `call:originate` |

Auth: static API tokens and/or JWT HS256 with `scopes`. Time range RFC3339 `start`/`end`, `limit`/`offset`.

---

## 11. Security requirements

- Strong `session_secret` / ARI password / PJSIP secrets via env; never commit.
- HUD ownership checks on hangup/hold/park/transfer/conference/drop-message.
- Hold take only for own `hold_id`; park/queue shared.
- Voicemail paths basename-sanitized; mailbox-scoped.
- DM rate limits; blasts unlimited.
- Supervisors list config-only.
- CSRF on HUD mutations.
- Separate ARI bind to localhost / private network; FastAPI proxies control.

---

## 12. Delivery phases

### Phase 0 — Skeleton

Compose: Asterisk 24 + FastAPI hello + coturn + DB. One extension registers via JsSIP softphone page. Echo/bridge test call.

### Phase 1 — HUD MVP telephony

Login/session/CSRF; roster + presence; softphone bootstrap; inbound/outbound via trunk fixtures; hangup; personal Hold; shared Park; take/assign; MOH; card colors/timers.

### Phase 2 — Contact-center path

IVR Stasis + calendars; queues (sequential/parallel/longest-idle); Break gates; voicemail + drop messages; conference consult/merge; supervisor listen modes; CDR + click-to-call; RWI subset.

### Phase 3 — Ops hardening

Config generation reload; break report CSV; ringtone admin API; minimal admin CRUD; Playwright HUD smoke (port `e2e/console/tests/hud-*.spec.js`); load/soak notes; AWS listen-port 15060 docs.

Each phase ends with: automated tests green + Docker smoke path from `docs/national-hud-ops-runbook.md` happy path.

---

## 13. Testing strategy

| Layer | Tooling | Coverage |
|-------|---------|----------|
| Unit | pytest | Presence, longest-idle pick, IVR script parse, calendar evaluate, DTO serializers |
| ARI integration | pytest + test Asterisk container | Hold/park/take, originate, MOH bridge |
| HUD API | httpx AsyncClient | Auth, CSRF, ownership 403, supervisor 403, 409 races |
| Browser | Playwright | Login popup skip under webdriver; softphone; hold/park panels |
| Regression vs Rust | Contract tests | Golden JSON fixtures from current `/api/hud/*` shapes |

Port behavioral assertions from `src/hud/m6_tests.rs` and HUD CI (`tools/hud-ci.sh`) into pytest/Playwright.

---

## 14. Compatibility & migration notes

- Keep HUD URL paths and cookie name so existing bookmarks/docs work.
- Extension seed `801`/`802` (not 701/702) to avoid park orbit collision.
- Prefer importing IVR TOML fixtures under `tests/fixtures/ivr/nationalpbx/` unchanged.
- Recording/CDR paths can differ; `/api/v1/cdr` field names should match `docs/external-api.md`.
- Do not attempt dual-run of Rust SIP + Asterisk on the same UDP port in one Compose project.

---

## 15. Open risks

1. **Park timeout when origin gone** — Asterisk default may hang up; Python must enforce “stay parked”.
2. **Personal Hold with agent BYE** — must keep PSTN leg alive (MOH + no RTP timeout).
3. **WebRTC ↔ PSTN codec/DTMF** — Opus/G.711/telephone-event negotiation and early media ringback.
4. **Longest-idle vs QueueMember pause** — Python selection must not race Asterisk queue.
5. **Single JsSIP session conference** — consult/merge must re-use one dialog like today.
6. **ARI event loss on reconnect** — reconcile active channels on resubscribe.

---

## 16. Implementation handoff

After this spec is approved:

1. Write an implementation plan under `docs/superpowers/plans/2026-12-02-asterisk-python-recreation.md` using the writing-plans skill (Phase 0 tasks first).
2. Execute Phase 0 in `asterisk-python/` without removing the Rust binary.
3. Keep this document updated when HUD contracts change on `main`.

**Companion inventory (subsystem detail + Asterisk mapping legend):**  
[`2026-12-03-asterisk-python-recreation-inventory.md`](./2026-12-03-asterisk-python-recreation-inventory.md)

**Primary references for implementers:**

- `docs/national-hud-ops-runbook.md`
- `docs/national-hud-agent-tips.md`
- `docs/config/00-overview.md` … `13-call-flow.md`
- `docs/rwi.md`, `docs/external-api.md`
- `src/hud/*.rs`, `templates/hud/*`, `static/js/hud.js`, `static/js/softphone/*`
- `tests/fixtures/ivr/nationalpbx/`
- Asterisk 24 docs: PJSIP, ARI, Parking, Queues, ConfBridge, VoiceMail, MOH

---

## 17. Approval checklist

- [ ] Scope (backend + HUD; console deferred) accepted
- [ ] Approach C (hybrid Asterisk + Python) accepted
- [ ] Asterisk 24 LTS + FastAPI + JsSIP accepted
- [ ] HUD API/DTO/behavior freeze accepted
- [ ] Phased delivery accepted
- [ ] Ready for implementation plan

---

## Appendix A — Presence label mapping

| HUD dropdown | Stored / API `presence` | Card treatment |
|--------------|-------------------------|----------------|
| Online | `idle` | Blue (self) / deep blue (others) |
| Lunch | `lunch` (Away detail) | Pumpkin + timer |
| Break | `break` | Pumpkin + timer; skip hunt / inbound 486 |
| Away | `away` | Pumpkin + timer |
| Outbound | `outbound` (Away detail) | Pumpkin + timer |
| Custom (≤8 chars) | custom string (Away detail) | Pumpkin + timer |
| (logout) | `offline` | Grey |

Login forces Idle/Online. `break_since` set for all non-online statuses that show the pumpkin timer.

## Appendix B — Error status cheatsheet

| Case | HTTP |
|------|------|
| Missing/invalid HUD session (JSON) | 401 |
| CSRF failure | 403 |
| Foreign session / other extension hold | 403 |
| Non-supervisor listen | 403 |
| Extension login disabled / no SIP password | 403 / 409 |
| Hold/park slot not ready (~800ms) | 409 |
| Listen while busy / idle target | 409 |
| DM rate limit (30/min) | 429 |
| Invalid time range on `/api/v1` | 400 |
