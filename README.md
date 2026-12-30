# NEXUS-AI — Local-First Proactive Monitoring System

**Version:** 5.3.1 (Audit Fixes + P1 Reliability)
**Code Identity:** `NEXUS-PM-5.3.0-DURABLE-SQLITE-OUTBOX`
**Release Tags:** `v5.3.1`, `nexus-pm-v5.3.0`, `v5.2-stable`

---

## 📖 Kya Hai Yeh?

NEXUS-AI ek **offline-first, local Wi-Fi based system monitoring tool** hai jo aapke laptop/PC ke health (CPU, RAM, Disk, Battery, Wi-Fi, Internet) ko monitor karta hai aur **native Android app** ke zariye real-time dashboard dikhata hai — bina cloud ke, bina internet ke.

### Key Features

- ✅ **Real-time monitoring**: CPU, RAM, Disk, Battery, Wi-Fi, Internet
- ✅ **Sustained alert policy**: 3 consecutive high checks = alert, 2 recovery checks = recovery
- ✅ **Durable SQLite Outbox**: Pending events crash-safe hain
- ✅ **Active state persistence**: Restart ke baad duplicate alert nahi, downtime recovery automatic
- ✅ **Wi-Fi hysteresis**: 2 consecutive disconnected checks (boot/restart false alert nahi)
- ✅ **Ethernet-only suppress**: Wi-Fi hardware na hone par alert nahi
- ✅ **DB retention**: 30 days + WAL mode + auto_vacuum
- ✅ **WebSocket hardening**: Ping/pong heartbeat, 64KB frame cap, max 5 clients
- ✅ **Cross-platform**: XUbuntu + Windows 11 + Termux (Android)
- ✅ **Local Wi-Fi only**: Koi cloud dependency nahi, privacy-first

---

## 🏗️ Architecture

