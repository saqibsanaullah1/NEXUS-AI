import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime

from nexus_core.system_monitor import get_system_status
from nexus_core.network_monitor import get_network_status
from nexus_core.internet_monitor import check_internet
from nexus_core.process_analyzer import analyze_processes
from nexus_core.notifications import send_notification
from nexus_core.alert_policy import AlertPolicy
from nexus_core.history_store import initialize, save_reading
from nexus_core.event_store import initialize_events, save_event


CHECK_INTERVAL = 15
INTERNET_INTERVAL = 120
CONFIRM_CHECKS = 2

# Event backlog is process-local; a crash/restart cannot recover unsaved entries.
MAX_PENDING_EVENTS = 1024
MAX_EVENT_WRITES_PER_CYCLE = 32


@dataclass(frozen=True)
class PendingEvent:
    timestamp: str
    component: str
    event_type: str
    message: str
    details: str | None = None


def now():
    return datetime.now().strftime("%H:%M:%S")


def detect_issues(system, network, internet_state):
    issues = {}

    if system["cpu_percent"] >= 85:
        issues["cpu"] = "CPU usage 85% se zyada hai."

    if system["ram_percent"] >= 85:
        issues["memory"] = "RAM usage 85% se zyada hai."

    if system["disk_percent"] >= 90:
        issues["storage"] = "Storage 90% se zyada bhar chuki hai."

    if not network["wifi_connected"]:
        issues["wifi"] = "Wi-Fi disconnected hai."

    # Wi-Fi disconnected hone par alag internet alert nahi.
    if (
        network["wifi_connected"]
        and internet_state == "unavailable"
    ):
        issues["internet"] = "Internet connectivity test fail hua."

    return issues


def investigate(component):
    if component not in ("cpu", "memory"):
        return ""

    try:
        report = analyze_processes(limit=3)

        key = (
            "top_cpu_processes"
            if component == "cpu"
            else "top_ram_processes"
        )

        processes = report[key]

        if not processes:
            return ""

        top = processes[0]

        print(
            f"[NEXUS] Top {component} process:",
            top["name"],
            f"PID={top['pid']}",
            flush=True,
        )

        return f"Top process: {top['name']}"

    except Exception as exc:
        print(
            "[NEXUS] Investigation error:",
            type(exc).__name__,
            flush=True,
        )

        return ""


