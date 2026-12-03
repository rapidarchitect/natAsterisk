# NationalPBX → Asterisk LTS + Python: Feature Inventory

**Date:** 2026-12-03  
**Purpose:** Thorough inventory of NationalPBX backend/core telephony behaviors for a recreation that uses **Asterisk LTS** (PJSIP, queues, parking, MOH, voicemail, ARI/AMI) plus a **Python control plane**, replacing the current Rust SIP stack (`rsipstack` B2BUA / media engine).

**Sources:** README, `docs/config/*.md`, `docs/rwi.md`, `docs/external-api.md`, `docs/national-hud-ops-runbook.md`, `config.toml.example`, `src/models/*`, `src/proxy/*`, `src/call/*`, `src/rwi/*`, `src/hud/*`, `src/console/*`.

**Legend (Asterisk mapping):**
- **Maps cleanly** — Asterisk native or thin Python config/export
- **Partial** — Asterisk base + Python orchestration / custom apps
- **Redesign** — Rust-native B2BUA/media/control; rebuild on ARI/AMI + Python

---

## Architecture snapshot (current)

```
SIP endpoints / trunks / WebRTC
        │
        ▼
┌───────────────────────────────────────────────────────────┐
│  Rust SIP Proxy (modules: acl → auth → registrar → call) │
│  Locator, trunks, routes, B2BUA sessions, RTP media      │
│  IVR / Queue / Park / Hold / Conference / Voicemail apps │
└───────────────┬───────────────────────────┬───────────────┘
                │                           │
     RWI WebSocket (/rwi/v1)      HTTP Console + HUD + External API
     AMI HTTP (/ami/v1)           SQLite/MySQL (SeaORM)
```

**Recreation target shape:**
```
PJSIP endpoints + trunks + dialplan/queues/parking/voicemail/MOH
        │
        ▼
   Asterisk LTS  ←→  ARI (primary) + AMI (events/admin)
        │
        ▼
   Python control plane (routing decisions, calendars, RWI-compat API,
                         Console/HUD backends, CDR/transcript, SipFlow-lite)
```

---

## 1. SIP proxy / registrar / auth (`src/proxy/`)

### Behaviors

| Area | Concrete behavior |
|------|-------------------|
| **Transports** | UDP/TCP/TLS SIP; WebSocket SIP (`ws_port`, `ws_handler=/ws`) for WebRTC softphones |
| **Module pipeline** | Ordered `ProxyModule`s: default `["acl","auth","registrar","call"]`; optional `presence` |
| **Realms** | `proxy.realms` — digest realm + inbound-vs-local host classification. Empty + `addr=0.0.0.0` mis-classifies carrier hosts as local |
| **Registrar** | `registrar_expires` (default 120), `max_registrar_expires` (600); Contact AoR = extension number |
| **Locator** | Where-is-user storage: `memory` (default), `database`, `http` |
| **Locator webhook** | POST on `registered` / `unregistered` / `offline` |
| **Auth backends (chained)** | `memory`, `database`, `http`, `plain`, `extension` (`nationalpbx_extensions`) |
| **Fast auth** | JWT HS256 (`proxy.jwt_auth`) and HTTP one-shot token (`token_header`) skip Digest 401/407 |
| **Auth order** | JwtAuth → HttpTokenAuth → custom → WS pre-auth registry → Digest |
| **Dialog auth cache** | Skip re-auth for in-dialog requests from same source (`dialog_auth_cache`) |
| **Media proxy** | `auto` / `all` / `none` / `nat` / `bypass` — B2BUA RTP bridge with latching |
| **NAT** | `nat_fix`, `enable_latching`, `external_ip` / `auto_external_ip` |
| **Session timers** | RFC 4028 (`session_timer`, `session_expires`) |
| **DoS / ACL** | `acl_rules` + files; `dos_*`; UA black/white lists; `ensure_user`; `frequency_limiter` |
| **Emergency** | `proxy.emergency.numbers` + `emergency_trunk` |
| **Trunk outbound REG** | `trunk_registrar` + health probes (`trunk_health`) |
| **AMI HTTP** | Not Asterisk AMI protocol — NationalPBX HTTP admin at `ami_path` (default `/ami/v1`) |

