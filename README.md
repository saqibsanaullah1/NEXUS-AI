# NEXUS-AI — Local-First Proactive Monitoring System

**Version:** 5.3.7
**Release Tags:** v5.3.7, v5.3.6, v5.3.5, v5.3.4, v5.3.3, v5.3.2, v5.3.1, nexus-pm-v5.3.0, v5.2-stable

---

## What Is This?

NEXUS-AI is an **offline-first, local Wi-Fi based system monitoring tool**. It monitors laptop/PC health (CPU, RAM, Disk, Battery, Wi-Fi, Internet) and shows it on a **native Android app** over real-time WebSocket — without cloud, without internet.

### Key Features

- **Real-time monitoring**: CPU, RAM, Disk, Battery, Wi-Fi, Internet
- **Sustained alert policy**: 3 consecutive high checks = alert, 2 recovery checks = recovery
- **Durable SQLite Outbox**: Pending events survive crashes
- **Active state persistence**: No duplicate alerts after restart; downtime recovery automatic
- **Wi-Fi hysteresis**: 2 consecutive disconnected checks (no false alert during boot)
- **Ethernet-only suppress**: No Wi-Fi alert if hardware absent
- **DB retention**: 30 days + WAL mode + auto_vacuum
- **WebSocket hardening**: Ping/pong heartbeat, 64KB frame cap, max 5 clients
- **Cross-platform**: XUbuntu + Windows 11 + Termux (Android)
- **Local Wi-Fi only**: No cloud dependency, privacy-first

---

## Architecture

### Data Flow

1. **Monitor** (Python, systemd) reads CPU/RAM/Disk/Battery/Wi-Fi/Internet every 15s
2. **Outbox** (SQLite) stores pending events for crash-safe delivery
3. **Event Store** (SQLite) persists all alerts/recoveries
4. **Mobile Server** (HTTP, port 8765) serves `/api/status`, `/api/command`
5. **WS Server** (WebSocket, port 8766) pushes real-time status + alerts
6. **Android App** connects over local Wi-Fi, shows dashboard + alerts + chat

### Components

- **Monitor**: `proactive_monitor_v5_3.py` — main loop (15s interval)
- **Outbox**: `event_outbox` table — FIFO delivery (BEGIN IMMEDIATE transaction)
- **State**: `monitor_state` table — active alerts survive restart
- **History**: `system_readings` table — 30-day retention + WAL
- **Events**: `system_events` table — all alerts/recoveries
- **Mobile API**: `mobile_server.py` — HTTP API + chat commands
- **WS API**: `ws_server.py` — WebSocket + ping/pong + frame cap

---

## Related Repo

- **Android UI**: https://github.com/saqibsanaullah1/NexusApp (Kotlin + Compose, v8.5.2)

---

## Setup

### Prerequisites

- Python 3.11+ (tested on 3.14.4)
- Linux (Ubuntu/XUbuntu), Windows 11, or Termux (Android)
- Android phone (same Wi-Fi network)

### Installation

    git clone https://github.com/saqibsanaullah1/NEXUS-AI.git
    cd NEXUS-AI

    python3 -m venv venv_v5_3_prod
    source venv_v5_3_prod/bin/activate   # Linux/macOS
    # .\venv_v5_3_prod\Scripts\activate  # Windows

    pip install -r requirements_v5_3.lock.txt

    # Test
    python -m unittest discover -s tests -v
    # Expected: 80/80 tests pass

---

## Deployment (Systemd)

