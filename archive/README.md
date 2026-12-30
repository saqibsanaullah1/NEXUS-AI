# Archive

Legacy files from earlier NEXUS prototypes. None of these are imported
by any active module, test, or service.

## Root-level prototypes

- `nexus_v3.py` … `nexus_v3_8_tail.py` — early exploratory prototypes
- `nexus_v4_1.py`, `nexus_v4_2.py`, `nexus_v4_3.py`, `nexus_v4_tools.py` — v4 voice/audio prototypes
- `start_nexus_v4_2.sh`, `start_nexus_v4_3.sh` — v4 voice startup scripts (WebRTC AEC setup)

## nexus_core/ prototypes

- `proactive_monitor.py` (v1), `proactive_monitor_v5_1.py` — pre-v5.2 monitors
- `voice_tools.py`, `voice_tools_v2.py`, `voice_tools_v3.py` — voice tool prototypes
- `cloud_gateway.py`, `cloud_gateway_v2.py`, `cloud_controller.py` — cloud gateway prototypes
- `continuous_monitor.py`, `diagnostic_engine.py` — continuous/diagnostic prototypes
- `decision_router.py` — decision routing prototype
- `settings_manager.py`, `test_settings_security.py` — settings prototypes

## Active files (not archived)

- `nexus_core/proactive_monitor_v5_3.py` — current monitor
- `nexus_core/proactive_monitor_v5_2.py` — frozen v5.2 baseline (imported by tests + rollback.sh)
- All active modules: `system_monitor.py`, `network_monitor.py`, `internet_monitor.py`,
  `process_analyzer.py`, `notifications.py`, `alert_policy.py`, `history_store.py`,
  `event_store.py`, `mobile_server.py`, `ws_server.py`, `assets/`

## Why archive instead of delete

Kept for historical reference. Safe to delete if history is not needed.
