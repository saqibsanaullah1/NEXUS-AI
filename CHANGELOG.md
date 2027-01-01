# Changelog — NEXUS-AI

All notable changes to this project are documented in this file.

---

## [5.3.7] — 2027-01-01 — `v5.3.7`

### Changed
- `__version__` 5.3.6 → 5.3.7
- `__release_tag__` v5.3.6 → v5.3.7
- 80/80 tests pass (version-agnostic)

---

## [5.3.6] — 2027-01-01 — `v5.3.6`

### Added
- `/api/status` includes `version` field (from `__version__`)
- WS status message includes `version` (pass-through from /api/status)
- 30 legacy files archived (`archive/`)

### Changed
- `__version__` 5.3.0 → 5.3.6
- `__release_tag__` nexus-pm-v5.3.0 → v5.3.6
- Tests version-agnostic (regex for semver)
- 80/80 tests pass

### Docs
- CHANGELOG v5.3.4 + v5.3.5 sections added
- README v5.3.5 update (English, order, venv name)

---

## [5.3.5] — 2026-12-30 — `v5.3.5`

### Fixed (Claude P2 Audit)
- **Per-client command limit**: `MAX_COMMANDS_PER_CLIENT = 2` (per-client semaphore, no single-client starvation)
- **Global command queue bound**: `_command_slots` semaphore
- **Icon path import**: `from pathlib import Path` moved to top-level (fix icon serve crash)
- **Connection header token list**: `keep-alive, Upgrade` now accepted
- **DashboardIconRegression** test added
- 80/80 tests pass

---

## [5.3.4] — 2026-12-30 — `v5.3.4`

### Fixed (P1)
- **N-01**: Duplicate `event_id` check BEFORE state update (atomic transaction)
- **Systemd units**: consistent `venv_v5_3_prod` path + `StartLimitBurst`
- **README**: IP placeholder, `loginctl enable-linger`, MIT license reference
- **WS**: removed `?token=` query fallback (header-only auth)
- 77/77 tests pass

---

## [5.3.3] — 2026-12-30 — `v5.3.3`

### Fixed (GPT P0 Audit)
- **GPT S-01**: HTTP Content-Length validation (negative, invalid, >10KB → 400/413)
- **GPT S-02**: WebSocket handshake validation (Sec-WebSocket-Version, Key format, Connection, Path)
- **GPT R-03**: State restoration fail-safe (abort startup if `load_active_alerts` fails)
- **GPT R-02**: Atomic state + event (`set_active_alert_and_enqueue` in ONE transaction)
- Unified `OutboxFullError` class (imported from history_store)
- 77/77 tests pass

### Added
- `set_active_alert_and_enqueue()` in `history_store.py` — atomic transaction
- HTTP 413 for oversized requests, 400 for invalid/negative Content-Length
- WS handshake strict validation (version 13, key format, path `/ws`)

---

## [5.3.2] — 2026-12-30 — `v5.3.2`

### Fixed (Claude P0 Audit)
- **P0-1**: Ping loop busy-spin fix (`alive.wait(30)` → `stop.wait(30)`)
- **P0-2**: AlertPolicy state restore on startup (`cpu_policy.active`, `ram_policy.active`)
- **P0-3**: Termux `wifi_present` key (distinguishes disconnected vs absent)
- `rollback.sh`: add `v5.3.1` tag support
- 77/77 tests pass

### Added
- `wifi_present` key in `network_monitor.py` (False = Ethernet-only, None = unknown, True = present)
- `TermuxWifiAlert` test class

---

## [5.3.1] — 2026-12-30 — `v5.3.1`

**Code Identity:** `NEXUS-PM-5.3.0-DURABLE-SQLITE-OUTBOX` (no version bump in core identity)

### Added (P1 Reliability)
- **P1-C (Active state persistence)**: `monitor_state` table in `history_store` — active alerts survive restart
  - `set_active_alert()`, `clear_active_alert()`, `load_active_alerts()`
  - Startup: restore active alerts from DB; condition normal ho to downtime recovery event
- **P1-F (WebSocket hardening)**: `ws_server.py`
  - `MAX_FRAME_SIZE = 65536` (64KB frame cap)
  - `MAX_CLIENTS = 5` (concurrent client limit)
  - `PING_INTERVAL = 30`, `PONG_TIMEOUT = 15` (dead client cleanup)
- **P1-D (DB retention + WAL)**: `history_store.py`
  - `PRAGMA journal_mode=WAL`, `synchronous=NORMAL`, `busy_timeout=5000`
  - `idx_system_readings_timestamp` index
  - `cleanup_old_readings(days=30)` — called at monitor startup (graceful)
  - `migrate_auto_vacuum()` — one-time CLI migration (auto_vacuum=INCREMENTAL + VACUUM)
- **P1-A (Wi-Fi hysteresis)**: 2 consecutive disconnected samples before alert (30s)
- **P1-B (Ethernet-only suppress)**: `wifi_devices=[]` + `wifi_enabled=None` → no Wi-Fi alert
- **10 new regression tests** in `tests/test_platform_regressions.py`

