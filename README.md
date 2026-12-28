# NEXUS-AI — Local-First Proactive Monitoring System

**Version:** 5.3.0 (Durable SQLite Outbox)  
**Code Identity:** `NEXUS-PM-5.3.0-DURABLE-SQLITE-OUTBOX`  
**Release Tag:** `nexus-pm-v5.3.0`

---

## 📖 Kya Hai Yeh?

NEXUS-AI ek **offline-first, local Wi-Fi based system monitoring tool** hai jo aapke laptop/PC ke health (CPU, RAM, Disk, Battery, Wi-Fi, Internet) ko monitor karta hai aur **native Android app** ke zariye real-time dashboard dikhata hai — bina cloud ke, bina internet ke.

### Key Features

- ✅ **Real-time monitoring**: CPU, RAM, Disk, Battery, Wi-Fi, Internet
- ✅ **Sustained alert policy**: 3 consecutive high checks = alert, 2 recovery checks = recovery
- ✅ **Durable SQLite Outbox**: Pending events crash-safe hain (v5.3.0)
- ✅ **Native Android Dashboard**: WebSocket par real-time data + graphs
- ✅ **Local Wi-Fi only**: Koi cloud dependency nahi, privacy-first
- ✅ **Zero new dependencies**: Pure Python stdlib + sqlite3 + psutil + websockets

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
└─────────────────────┘

🚀 Setup
Prerequisites
Python 3.11+ (tested on 3.14.4)

Linux (Ubuntu/Debian) ya Windows/Mac (psutil support)

Android phone (same Wi-Fi network)


Installation
bash
git clone <your-repo-url> NEXUS-AI
cd NEXUS-AI

# v5.3.0 environment banao
python3 -m venv venv_v5_3
source venv_v5_3/bin/activate
pip install -r requirements_v5_3.lock.txt

# Verify
python -m nexus_core.proactive_monitor_v5_3


📦 Versions
Version	Tag	Features	Status
v5.2.0	v5.2-stable	Basic monitoring + mobile UI	Stable
v5.3.0	nexus-pm-v5.3.0	+ Durable SQLite outbox (crash-safe)	Current
Version Switching
bash
# v5.2 par wapas
bash rollback.sh v5.2-stable
source venv_v5_2/bin/activate

# v5.3 par wapas
bash rollback.sh nexus-pm-v5.3.0
source venv_v5_3_test/bin/activate


🧪 Testing
v5.3.0 Integration Tests (46 tests)
bash
python3 -I -B -S tests/test_monitor_v5_3_integration.py -v
v5.2 Baseline Tests (20 tests)
bash
python3 -I -B -S tests/test_monitor_v5_2_integration.py -v


🔒 Reliability Guarantees (v5.3.0)
Durable Outbox: Pending events SQLite event_outbox table mein persist hote hain — crash/restart par recover hote hain

Atomic Delivery: BEGIN IMMEDIATE transaction mein insert + delete — Exception ya BaseException par poora rollback

FIFO Ordering: Events original detection timestamp ke saath deliver hote hain

Idempotency: Duplicate event_id skip ho jata hai (unique index)

Fail-Safe Startup: Initialization/migration/recovery fail ho to monitoring loop start nahi hota, pending outbox rows preserve rehte hain

📁 Project Structure
text
NEXUS-AI/
├── nexus_core/
│   ├── proactive_monitor_v5_2.py       # v5.2 baseline (frozen)
│   ├── proactive_monitor_v5_3.py       # v5.3 current (durable outbox)
│   ├── system_monitor.py
│   ├── network_monitor.py
│   ├── internet_monitor.py
│   ├── process_analyzer.py
│   ├── notifications.py
│   ├── alert_policy.py
│   ├── history_store.py
│   ├── event_store.py
│   ├── mobile_server.py
│   └── ws_server.py
├── tests/
│   ├── test_monitor_v5_2_integration.py
│   └── test_monitor_v5_3_integration.py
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


📜 License
(TBD)

👤 Author
Saqib Sanaullah