### Key config keys (`[proxy]` and friends)

```
addr, udp_port|udp_ports, tcp_port, tls_port, ws_port, ws_handler
rwi_path, ami_path
useragent, callid_suffix, realms
modules, addons
media_proxy, audio_codecs, video_codecs, codec_strategy
enable_latching, latching_probation_max_packets, nat_fix
registrar_expires, max_registrar_expires
session_timer, session_expires, rtp_timeout
generated_dir, routes_files, trunks_files, acl_files, queues_files, ivr_files
acl_rules, dialog_auth_cache, dos_*, uri_*, emergency, parking
[[proxy.user_backends]], [proxy.jwt_auth], [proxy.locator], [proxy.locator_webhook]
[proxy.http_router], [proxy.trunks.*], [[proxy.routes]], [proxy.queues.*]
```

### Asterisk mapping

| Feature | Fit | Notes |
|---------|-----|-------|
| PJSIP endpoints + auth | **Maps cleanly** | Digests, AORs, contacts; identity = extension |
| UDP/TCP/TLS/WSS | **Maps cleanly** | `pjsip.conf` transports |
| JWT / HTTP token skip-Digest | **Redesign** | Python auth middleware or custom `res_pjsip` auth; not native |
| Locator webhook | **Partial** | AMI `PeerStatus` / ARI device state + Python webhook |
| Media proxy / WebRTC↔UDP | **Maps cleanly** | Asterisk always bridges; Opus/G.711/G.729 via codecs |
| ACL / DoS | **Partial** | `acl.conf` + fail2ban / Python rate limits |
| Realms / inbound classification | **Partial** | Contexts + identify/`match` on trunks |
| Full Rust B2BUA session engine | **Redesign** | Replace with Asterisk channels + ARI bridges |

---

## 2. Extensions, users, departments (`src/models/`)

### Data models

**`nationalpbx_extensions`**
- `extension` (unique SIP username), `display_name`, `email`, `status`
- `login_disabled`, `voicemail_disabled`, `allow_guest_calls`, `hide_from_dashboard`
- `sip_password`
- Call forwarding: `call_forwarding_mode`, `call_forwarding_destination`, `call_forwarding_timeout` (5–120s, default 30)
- `registered_at`, `notes`, timestamps

**`nationalpbx_users`** (console staff, not SIP)
- `email`, `username`, `password_hash` (Argon2), MFA (`mfa_enabled`, `mfa_secret`)
- `is_active`, `is_staff`, `is_superuser`, `auth_source` (`local`/`ldap`/`enterprise`)

**`nationalpbx_departments`** + **`nationalpbx_extension_departments`** (M:N)
- `name`, `display_label`, `slug`, `color`, `manager_contact`, `metadata`

**`presence_states`**
- PK `identity`, `status`, `note`, `activity`, `last_updated`

**`unavailable_intervals`**
- Break logging: `identity`, `started_at`, `ended_at` (for Break report CSV)

**RBAC:** `nationalpbx_roles`, `nationalpbx_role_permissions` (`resource`+`action`), `nationalpbx_user_roles`

### Behaviors

- SIP username **= extension number** (AoR user part).
- Extension backend loads credentials from DB with TTL cache.
- `hide_from_dashboard`: omitted from other agents’ HUD roster; self still visible.
- Presence statuses used by HUD/queues: Idle, Busy, Ringing, Wrapup, Away, Break, DND, Offline, Lunch, Outbound, Custom.
- **Break**: skips queue hunt + direct inbound → SIP **486** (unless forwarding/voicemail). Opens/closes `unavailable_intervals`.
- Longest-idle uses in-memory `last_call_end` (reset on restart).