Install systemd units:

    mkdir -p ~/.config/systemd/user/
    cp systemd/*.service ~/.config/systemd/user/
    systemctl --user daemon-reload
    systemctl --user enable nexus-monitor.service nexus-dashboard.service nexus-ws.service
    systemctl --user start nexus-monitor.service nexus-dashboard.service nexus-ws.service

Token setup (required for dashboard + WS):

    echo "NEXUS_MOBILE_TOKEN=$(openssl rand -hex 32)" > ~/.config/nexus.env
    echo "NEXUS_WS_HOST=<YOUR-LAPTOP-IP>" >> ~/.config/nexus.env
    chmod 600 ~/.config/nexus.env
    systemctl --user restart nexus-dashboard.service nexus-ws.service

Verify:

    systemctl --user status nexus-monitor.service nexus-dashboard.service nexus-ws.service

Note: Linux path `~/.local/share/nexus-ai/history.db` — 30 days retention.

---

## Run

### Run (Linux/XUbuntu)

    systemctl --user start nexus-monitor.service
    systemctl --user start nexus-dashboard.service   # HTTP 8765
    systemctl --user start nexus-ws.service          # WebSocket 8766

### Run (Windows 11)

    # Monitor only
    python -m nexus_core.proactive_monitor_v5_3

    # Note: mobile_server/ws_server require separate terminals or NSSM service
    python -m nexus_core.mobile_server
    python -m nexus_core.ws_server

### Run (Termux/Android)

    pkg install termux-api
    python -m nexus_core.proactive_monitor_v5_3

---

## Versions

| Tag | Version | Date | Features | Status |
|-----|---------|------|----------|--------|
| v5.2-stable | 5.2.0 | 2026-12-27 | Basic monitoring + mobile UI | Stable (baseline) |
| nexus-pm-v5.3.0 | 5.3.0 | 2026-12-27 | + Durable SQLite outbox | Stable |
| v5.3.1 | 5.3.1 | 2026-12-30 | + Reliability fixes (Wi-Fi hysteresis, DB retention, state persist) | Stable |
| v5.3.2 | 5.3.2 | 2026-12-30 | + Ping loop fix, policy state restore, Termux wifi_present | Stable |
| v5.3.3 | 5.3.3 | 2026-12-30 | + HTTP validation, WS handshake, state fail-safe, atomic state+event | Stable |
| v5.3.4 | 5.3.4 | 2026-12-30 | + Duplicate-state ordering, systemd units, header-only auth | Stable |
| v5.3.5 | 5.3.5 | 2026-12-30 | + Pong match, bounded workers, frame validation, Windows/Termux wifi_present | Stable |
| v5.3.6 | 5.3.6 | 2027-01-01 | + Version field in /api/status, archive 30 legacy files, CHANGELOG v5.3.4/v5.3.5 | Stable |
| v5.3.7 | 5.3.7 | 2027-01-01 | + __version__ 5.3.7, version-agnostic tests | **Current** |

### Version Switching

    # Back to v5.2
    bash rollback.sh v5.2-stable
    source venv_v5_2/bin/activate

    # Back to v5.3.1
    bash rollback.sh v5.3.1
    source venv_v5_3_prod/bin/activate

---

## Testing

    # All tests (80 total: 20 v5.2 + 46 v5.3 + 14 platform regressions)
    python -m unittest discover -s tests -v

    # Specific suites
    python -m unittest tests.test_monitor_v5_3_integration -v
    python -m unittest tests.test_platform_regressions -v

---

## Reliability Guarantees

### Durable Outbox

1. **Durable Outbox**: Pending events persisted in SQLite `event_outbox`
2. **Atomic Delivery**: Insert + delete in one `BEGIN IMMEDIATE` transaction
3. **FIFO Ordering**: Events delivered with original detection timestamp
4. **Idempotency**: Duplicate `event_id` skipped (unique index)
5. **Fail-Safe Startup**: If initialization, migration, or recovery fails, the loop does not start

### State & Alerts

- **Active state persistence**: Active alerts stored in `monitor_state` and restored on restart
- **Downtime recovery**: If a condition recovered while the monitor was down, recovery is emitted on restart
- **Atomic state + event**: State update and outbox insert happen in one transaction; duplicate events do not change state
- **Wi-Fi hysteresis**: 2 consecutive disconnected checks before alert (30s); recovery is immediate
- **Ethernet-only suppress**: No Wi-Fi alert when hardware is absent
- **Termux / Windows**: `wifi_present` reported by platform adapters
- **Sustained policy**: CPU/RAM alert after 3 consecutive high checks; recovery after 2 low checks

### Database

- **Retention**: 30 days, cleaned on startup
- **WAL mode** with `synchronous=NORMAL` and `busy_timeout=5000`
- **Timestamp index** for retention deletes
- **Auto-vacuum incremental** (one-time migration)

### WebSocket

- **Ping/pong**: Server pings every 30s; expects matching `nexus-ping` pong within 15s
- **Frame cap**: 64KB per frame and cumulative message size
- **Frame validation**: Client frames must be masked; reserved bits rejected; control-frame rules enforced
- **Connection limit**: Max 5 concurrent clients
- **Command workers**: Bounded thread pool (4 workers, 32 queue); queue-full returns an error
- **Auth**: `Authorization: Bearer` header only (no query-string token)

### HTTP

- **Auth**: Bearer token required
- **Content-Length validation**: Negative, invalid, or >10KB rejected (400/413)
- **JSON validation**: Must be a JSON object with a string `text` field

---

## Project Structure

    NEXUS-AI/
      nexus_core/
        proactive_monitor_v5_2.py       # v5.2 baseline (frozen)
        proactive_monitor_v5_3.py       # v5.3.5 current
        system_monitor.py               # CPU/RAM/Disk/Battery
        network_monitor.py              # Wi-Fi (nmcli/netsh/termux)
        internet_monitor.py             # DNS+HTTPS check
        process_analyzer.py             # Top CPU/RAM processes
        notifications.py                # Desktop/Windows/Termux toast
        alert_policy.py                 # Sustained high/recovery state machine
        history_store.py                # SQLite readings + monitor_state + retention
        event_store.py                  # SQLite events
        mobile_server.py                # HTTP API (port 8765) + commands
        ws_server.py                    # WebSocket server (port 8766) + hardening
      tests/
        test_monitor_v5_2_integration.py      # 20 baseline tests
        test_monitor_v5_3_integration.py      # 46 v5.3 outbox tests
        test_platform_regressions.py          # 14 cross-platform + P1/P2 tests
      requirements_v5_2.lock.txt
      requirements_v5_3.lock.txt
      rollback.sh
      CHANGELOG.md
      README.md

---

## Legacy / Archive

Older prototypes (`nexus_v3*`, `nexus_v4*`, `proactive_monitor_v5_1`,
`proactive_monitor.py`, `voice_tools*`, `cloud_*`, `continuous_monitor.py`,
`diagnostic_engine.py`, `decision_router.py`, `settings_manager.py`,
`test_settings_security.py`, `start_nexus_v4_*.sh`) are in `archive/`.
They are not imported by any active module, test, or service.

---


## Configuration

    CHECK_INTERVAL = 15          # seconds (system check)
    INTERNET_INTERVAL = 120      # seconds (internet check)
    CONFIRM_CHECKS = 2           # internet failure confirmations
    MAX_PENDING_EVENTS = 1024    # outbox capacity

Alert thresholds (AlertPolicy):
- CPU: high >= 85%, recovery < 60%, high_checks=3, recovery_checks=2
- RAM: high >= 85%, recovery < 70%, high_checks=3, recovery_checks=2
- Disk: >= 90%
- Wi-Fi: 2 consecutive disconnected samples (hysteresis)
- Internet: 2 consecutive failures

---

## License
MIT — see [LICENSE](LICENSE) file.

## Author
**Saqib Sana Ullah**
- GitHub: @saqibsanaullah1
