# NEXUS-AI — Project Status & Continuation Notes

> **Purpose:** This file is the persistent handover record for NEXUS-AI. Update it whenever code, architecture, tests, decisions, or known limitations change. At the start of a future session, read this file first and continue from the recorded state instead of repeating the full audit.
>
> **Last reviewed:** 2026-12-26  
> **Repository path (developer machine):** `~/NEXUS-AI`  
> **Status:** Evidence-based snapshot; not a claim that the whole project is complete.


> **Archive notice (v5.3.5+):** Legacy prototypes are now in `archive/`.
> Paths below that reference `nexus_v3*`, `nexus_v4*`, `voice_tools*`,
> `cloud_*`, `continuous_monitor.py`, `diagnostic_engine.py`,
> `decision_router.py`, `settings_manager.py`, `test_settings_security.py`,
> `proactive_monitor.py`, `proactive_monitor_v5_1.py`, and
> `start_nexus_v4_*.sh` are historical. Their current location is `archive/`.
> Active entry point: `nexus_core/proactive_monitor_v5_3.py`.
---

## 1. Project direction

NEXUS-AI is intended to become a personal assistant across the laptop, phones, and V-SOL router, with:

- Cloud-first AI capability, but provider-independent routing (planned providers include OpenAI, Kimi/Moonshot, Anthropic, and local Ollama).
- Local/offline fallback for appropriate tasks.
- Voice interaction in Urdu and English.
- Laptop/network monitoring and proactive alerts.
- Privacy-first diagnostics and explicit user approval before sensitive cloud sharing or consequential actions.
- Budget-aware cloud usage.

The current implementation is a collection of working modules and multiple historical engine scripts. Do not assume every module is connected to the active entry point.

## 2. Repository structure observed

Top-level items observed in the user's terminal:

```text
__pycache/
audio/
backups/
core/
engines/
models/
nexus_core/
tests/
nexus_v3.py
nexus_v3_1.py
nexus_v3_2.py
nexus_v3_3.py
nexus_v3_4.py
nexus_v3_5.py
nexus_v3_6.py
nexus_v3_7.py
nexus_v3_8.py
nexus_v3_8_paced.py
nexus_v3_8_tail.py
nexus_v4_1.py
nexus_v4_2.py
nexus_v4_3.py
nexus_v4_tools.py
nexus_live.py
nexus_live.py.before_audio_fix
start_nexus_v4_2.sh
start_nexus_v4_3.sh
test_realtime.py
test_realtime_voice.py
```

Important note: multiple versions and backups exist. Before changing startup behavior, establish which script is the intended active entry point. Do not delete old versions or perform broad cleanup without approval.

## 3. Verified realtime voice architecture

### Active engine inspected
`nexus_v4_3.py` (642 lines at last inspection).

Imports:

```python
from nexus_core.voice_tools_v3 import TOOLS, execute_voice_tool
```

Realtime session configuration observed:

- OpenAI Realtime WebSocket.
- Model configured as `gpt-realtime-2.1-mini`.
- Audio input/output PCM at 24 kHz.
- Input transcription configured with `whisper-1`.
- Output voice configured as `marin`.
- Server VAD enabled, with interruption support.
- Tools registered using `TOOLS`, with `tool_choice: auto`.
- Bluetooth output checks and AEC audio device checks are present in the engine.
- The engine has audio playback/interruption handling and truncation synchronization code.

### Function-call flow observed in `nexus_v4_3.py`

On `response.done`, the engine:

1. Reads completed function-call items from `response.output`.
2. Extracts `name`, `call_id`, and `arguments`.
3. Parses JSON arguments.
4. Calls `execute_voice_tool(name, arguments)`.
5. Sends a `conversation.item.create` event containing `function_call_output` and the matching `call_id`.
6. Sends `response.create` after processing the calls.

This confirms the function-call execution path exists in code. It does **not** yet prove successful live execution against the Realtime service.

### Tools registered through `nexus_core/voice_tools_v3.py`

`TOOLS` is composed of base tools plus two v3 tools:

| Tool | Functionality | Last known state |
|---|---|---|
| `get_laptop_performance` | CPU, RAM, disk, battery | Implemented in base voice tools |
| `get_wifi_status` | Wi-Fi adapter and connection state | Implemented in base voice tools |
| `get_internet_status` | DNS + HTTPS connectivity check | Implemented in v3 |
| `get_recent_performance` | Local performance history summary | Implemented in v3 |

`get_recent_performance` accepts `minutes`, defaults to 30, and clamps it to 5–1440.

Internet check is a connectivity test, not a download/upload speed test.

### Important voice integration gaps

- The session instruction text explicitly tells the assistant to call tools for laptop performance and Wi-Fi questions. It should also explicitly describe when to call internet-status and performance-history tools.
- Invalid JSON arguments currently fall back to `{}` in the realtime handler. Prefer rejecting malformed arguments with a structured tool error.
- Add defensive exception handling around tool execution in the realtime event loop so an unexpected exception cannot terminate the voice loop.
- No dedicated automated test file for realtime tool dispatch was present in the last `find tests nexus_core ...` output.
- Live Realtime tool execution has not been verified in this audit. It may incur API usage and requires credentials/audio setup; do not run without user approval.

## 4. Voice tool implementation details

### `nexus_core/voice_tools.py`

Base tools use:

```python
from nexus_core.system_monitor import get_system_status
from nexus_core.network_monitor import get_network_status
```

The base tool executor returns JSON for laptop performance and Wi-Fi status and catches exceptions, returning a generic diagnostic failure and exception type.

### `nexus_core/voice_tools_v3.py`

Imports the base tools and adds:

- `check_internet` from `nexus_core.internet_monitor`
- `get_summary` from `nexus_core.history_summary`

It handles internet and history tools, then delegates other names to the base executor.

### Two system-status implementations exist

- `core/system/status.py`: basic OS, CPU thread count, total RAM, available RAM, using `/proc/meminfo`.
- `nexus_core/system_monitor.py`: detailed live CPU, RAM, disk, battery readings using `psutil`.

The realtime base voice tools use `nexus_core.system_monitor`, not `core/system/status.py`.

**Recommendation:** Consider a single documented system-monitor interface later. Do not merge or replace modules until imports, callers, and tests have been checked.

## 5. Local voice pipeline (separate from Realtime voice)

A separate local pipeline was inspected:

```text
Microphone
  -> pw-record (48 kHz)
  -> ffmpeg conversion (16 kHz mono)
  -> whisper.cpp CLI (Urdu forced language)
  -> core/commands/processor.py
  -> local system-status response
```

Relevant files:

- `core/voice/controller.py`
- `core/commands/processor.py`
- `core/system/status.py`
- `engines/whisper.cpp/`

This local path is distinct from `nexus_v4_3.py`'s OpenAI Realtime voice path. The command processor uses basic keyword matching; it is not a general LLM reasoning engine.

Potential improvements to assess:
- Automatic Urdu/English language handling.
- Unique/temporary recording paths and concurrency protection.
- Better command routing and tests.

## 6. Monitoring, diagnosis, history, and events

Relevant modules observed:

- `nexus_core/system_monitor.py`
- `nexus_core/diagnostic_engine.py`
- `nexus_core/alert_policy.py`
- `nexus_core/continuous_monitor.py`
- `nexus_core/proactive_monitor.py`
- `nexus_core/proactive_monitor_v5_1.py`
- `nexus_core/proactive_monitor_v5_2.py`
- `nexus_core/history_store.py`
- `nexus_core/event_store.py`
- `nexus_core/history_summary.py`
- `nexus_core/notifications.py`
- `nexus_core/internet_monitor.py`
- `nexus_core/network_monitor.py`

### Proactive Monitor v5.2

Files:
- `nexus_core/proactive_monitor_v5_2.py` — 284 lines at last count.
- `tests/test_monitor_v5_2_integration.py` — 438 lines at last count.

Features observed in code:

- System checks every 15 seconds; internet checks every 120 seconds.
- CPU alert threshold 85%, recovery threshold 60%.
- RAM alert threshold 85%, recovery threshold 70%.
- Requires repeated high/recovery samples to avoid reacting to a single spike.
- Internet failure requires two failed checks.
- Wi-Fi disconnect changes internet state to unknown and resets failure count.
- History-write failures do not suppress alert detection.
- SQLite event persistence and retry queue.
- Duplicate alerts are avoided while an issue remains active.
- Notification exceptions are caught.
- Pending event queue is in memory, bounded to 1024 entries; up to 32 writes per cycle.
- On Ctrl+C, pending/overflow warnings are printed.

Known limitation: events still in the in-memory queue can be lost after abrupt process crash/reboot. The Ctrl+C warning does not make the queue durable.

### Test evidence

The following command passed at last run:

```bash
python3 -I -B -S tests/test_monitor_v5_2_integration.py -v
```

Result: **20 tests passed** (`Ran 20 tests ... OK`).

This is good deterministic test evidence, but it is not proof of long-duration reliability on real hardware.

## 7. History storage

- `nexus_core/history_store.py` stores system readings in SQLite at:
  `~/.local/share/nexus-ai/history.db`
- `nexus_core/event_store.py` stores system events in SQLite.
- `nexus_core/history_summary.py` summarizes readings over a requested time range, including CPU/RAM/disk averages and peaks, Wi-Fi disconnects, and internet-unavailable samples.

Check schema migrations, concurrent access, retention/cleanup policy, and backup behavior in a future audit.

## 8. Settings and cloud privacy gates

### Settings

`nexus_core/settings_manager.py` stores settings at:

`~/.config/nexus-ai/settings.json`

Last observed defaults:

```json
{
  "cloud": {
    "enabled": false,
    "require_approval": true,
    "share_diagnostics": false,
    "monthly_budget_usd": 0.0
  },
  "monitoring": {
    "enabled": true,
    "system_interval_seconds": 15,
    "internet_interval_seconds": 120
  }
}
```

`load_settings()` merges known keys with defaults and falls back to defaults for invalid JSON/types. `save_settings()` writes JSON and applies mode `0600`, but the inspected implementation did not show schema/type validation or atomic replacement. These should be reviewed before relying on settings for security-sensitive policy.

### Cloud control and gateway

Files:
- `nexus_core/cloud_controller.py`
- `nexus_core/decision_router.py`
- `nexus_core/cloud_gateway.py`
- `nexus_core/cloud_gateway_v2.py`

Observed behavior:

- `CloudPolicy` requires cloud enabled, user approval, internet available, and budget available.
- `decision_router.py` routes known issues to local diagnosis; unknown or three-or-more issues can become a cloud candidate when cloud is enabled.
- `cloud_gateway.py` prepares a restricted diagnostic payload containing only numeric CPU/RAM/disk percentages and allowed issue-component names. It excludes personal names, files, network identifiers, environment variables, and process command lines.
- Dry-run path reports whether a request is ready for review; it does not send an API request.
- `cloud_gateway_v2.py` requires strict cloud-enabled and diagnostic-sharing settings, per-request approval, and a budget gate.

**Important:** `monthly_budget_usd` exists in settings, but no verified spending tracker was found in the inspected code. The v2 gateway deliberately sets `budget_available=False`; cloud requests therefore remain blocked. No actual cloud diagnostic API call was implemented/verified.

**Important distinction:** `decision_router.py` is a diagnostic local-vs-cloud routing policy. It is not yet a general AI model/provider router for OpenAI, Kimi, Anthropic, or Ollama.

## 9. Provider integration audit evidence

A recursive grep was run excluding `.venv`, `engines`, `__pycache__`, `.wav`, and `.bak` for:

```text
AsyncOpenAI|OpenAI\(|anthropic|ollama|kimi|moonshot|base_url|chat/completions|responses.create|websocket|api.openai.com
```

The results showed direct OpenAI Realtime WebSocket usage in multiple historical engine scripts and backups.

No application-code matches were found for:
- Anthropic
- Kimi/Moonshot
- `base_url`
- Chat Completions
- Responses API
- `AsyncOpenAI` / `OpenAI(` SDK construction