### Asterisk mapping

| Feature | Fit |
|---------|-----|
| Extensions as PJSIP endpoints + voicemail boxes | **Maps cleanly** |
| Departments / RBAC / MFA console users | **Redesign** (Python/DB control plane) |
| Presence + Break + idle clock | **Partial** (device state + custom AstDB/ARI + Python) |
| Call forwarding fields | **Maps cleanly** (`FollowMe` / dialplan CF) |

---

## 3. Routing / dialplan / trunks

### Static routes (`[[proxy.routes]]` / `nationalpbx_routes`)

**Evaluation:** ascending `priority`, then definition order.

**Match:** regex on SIP fields (`to.user`, `from.host`, `header.*`, `request_uri.user`, …).

**Rewrite:** e.g. NANP → E.164 `+1{2}`.

**Actions (flattened):**
| `action` | Fields | Behavior |
|----------|--------|----------|
| (local / omit) | — | Extension/locator |
| `forward` | `dest`, `select`=`rr`\|`sequential`\|`parallel`, `hash_key` | Trunk/URI |
| `reject` | `reject` status | SIP reject |
| `queue` | `queue` | ACD |
| `app` | `app`=`ivr`, `app_params.file`, `auto_answer` | IVR TOML |

Also: `source_trunks` / `source_trunk_ids`, `codecs`, `calendar_id`, `disabled`, `policy`.

**Park short-circuit:** dialing `7000` or `7001–7099` intercepts **before** routes/registrar.

**HTTP router** (`proxy.http_router`): per-INVITE webhook; responses `forward`/`reject`/`abort`/`not_handled`/`spam` with targets, strategy, record, timeouts, media_proxy, headers, extensions.

### Trunks (`[proxy.trunks.*]` / `nationalpbx_sip_trunks`)

| Field group | Keys |
|-------------|------|
| Dest | `dest`, `backup_dest`, `transport`, `outbound_proxy` |
| Auth | `username`/`password`, `register_enabled`, `register_expires`, `register_extra_headers` |
| Capacity | `max_calls`, `max_cps`, `weight` |
| Direction | `inbound`/`outbound`/`bidirectional`, `inbound_hosts` / `allowed_ips` |
| DIDs | `did_numbers` |
| Media | `codec`, `media_mode`, `video_policy` |
| Rewrites | `rewrite_hostport`, `incoming_from_user_prefix`, `incoming_to_user_prefix`, `header_rules` |
| Health | `health_check_*`, `cac_policy`, `overflow_threshold` |
| DB extras | `status`, `utilisation_percent`, `carrier`, tags/analytics JSON |

Patterns documented: Telnyx digest outbound (Contact user-part / `X-Telnyx-Username`); DIDWW IP-auth inbound (`inbound_hosts` = all POPs).

### DB route model notes

`nationalpbx_routes`: `direction`, `priority`, `selection_strategy` (`rr`/`weight`/`hash`), patterns, JSON filters/rewrites/targets, trunk FKs, `calendar_id`.

### Reload

Live without drop: trunks, routes, ACL, queues via Console / `POST /ami/v1/reload/{trunks,routes,acl}` (+ `reload/app`).

### Asterisk mapping

| Feature | Fit |
|---------|-----|
| Outbound/inbound trunks | **Maps cleanly** (PJSIP endpoints + identify) |
| Dialplan match/rewrite | **Maps cleanly** (`exten`/`Goto`/`Set(CALLERID)` / Gosub) |
| Calendar-gated routes | **Partial** (Python time engine → ARI redirect / dialplan vars) |
| HTTP dynamic router | **Partial** (ARI Stasis + Python; or AGI) — **keep as Python strength** |
| Trunk health / CAC | **Partial** (qualify + Python admission) |
| NationalPBX AMI reload HTTP | **Redesign** → Asterisk CLI/AMI `module reload` + Python config writer |

---

## 4. Queues / ACD

### Config shapes