```text
┌─────────────────────┐       WebSocket (Local Wi-Fi)       ┌──────────────────────┐
│  Python Monitor     │ ───────────────────────────────────> │  Android App (UI)    │
│  (Laptop/PC)        │                                      │  (Phone)             │
│                     │                                      │                      │
│  - proactive_monitor│                                      │  - Live gauges       │
│  - SQLite outbox    │                                      │  - Performance graph │
│  - Alert policy     │                                      │  - Alerts history    │
│  - Notifications    │                                      │  - Commands (Chat)   │
└─────────────────────┘                                      └──────────────────────┘
         │
         ▼
┌─────────────────────┐
│  SQLite DB          │
│  ~/.local/share/    │
│  nexus-ai/history.db│
│                     │
│  - system_readings  │
│  - system_events    │
│  - event_outbox     │
│  - monitor_state    │
└─────────────────────┘
🔗 Related Repo
Android UI: NexusApp — Native Android dashboard (Kotlin + Compose, v8.5.2)

🚀 Setup
Prerequisites
Python 3.11+ (tested on 3.14.4)

Linux (Ubuntu/XUbuntu), Windows 11, or Termux (Android)

Android phone (same Wi-Fi network)

Installation
bash
git clone https://github.com/saqibsanaullah1/NEXUS-AI.git
cd NEXUS-AI

python3 -m venv venv
source venv/bin/activate   # Linux/macOS
# .\venv\Scripts\activate  # Windows

pip install -r requirements_v5_3.lock.txt

# Test
python -m unittest discover -s tests -v
# Expected: 76/76 tests pass
Run (Linux/XUbuntu)
bash
# Systemd services (production)
systemctl --user start nexus-monitor.service
systemctl --user start nexus-dashboard.service   # HTTP 8765
systemctl --user start nexus-ws.service          # WebSocket 8766
Run (Windows 11)
powershell
# Monitor only
python -m nexus_core.proactive_monitor_v5_3

# Note: mobile_server/ws_server require separate terminals or NSSM service
python -m nexus_core.mobile_server
python -m nexus_core.ws_server
Run (Termux/Android)
bash
pkg install termux-api
python -m nexus_core.proactive_monitor_v5_3
📦 Versions
Tag	Version	Date	Features	Status
v5.2-stable	5.2.0	2026-12-27	Basic monitoring + mobile UI	Stable (baseline)
nexus-pm-v5.3.0	5.3.0	2026-12-27	+ Durable SQLite outbox	Stable
v5.3.1	5.3.1	2026-12-30	+ Audit fixes + P1-A/B/C/D/F	Current
Version Switching
bash
# v5.2 par wapas
bash rollback.sh v5.2-stable
source venv_v5_2/bin/activate

# v5.3.1 par wapas
bash rollback.sh v5.3.1
source venv_v5_3_prod/bin/activate
🧪 Testing
bash
# All tests (76 total: 20 v5.2 + 46 v5.3 + 10 platform regressions)
python -m unittest discover -s tests -v

# Specific suites
python -m unittest tests.test_monitor_v5_3_integration -v
python -m unittest tests.test_platform_regressions -v
🔒 Reliability Guarantees
v5.3.0 (Durable Outbox)
Durable Outbox: Pending events SQLite event_outbox table mein persist

Atomic Delivery: BEGIN IMMEDIATE transaction mein insert + delete

FIFO Ordering: Events original detection timestamp ke saath deliver

Idempotency: Duplicate event_id skip (unique index)

Fail-Safe Startup: Initialization/migration/recovery fail ho to loop start nahi hota

v5.3.1 (Audit Fixes + P1 Reliability)
P0 audit fixes: battery_info() dict return, Windows/Termux Wi-Fi parsing, rollback.sh fix

P1-A: Wi-Fi alert 2 consecutive disconnected checks (30s) — boot/restart false alert band

P1-B: Ethernet-only PCs suppress Wi-Fi alerts (no WiFi devices = no alert)

P1-C: Active alert state DB mein persist (monitor_state table) — restart ke baad downtime recovery

P1-D: DB retention 30 days + WAL mode + timestamp index + auto_vacuum

P1-F: WebSocket ping/pong (30s), 64KB frame cap, max 5 clients

📁 Project Structure
text
NEXUS-AI/
├── nexus_core/
│   ├── proactive_monitor_v5_2.py       # v5.2 baseline (frozen)
│   ├── proactive_monitor_v5_3.py       # v5.3.1 current (durable outbox + P1)
│   ├── system_monitor.py               # CPU/RAM/Disk/Battery (cross-platform)
│   ├── network_monitor.py              # Wi-Fi (nmcli/netsh/termux)
│   ├── internet_monitor.py             # DNS+HTTPS check
│   ├── process_analyzer.py             # Top CPU/RAM processes
│   ├── notifications.py                # Desktop/Windows/Termux toast
│   ├── alert_policy.py                 # Sustained high/recovery state machine
│   ├── history_store.py                # SQLite readings + monitor_state + retention
│   ├── event_store.py                  # SQLite events
│   ├── mobile_server.py                # HTTP API (port 8765) + commands
│   └── ws_server.py                    # WebSocket server (port 8766) + hardening
├── tests/
│   ├── test_monitor_v5_2_integration.py      # 20 baseline tests
│   ├── test_monitor_v5_3_integration.py      # 46 v5.3 outbox tests
│   └── test_platform_regressions.py          # 10 cross-platform + P1 tests
├── requirements_v5_2.lock.txt
├── requirements_v5_3.lock.txt
├── rollback.sh
├── CHANGELOG.md
└── README.md
🛠️ Configuration
python
CHECK_INTERVAL = 15          # seconds (system check)
INTERNET_INTERVAL = 120      # seconds (internet check)
CONFIRM_CHECKS = 2           # internet failure confirmations
MAX_PENDING_EVENTS = 1024    # outbox capacity
Alert thresholds (AlertPolicy):

CPU: high ≥ 85%, recovery < 60%, high_checks=3, recovery_checks=2

RAM: high ≥ 85%, recovery < 70%, high_checks=3, recovery_checks=2

Disk: ≥ 90%

Wi-Fi: 2 consecutive disconnected samples (hysteresis)

Internet: 2 consecutive failures

📜 License
(TBD)

👤 Author
Saqib Sana Ullah

GitHub: @saqibsanaullah1