Ollama may be installed locally, but this search did not identify a NEXUS application adapter. Do not interpret this as proof that Ollama itself is not installed.

## 10. Test inventory and test caveats

Last observed test files:

```text
tests/test_monitor_v5_2_integration.py
nexus_core/test_settings_security.py
```

The settings security script is a standalone assertion-based script, not a `unittest.TestCase` suite.

This command found zero unittest tests and must **not** be reported as a passing test:

```bash
python -m unittest nexus_core.test_settings_security -v
```

The standalone script did pass when run as:

```bash
PYTHONPATH="$PWD" ./.venv/bin/python -B -S nexus_core/test_settings_security.py
```

Observed output confirmed default cloud disabled, approval required, diagnostic sharing disabled, cloud request blocked, and no OpenAI API request sent.

Do not confuse a smoke test with a full automated test suite.

## 11. Current known gaps / recommended priorities

Priority order proposed from the last audit:

1. **Realtime tool reliability tests**
   - Test tool dispatch without contacting OpenAI.
   - Test all four tools, malformed arguments, unknown tools, tool exceptions, and multiple calls.
2. **Realtime event-loop hardening**
   - Reject malformed arguments instead of silently using `{}`.
   - Catch unexpected tool exceptions and return structured errors.
   - Verify response sequencing and duplicate call handling.
3. **Prompt/tool policy alignment**
   - Add explicit instructions for internet and history tool use.
4. **Proactive event durability**
   - Replace or back the in-memory retry queue with durable storage/outbox semantics.
5. **Settings hardening**
   - Validate schema/types and use atomic file replacement; test permissions and corruption cases.
6. **Provider-independent AI router**
   - Define provider interface, capability mapping, timeouts, retries, fallback policy, and safe secret handling.
7. **Cloud budget/spend tracking**
   - Implement verified accounting before enabling cloud requests.
8. **Architecture cleanup**
   - Identify the single active entry point and document the relationship between legacy scripts, local voice, and realtime voice.
   - Consider consolidating duplicate system-status interfaces only after dependency analysis.

Do not enable cloud sharing or perform live API tests without explicit user approval.

## 12. Working rules for future sessions

1. Read this file first.
2. Ask what feature or issue the user wants to work on next.
3. Inspect only the relevant files and tests; do not repeat a full repository audit unless the architecture has materially changed or the user requests it.
4. Before editing, show the proposed change and identify affected files.
5. Preserve existing behavior unless a change is explicitly agreed.
6. Make small, reversible changes.
7. Run focused tests first, then relevant regression tests.
8. Update this file after every meaningful change with:
   - date,
   - files changed,
   - behavior added/changed,
   - tests/commands run and exact result,
   - known limitations,
   - next recommended step.
9. Never mark a feature “verified” merely because code exists. Distinguish:
   - **Implemented in code**
   - **Unit/integration tested**
   - **Live-tested**
   - **Not verified**
10. Do not invent an overall completion percentage. Use evidence and a component-by-component status.

## 13. Change log

### 2026-12-26 — Initial audit snapshot

- Created this continuation record from the user's shared terminal output and previously inspected project code.
- Confirmed `nexus_v4_3.py` imports `TOOLS` and `execute_voice_tool` from `nexus_core.voice_tools_v3`.
- Confirmed the realtime handler parses function-call arguments, executes tools, sends `function_call_output` using `call_id`, and requests a follow-up response.
- Confirmed four tool definitions are registered: laptop performance, Wi-Fi, internet connectivity, and recent performance history.
- Confirmed two separate voice paths exist: local Whisper/keyword pipeline and OpenAI Realtime voice.
- Recorded the 20 passing v5.2 monitor integration tests and the passing standalone settings-security smoke test.
- Recorded cloud/provider routing and event-queue durability gaps described above.
- **No project source code was modified as part of this audit snapshot.**

---

## 14. Update template

Append a new entry to the change log after each meaningful development:

```markdown
### YYYY-MM-DD — Short change title

- **Files changed:**
- **What changed:**
- **Tests/commands run:**
- **Exact result:**
- **Remaining risks/limitations:**
- **Next step:**
```