TOML (`[proxy.queues.*]` / `queues_files`) and DB (`nationalpbx_queues.spec` JSON). Runtime `QueuePlan` in `src/call/`.

**Modes (`QueueDialMode`):**
1. **`sequential`** — ring targets one-by-one (`wait_timeout_secs` per attempt)
2. **`parallel`** — ring-all
3. **`longest_idle`** — at dial time pick **one** Idle agent with oldest/never `last_call_end`; skip Break/DND/Busy/Ringing/Wrapup/Away/Offline; then fallback

**Other fields:**
- `accept_immediately` — 200 OK before agent answer; MOH to caller
- `passthrough_ringback` — forward agent early media (requires accept_immediately for route queues)
- `hold.audio_file` / `hold.playlist` / `loop_playback` (default Mozart playlist)
- `fallback`: hangup / play-then-hangup / redirect URI / another queue
- `voice_prompts` (estimated wait, position, periodic, busy)
- Targets: SIP URIs or `skill-group:{id}` / `skillgroup:` (AgentRegistry)
- Transfer overrides: `queue:name?return_ivr=…&target=…`

### Asterisk mapping

| Feature | Fit |
|---------|-----|
| sequential / parallel (ringall) | **Maps cleanly** (`Queue` strategies) |
| longest-idle + Break filter | **Partial** — Asterisk `leastrecent`/`fewestcalls` ≠ Break-aware Idle clock; Python membership / custom penalty or ARI originate winner |
| accept_immediately + MOH | **Maps cleanly** (Answer + MusicOnHold before Queue) |
| skill groups | **Partial** (queue members + Python) |
| `return_ivr` continue-after | **Partial** (ARI Stasis resume / dialplan locals) |

---

## 5. Call parking (7001–7099) and personal hold

### Shared parking (`[proxy.parking]`, always-on feature)

| Key | Default | Behavior |
|-----|---------|----------|
| `enabled` | `true` | Master switch |
| `orbit_start`/`orbit_end` | `7001`/`7099` | Orbit slots |
| `park_extension` | `"7000"` | Catch-all = longest-parked |
| `timeout_secs` | `60` | Return to parker if session exists; **if parker gone, stay parked with MOH** (docs/HUD); slot not announced |
| `music` | silence | Optional `MediaSource` file |

**Mechanics (`ParkManager`):** first free orbit; in-memory; retrieve by orbit or longest-parked; dial-orbit short-circuit before registrar; retrieval auto-answers dialer and bridges in-process (no 302). HUD Park BYEs agent softphone (`release_agent`); RTP timeout ignored while `Parked`.

**Retrieve paths:** dial `7000`/`70xx`, RWI `call.park` / `call.park_retrieve`, Console ParkRetrieve, HUD `POST /api/hud/call/park` + take.

### Personal hold (HUD-only, no TOML)

`HoldManager`: multi-call per extension; Mozart MOH playlist; BYE agent leg; `hold_id`; list `GET /api/hud/holds`; resume `hold/answer` or `call/take` with `source=hold|park|queue`. Distinct from orbit parking.

### Asterisk mapping

| Feature | Fit |
|---------|-----|
| Orbit parking 7000/7001–7099 | **Maps cleanly** (`res_parking`, `parkedcalls`, `ParkingLot`) — align lot numbers |
| Stay-parked if parker gone | **Partial** — verify Asterisk timeout/comeback options vs NationalPBX semantics |
| HUD personal hold + detach agent | **Redesign** — not Asterisk Park; ARI hold + MOH + hangup agent channel + Python HoldManager |

---

## 6. IVR / call flow / calendars

### IVR modes

1. **Tree mode** — menus with greeting + digit `entries` + timeout actions  
2. **Sequence mode** (Console Call flow) — `[[sequence]]` + `[[keypresses]]` with required `dest_type`+`dest`  
3. **Step mode** — external HTTP step provider (`docs/ivr_step_protocol_en.md`); not editable in OSS Call flow UI  

