# Changelog — NEXUS-AI

All notable changes to this project are documented in this file.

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