### Fixed (P0 from audit)
- `ws_server.battery_info()` returns dict (was tuple → `AttributeError` on every status frame)
- Windows Wi-Fi detection: `"connected" in "disconnected"` bug → exact match
- Termux Wi-Fi detection: `<unknown ssid>` treated as connected → fix
- `rollback.sh`: v5.2 checkout fail (lock files not in tag) → checkout only code dirs
- `mobile_server` internet command: show "checking" instead of premature "Unavailable"

### Changed
- `mobile_server.py`: 3 new chat commands (`top`, `logs`/`alerts`, clean `internet` format)
- `ws_server.py`: `NEXUS_WS_HOST` env var respected (default 0.0.0.0, set to LAN IP in prod)
- `system_monitor.py`, `network_monitor.py`, `notifications.py`: cross-platform adapters (Windows 11 + Termux)
- `history_store.py`: WAL mode, retention, index, monitor_state
- `proactive_monitor_v5_3.py`: state restore at startup, persist on alert/recovery

### Dependencies
- **Zero new external dependencies** (same lock files as v5.3.0)
- `psutil==7.2.2`, `websockets==17.4`

### Tests
- **76/76 pass** (20 v5.2 + 46 v5.3 + 10 platform regressions)
- Live verified: SIGKILL crash recovery, CPU 8-core stress, Wi-Fi disconnect, internet outage, startup outbox recovery, downtime recovery

### Migration
- One-time manual: `python -c "from nexus_core.history_store import migrate_auto_vacuum; migrate_auto_vacuum()"`
- Live migration completed: 24,653 old readings deleted (51,683 → 27,088, 30-day retention)

---

## [5.3.0] — 2026-12-27 — `nexus-pm-v5.3.0`

**Code Identity:** `NEXUS-PM-5.3.0-DURABLE-SQLITE-OUTBOX`

### Added
- **Durable SQLite Outbox**: `event_outbox` table replaces process-local `deque`
- `PendingEvent.event_id` — stable UUID per transition (idempotent delivery)
- `initialize_outbox()` — additive, non-destructive schema migration
- `enqueue_event_with_status()` — idempotent insert, capacity check (`OutboxFullError`)
- `deliver_next_event()` — atomic FIFO delivery (`BEGIN IMMEDIATE` transaction)
- `deliver_pending_events()` — bounded per-cycle delivery
- `recover_pending_events()` — startup recovery with accurate partial-progress reporting
- `StartupRecoveryError` — fail-safe abort if migration/recovery fails
- `MODULE_METADATA` dict — version, release tag, code identity, compatibility baseline
- **46 integration tests** (`tests/test_monitor_v5_3_integration.py`)

### Changed
- `record_transition()` now persists durably to outbox (or retains in bounded retry buffer on transient SQLite failures)
- Notification deduplication: bounded `notified_event_ids` set + FIFO eviction
- Startup initialization: `initialize()` -> `initialize_events()` -> `initialize_outbox()` -> `recover_pending_events()` in sequence
- `main()` returns exit code `1` on startup failure (previously started loop anyway)

### Preserved (Backward Compatible)
- All v5.2 thresholds (CPU >= 85%, RAM >= 85%, Disk >= 90%)
- Alert/recovery policies (`high_checks=3`, `recovery_checks=2`)
- `detect_issues()`, `investigate()` — identical logic
- `event_store.py`, `history_store.py` — no breaking changes
- Console output format
- **20 baseline tests** (`tests/test_monitor_v5_2_integration.py`) — all pass

### Fixed (P0 from v5.2 audit)
- **Crash-safe pending events**: pending deque was process-local — crash lost unsaved events. Now persisted in SQLite `event_outbox`.
- **Atomic delivery**: insert + delete were separate. Now single `BEGIN IMMEDIATE` transaction — no duplication or loss on failure.
- **Startup recovery**: pending events from previous crash are drained before monitoring starts.

### Dependencies
- **Zero new external dependencies** (`requirements_v5_3.lock.txt` == `requirements_v5_2.lock.txt`)
- Pure Python stdlib + `psutil==7.2.2` + `websockets==17.4`

### Known Limitations (Future v5.3.1+)
- Test harness `ResourceWarning: unclosed database` in Python 3.14 (test-only, not production)
- Dynamic `history_store.DB_PATH` change at runtime not covered by tests
- No multi-process file lock (only one monitor instance recommended per DB)

---

## [5.2.0] — Baseline — `v5.2-stable`

### Features
- Proactive monitoring: CPU, RAM, Disk, Battery, Wi-Fi, Internet
- Sustained alert policy (3 checks high, 2 recovery)
- Process investigation (top 3 CPU/RAM processes)
- SQLite history (`system_readings`) + events (`system_events`)
- Native Android dashboard (WebSocket real-time + graphs + commands)
- Local Wi-Fi only (no cloud, no internet dependency)

### Known Issues (Fixed in v5.3.0)
- Pending events in process-local `deque` — lost on crash/restart
- Event delivery not atomic — possible duplication on failure
- No startup recovery of unsaved events

---

## Version History

| Tag | Version | Date | Status |
|-----|---------|------|--------|
| `v5.2-stable` | 5.2.0 | 2026-12-27 | Stable (baseline) |
| `nexus-pm-v5.3.0` | 5.3.0 | 2026-12-27 | **Current** |