**Sequence steps:** `play` (listen on/off), `calendar_jump`, `queue` (`max_wait_secs`, `continue_after` → `return_ivr`+`resume_index`), `forward`, `jump`.

**Keypress dest_types:** queue, submenu, SIP, repeat, hangup, …

**Files:** `config/ivr/*.toml` / `generated_ivr_dir`; route `app="ivr"` + `app_params.file`.

**Call flow editor** (`/console/flow`): projection over IVR TOML + route; needs `routes:write`+`ivr:write`; dual-writes tree fields for legacy walker.

### Shared calendars

**Tables:** `nationalpbx_calendars`, `nationalpbx_calendar_rules`.

**Rule kinds:** `date`, `date_range`, `weekdays` + `time_start`/`time_end` in calendar TZ (no single overnight rule).

**Destinations:** route (`route_forward`/`queue`/`app`/`reject`) or IVR (`ivr_transfer`/`queue`/`menu`/`voicemail`/`play`/`hangup`/`play_and_hangup`/`continue`).

**Attach:** `calendar_id` on routes; `calendar_id`/`calendar_name` on IVR (wins over legacy `business_hours`). Preloaded snapshot on route reload.

### Sounds

Filesystem SSOT (no DB): `/opt/nationalpbx/sounds`, `config/sounds`, `sounds`. Categories: ivr, hold (`moh/playlist.json`), voicemail greetings (`assignments.json`), per-ext VMS/VML (`messages/{ext}/short|long.wav`). Upload → 8 kHz mono PCM WAV.

### Asterisk mapping

| Feature | Fit |
|---------|-----|
| Classic digit menus | **Maps cleanly** (`Background`/`WaitExten`/`Goto`) |
| Sequence + calendar_jump + queue continue | **Partial** — dialplan + Python calendar service, or full ARI IVR |
| Step-mode HTTP IVR | **Partial** — AGI/ARI loop in Python (**good fit for control plane**) |
| MOH playlist | **Maps cleanly** (`musiconhold.conf`) |
| OSS Call flow UI | **Redesign** (Python generates dialplan/ARI scripts) |

---

## 7. Voicemail

### In-tree `VoicemailApp` (`src/call/app/voicemail.rs`)

- Answer → play greeting → record ≤300s → `#` or timeout stops → WAV + JSON sidecar  
- Greeting resolution: `voicemail/assignments.json` per-ext → default → `voicemail/{ext}.wav` → `voicemail/greeting.wav`  
- HUD inbox: list/play/delete scoped to logged-in mailbox  
- Softphone transfer to `voicemail:{ext}`; VMS/VML drop-messages play then hangup far end  

### Commercial submodule

`src/addons/voicemail` — **empty in this checkout**; license key `voicemail` under `[licenses]`.

### Asterisk mapping

| Feature | Fit |
|---------|-----|
| App_voicemail mailboxes + greetings | **Maps cleanly** |
| assignments.json / HUD inbox API | **Partial** — Python over Asterisk VM spool / ARI playback |
| VMS/VML live drop | **Partial** — ARI play then hangup |

---

## 8. CDR / recording / SipFlow (high level)

### CDR

- **Always-on DB:** `nationalpbx_call_records` whenever `database_url` set  
- **Optional sink `[callrecord]`:** `local` JSON / `s3` / `http` multipart / secondary `database`  
- Fields: `call_id`, direction, status, from/to, caller_name, agent, queue, dept/ext/trunk/route FKs, rewrite originals, URIs, recording_url, transcript_*, tags, `leg_timeline`, metadata, times  

### Recording (`[recording]`)

- Default enabled + `auto_start`; directions filter; allow/deny lists  
- Local WAV path + optional HTTP/S3 upload (async update of `recording_url`)  
- Stereo μ-law 8 kHz common; transcript addon converts for SenseVoice  

### SipFlow (`[sipflow]`)

