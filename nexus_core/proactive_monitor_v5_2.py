import time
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

                        if internet_failures >= 2:
                            internet_state = "unavailable"
                        else:
                            internet_state = "unknown"

                    next_internet_check = (
                        time.monotonic() + INTERNET_INTERVAL
                    )

                save_reading(
                    system,
                    network,
                    internet_state,
                )

                cpu_event = cpu_policy.update(
                    system["cpu_percent"]
                )

                ram_event = ram_policy.update(
                    system["ram_percent"]
                )

                for component, event, message in (
                    (
                        "cpu",
                        cpu_event,
                        "CPU usage sustained high hai.",
                    ),
                    (
                        "memory",
                        ram_event,
                        "RAM usage sustained high hai.",
                    ),
                ):
                    if event == "alert":
                        details = investigate(component)
                        notification = message

                        if details:
                            notification += "\n" + details

                        print(
                            f"[{now()}] ALERT: {notification}",
                            flush=True,
                        )

                        send_notification(
                            "NEXUS SYSTEM ALERT",
                            notification,
                            urgency="normal",
                        )

                        save_event(
                            component,
                            "alert",
                            message,
                            details or None,
                        )

                        active[component] = message

                    elif event == "recovered":
                        print(
                            f"[{now()}] RECOVERED: {component}",
                            flush=True,
                        )

                        recovery_message = (
                            f"{component} normal ho gaya."
                        )

                        send_notification(
                            "NEXUS RECOVERY",
                            recovery_message,
                        )

                        save_event(
                            component,
                            "recovered",
                            recovery_message,
                        )

                        active.pop(component, None)

                # Storage / Wi-Fi / Internet still use direct rules.
                other_issues = detect_issues(
                    {
                        **system,
                        "cpu_percent": 0,
                        "ram_percent": 0,
                    },
                    network,
                    internet_state,
                )

                for component, message in other_issues.items():
                    if component not in active:
                        send_notification(
                            "NEXUS SYSTEM ALERT",
                            message,
                            urgency="normal",
                        )

                        save_event(
                            component,
                            "alert",
                            message,
                        )

                        active[component] = message

                for component in ("storage", "wifi", "internet"):
                    if (
                        component in active
                        and component not in other_issues
                    ):
                        if (
                            component == "internet"
                            and internet_state != "available"
                        ):
                            continue

                        recovery_message = (
                            f"{component} normal ho gaya."
                        )

                        send_notification(
                            "NEXUS RECOVERY",
                            recovery_message,
                        )

                        save_event(
                            component,
                            "recovered",
                            recovery_message,
                        )

                        active.pop(component, None)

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
                    f"[{now()}] Monitor error:",
                    type(exc).__name__,
                    str(exc),
                    flush=True,
                )

            elapsed = time.monotonic() - cycle_start
            time.sleep(max(0, CHECK_INTERVAL - elapsed))

    except KeyboardInterrupt:
        print("\n✅ NEXUS v5.2 stopped safely.")


if __name__ == "__main__":
    main()