def main():
    print("\n=== NEXUS PROACTIVE MONITOR v5.2 ===")
    print("System interval: 15 seconds")
    print("Internet interval: 120 seconds")
    print("Mode: Local / Offline-first")
    print("Stop: Ctrl+C\n", flush=True)

    active = {}
    pending = deque()
    overflow_count = 0

    cpu_policy = AlertPolicy(
        high_threshold=85,
        recovery_threshold=60,
        high_checks=3,
        recovery_checks=2,
    )
    ram_policy = AlertPolicy(
        high_threshold=85,
        recovery_threshold=70,
        high_checks=3,
        recovery_checks=2,
    )

    initialize()
    initialize_events()

    internet_state = "unknown"
    internet_failures = 0
    next_internet_check = 0

    def record_transition(component, event_type, message, details=None):
        """Record detection before I/O; attempt one notification per transition."""
        nonlocal overflow_count
        observed_at = datetime.now().isoformat(timespec="seconds")
        event = PendingEvent(observed_at, component, event_type, message, details)

        if len(pending) >= MAX_PENDING_EVENTS:
            overflow_count += 1
            print(
                f"[{now()}] CRITICAL: pending queue full; "
                f"{component}/{event_type} NOT queued (total lost={overflow_count})",
                flush=True,
            )
        else:
            pending.append(event)

        title = "NEXUS SYSTEM ALERT" if event_type == "alert" else "NEXUS RECOVERY"
        notice = message + ("\n" + details if details else "")
        try:
            send_notification(title, notice, urgency="normal")
        except Exception as exc:
            print(f"[{now()}] Notification error: {type(exc).__name__}", flush=True)

    def deliver_pending():
        """FIFO retries: stop at first failure to preserve original ordering."""
        for _ in range(MAX_EVENT_WRITES_PER_CYCLE):
            if not pending:
                return
            event = pending[0]
            try:
                save_event(
                    event.component,
                    event.event_type,
                    event.message,
                    event.details,
                    event_timestamp=event.timestamp,
                )
            except Exception as exc:
                print(
                    f"[{now()}] Monitor error: {type(exc).__name__} {exc}",
                    flush=True,
                )
                return
            pending.popleft()  # Remove only after successful SQLite commit.

    try:
        while True:
            cycle_start = time.monotonic()

            try:
                system = get_system_status()
                network = get_network_status()

                if not network["wifi_connected"]:
                    internet_state = "unknown"
                    internet_failures = 0
                    next_internet_check = 0
                elif cycle_start >= next_internet_check:
                    result = check_internet()
                    if result["internet_available"]:
                        internet_failures = 0
                        internet_state = "available"
                    else:
                        internet_failures += 1
                        internet_state = (
                            "unavailable" if internet_failures >= 2 else "unknown"
                        )
                    next_internet_check = time.monotonic() + INTERNET_INTERVAL

                try:
                    save_reading(system, network, internet_state)
                except Exception as exc:
                    # Missing one history sample must not skip alert detection.
                    print(
                        f"[{now()}] Monitor error: {type(exc).__name__} {exc}",
                        flush=True,
                    )

                # Advance both policies before any event database writes.
                cpu_event = cpu_policy.update(system["cpu_percent"])
                ram_event = ram_policy.update(system["ram_percent"])
                for component, event_type, message in (
                    ("cpu", cpu_event, "CPU usage sustained high hai."),
                    ("memory", ram_event, "RAM usage sustained high hai."),
                ):
                    if event_type == "alert":
                        details = investigate(component)
                        notice = message + ("\n" + details if details else "")
                        print(f"[{now()}] ALERT: {notice}", flush=True)
                        active[component] = message
                        record_transition(component, "alert", message, details or None)
                    elif event_type == "recovered":
                        print(f"[{now()}] RECOVERED: {component}", flush=True)
                        active.pop(component, None)
                        record_transition(
                            component, "recovered", f"{component} normal ho gaya."
                        )

                other_issues = detect_issues(
                    {**system, "cpu_percent": 0, "ram_percent": 0},
                    network,
                    internet_state,
                )
                for component, message in other_issues.items():
                    if component not in active:
                        # State advances on detection, not database write success.
                        active[component] = message
                        record_transition(component, "alert", message)

                for component in ("storage", "wifi", "internet"):
                    if component in active and component not in other_issues:
                        if component == "internet" and internet_state != "available":
                            continue
                        active.pop(component, None)
                        record_transition(
                            component, "recovered", f"{component} normal ho gaya."
                        )

                print(
                    f"[{now()}] "
                    f"CPU={system['cpu_percent']}% | "
                    f"RAM={system['ram_percent']}% | "
                    f"Disk={system['disk_percent']}% | "
                    f"Wi-Fi={'ON' if network['wifi_connected'] else 'OFF'} | "
                    f"Internet={internet_state}",
                    flush=True,
                )

            except Exception as exc:
                print(
                    f"[{now()}] Monitor error: {type(exc).__name__} {exc}",
                    flush=True,
                )

            # Attempt delivery even if this cycle's observation/processing failed.
            deliver_pending()
            elapsed = time.monotonic() - cycle_start
            time.sleep(max(0, CHECK_INTERVAL - elapsed))

    except KeyboardInterrupt:
        print("\n✅ NEXUS v5.2 stopped safely.")
        if pending or overflow_count:
            print(
                f"CRITICAL: {len(pending)} unsaved pending events at shutdown; "
                f"{overflow_count} queue overflow losses. In-memory events "
                f"are not durable across restart.",
                flush=True,
            )


if __name__ == "__main__":
    main()