- Unified SIP + inbound RTP capture; engines `flowdb` (default LSM) or sqlite  
- Local / remote / cluster (jump hash); optional upload WAV/JSONL  
- Console ladder + media reconstruct; IVR FileTrack not in SipFlow RTP (needs WAV recorder)  
- Standalone `sipflow` binary + AMI query `/ami/v1/sipflow/{flow,media}/{call_id}`  

### Transcript

- Addon `transcript` + SenseVoice CLI; console trigger + External API export  

### Asterisk mapping

| Feature | Fit |
|---------|-----|
| CDR | **Maps cleanly** (cdr_adaptive_odbc / PostgreSQL / SQLite) + Python enrich |
| MixMonitor / recording | **Maps cleanly** |
| SipFlow packet timeline | **Redesign** — HEP/Homer, sngrep, or custom PCAP; not MixMonitor |
| SenseVoice transcript | **Partial** — keep Python post-processor |

---

## 9. RWI WebSocket call control (`docs/rwi.md`)

**Path:** `proxy.rwi_path` default `/rwi/v1`  
**Auth:** Bearer/`?token=` at upgrade; scopes on `[[rwi.tokens]]`  
**Model:** async command → `command_completed` / `command_failed` by `action_id`; contexts + ownership  

### Command list

| Category | Commands |
|----------|----------|
| Session | `session.subscribe`, `unsubscribe`, `list_calls`, `attach_call`, `detach_call` |
| Call | `originate`, `answer`, `reject`, `ring`, `hangup`, `bridge`, `unbridge`, `transfer`, `transfer.attended`, `transfer.complete`, `transfer.cancel`, `hold`, `unhold`, `park`, `park_retrieve` (`unpark`), `set_ringback_source` |
| Media | `play`, `stop`, `stream_start`, `stream_stop`, `inject_start`, `inject_stop` |
| Record | `start`, `pause`, `resume`, `stop`, `mask_segment` |
| Queue | `enqueue`, `dequeue`, `hold`, `unhold`, `set_priority`, `assign_agent`, `requeue` |
| Supervisor | `listen`, `whisper`, `barge`, `takeover`, `stop` |
| SIP | `message`, `notify`, `options_ping` |
| Conference | `create`, `add`, `remove`, `mute`, `unmute`, `destroy`, `seat_replace` |

### Event categories

| Category | Events |
|----------|--------|
| Command results | `command_completed`, `command_failed` |
| Call | `incoming`, `ringing`, `early_media`, `answered`, `bridged`, `unbridged`, `transferred`, `transfer.accepted/failed`, `hangup`, `no_answer`, `busy` |
| Media | `hold.started/stopped`, `ringback.passthrough.*`, `play.started/finished`, `stream.started/stopped` |
| Recording | `started`, `paused`, `resumed`, `stopped`, `failed`, `segment_masked` |
| Queue | `joined`, `position_changed`, `agent_offered`, `agent_connected`, `left`, `wait_timeout` |
| Supervisor | `listen/whisper/barge.started`, `mode.stopped`, `takeover.completed` |
| SIP/DTMF | `message.received`, `notify.received`, `dtmf` |
| Conference | create/member join/leave/mute/destroy/error + `seat_replace.*` |

### Implementation status (as of docs)

| Area | Status |
|------|--------|
| Session, call control, play, record, queue cmds | Implemented |
| Supervisor audio mixing | Partial / TODO |
| Conference mute in mixer | Partial |
| PCM stream/inject binary WS | Stub |
| SIP MESSAGE/NOTIFY send | Stub |

**Config:** `[rwi]` max_connections, orphan_hold_secs, originate_rate_limit, contexts (`no_answer_*`), `[rwi.transfer]`, `[rwi_webhook]`, optional `[rwi.smart_routing]`.

### Asterisk mapping

| Feature | Fit |
|---------|-----|
| Originate/bridge/hold/hangup/record | **Partial** — ARI Channel/Bridge/Playback/Recording |
| Park retrieve | **Maps cleanly** + ARI |
| Queue control | **Partial** — AMI Queue* + ARI |
| Supervisor listen/whisper/barge | **Partial** — ChanSpy / ARI snoop (**strong Asterisk fit**) |
| Conference + seat_replace | **Partial** — ConfBridge + ARI |
| PCM inject/stream for AI | **Partial** — ARI externalMedia / AudioSocket |
| RWI protocol compatibility | **Redesign** — Python gateway translating RWI JSON ↔ ARI |

---

## 10. External API (`docs/external-api.md`)

Base: `{console.api_prefix}/v1` (default `/api/v1`).

| Method | Path | Scope | Behavior |
|--------|------|-------|----------|
| GET | `/cdr` | `cdr:read` | Paginated CDRs by `started_at` RFC3339 range |
| GET | `/transcripts` | `transcript:read` | Same window; transcript body or null + status |
| POST | `/click-to-call` | `call:originate` | Ring extension → dial destination → bridge; 202 + leg IDs |

Auth: `[[console.api_tokens]]` or JWT with `scopes`. OpenAPI at `/api/openapi.json` when feature enabled.

### Asterisk mapping

**Partial / Redesign** — reimplement in Python FastAPI over CDR DB + ARI originate; keep contract for CRM integrations.

---

## 11. Console vs HUD

| | **Admin Console** | **National-HUD** |
|--|-------------------|------------------|
| Paths | `/console/*`, `/api/*` (staff session) | `/hud/*`, `/api/hud/*` |
| Auth | Staff users + RBAC + CSRF; optional MFA | Extension login (`sip_password`); cookie `nationalpbx_hud_session` — **not** console staff |
| Audience | Admins/ops | Agents |
| Features | Extensions, trunks, routes, queues, calendars, call flow, sounds, CDR, SipFlow, settings, licenses, metrics | Roster, presence, softphone (JsSIP), park/hold/take, queue panel, chat/blast, voicemail inbox, VMS/VML, supervisor monitor |
| Softphone | Embedded admin phone possible | Primary WebRTC softphone + PiP |
| Supervisors | Config `[console.hud].supervisors` | Listen/whisper/barge/takeover only for listed exts |
| Data poll | N/A | ~4s HTTP poll (no WS push for roster yet) |

**HUD call APIs (prefix `/api/hud`):**  
`me`, `extensions`, `presence`, `parking`, `holds`, `queues`, `softphone/bootstrap`, `ringtones`, `call/{active,hangup,park,hold,hold/answer,take,transfer,conference/*,drop-message*,listen}`, `voicemail`, `messages`, `blast`.

### Asterisk mapping

Both UIs are **Redesign** as Python web apps; softphone can stay JsSIP → Asterisk WSS; call actions become ARI.

---

## 12. Database (SQLite / SeaORM tables of note)

| Table | Role |
|-------|------|
| `nationalpbx_users` | Console admins |
| `nationalpbx_extensions` | SIP endpoints / HUD users |
| `nationalpbx_departments` | Org units |
| `nationalpbx_extension_departments` | M:N |
| `nationalpbx_sip_trunks` | Trunk inventory |
| `nationalpbx_routes` | Console-managed routes |
| `nationalpbx_queues` | Queue specs (JSON `spec`) |
| `nationalpbx_calendars` / `nationalpbx_calendar_rules` | Shared schedules |
| `nationalpbx_call_records` | Primary CDR |
| `nationalpbx_roles` / `_role_permissions` / `_user_roles` | RBAC |
| `nationalpbx_frequency_limits` | Rate-limit state |
| `presence_states` | Presence |
| `unavailable_intervals` | Break intervals |
| `hud_messages` | Chat / blast |
| `system_notifications` | Admin notices |
| SipFlow local sqlite (separate) | `call_meta`, `sip_msgs`, `media_msgs` + `data.raw` |

Migrations run on boot (`create_db`); legacy `rustpbx_*` renamed via `rename_rustpbx_tables`.

**Config dual-store:** many runtime objects also live as TOML under `generated_dir` / `routes_files` / `trunks_files` / `queues_files` / `ivr_files` and reload independently of process restart.

---

## Cross-cutting: media, conference, AMI HTTP

- **Ringback:** `dialplan.ringback.mode` = `local` \| `passthrough` \| `auto` \| `none`  
- **Conference:** internal MCU + RWI conference cmds; softphone conference consult/merge (HUD)  
- **NationalPBX AMI HTTP** (`/ami/v1`): health, dialogs, hangup, transactions, shutdown, reload trunks/routes/acl/app, trunk_registrations, frequency_limits, sipflow query — **not** Asterisk AMI binary protocol (though `[ami].allows` IP whitelist exists for this HTTP surface)

---

## Rust-native vs Asterisk-clean summary

### Maps cleanly to Asterisk LTS

- PJSIP registration, endpoints, trunks (UDP/TCP/TLS/WSS)  
- Dialplan matching / number rewrite / outbound selection  
- Queues (sequential / ringall), MOH, Answer-before-queue  
- Parking lots with orbit-like extensions  
- App voicemail mailboxes  
- MixMonitor / CDR backends  
- ChanSpy-class supervision primitives  
- ConfBridge  
- ICE/STUN/TURN for WebRTC clients  

### Need redesign (Python control plane + ARI/AMI)

- Entire Rust SIP B2BUA + custom RTP media engine / latching / SipFlow  
- RWI JSON protocol (re-host as ARI façade)  
- JWT/HTTP one-shot REGISTER without Digest  
- Longest-idle + Break-aware hunt  
- Personal Hold (agent-detach multi-hold queue)  
- Shared calendars + Call flow sequence editor semantics  
- HTTP per-INVITE router (keep; implement in Python)  
- Console + HUD product surfaces  
- External `/api/v1/*` (reimplement)  
- SipFlow forensic SIP+RTP store  
- AgentRegistry skill-groups, seat_replace, PCM AI inject (use ARI externalMedia)  
- NationalPBX-specific AMI HTTP reload API  

### Partial (Asterisk base + custom Python)

- Queue voice prompts / position announcements  
- Calendar-gated routing  
- Trunk health / CPS CAC  
- Presence ↔ queue membership sync  
- Transcript pipeline  
- Locator registration webhooks  
- Step-mode IVR provider  

---

## Suggested recreation layering

1. **Asterisk:** PJSIP, dialplan stubs, queues, parking lot `7000`/`7001–7099`, MOH, voicemail, ConfBridge, recording.  
2. **Python:** directory (extensions/users/depts), route/trunk/queue/IVR/calendar compilers → Asterisk config or ARI Stasis apps; presence/Break; HoldManager; HTTP router; RWI-compatible WS; External API; CDR enrich; Console/HUD backends.  
3. **Replace first:** SIP stack + media path. **Preserve contracts:** RWI command/event names, External API, parking numbers, extension=username, HUD hold≠park semantics.

---

## Key file index

| Path | Why |
|------|-----|
| `config.toml.example` | Canonical knobs |
| `docs/config/02–08,12–13` | Proxy, auth, routing, queues, media, addons, SipFlow, calendars, call flow |
| `docs/rwi.md` / `rwi_events_reference_en.md` | Control protocol |
| `docs/external-api.md` | M2M API |
| `docs/national-hud-ops-runbook.md` | HUD vs park/hold ops |
| `src/proxy/{mod,auth,registrar,locator,routing,server}.rs` | SIP core |
| `src/call/{queue_config,runtime/park_manager,runtime/hold_manager,app/ivr,app/voicemail}.rs` | Apps |
| `src/models/mod.rs` + entities | Schema |
| `src/rwi/` | RWI gateway |
| `src/hud/`, `src/console/` | Agent vs admin UX |
| `src/handler/ami.rs` | Admin HTTP AMI |
