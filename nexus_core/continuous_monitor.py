import time
from datetime import datetime

from nexus_core.system_monitor import get_system_status
from nexus_core.network_monitor import get_network_status
from nexus_core.internet_monitor import check_internet
from nexus_core.diagnostic_engine import diagnose
from nexus_core.notifications import send_notification
from nexus_core.process_analyzer import analyze_processes


CHECK_INTERVAL = 15
INTERNET_INTERVAL = 120
CONFIRM_CHECKS = 2


def timestamp():
    return datetime.now().strftime("%H:%M:%S")


def main():
    print("\n=== NEXUS CONTINUOUS MONITOR v1 ===")
    print("Mode: Offline local monitoring")
    print("System checks: every 15 seconds")
    print("Internet checks: every 120 seconds")
    print("Stop: Ctrl+C\n", flush=True)

    active_issues = {}
    issue_counts = {}

    internet = {
        "internet_available": True
    }

    next_internet_check = 0

    try:
        while True:
            started = time.monotonic()

            system = get_system_status()
            network = get_network_status()

            if started >= next_internet_check:
                internet = check_internet()
                next_internet_check = (
                    time.monotonic() + INTERNET_INTERVAL
                )

            issues = diagnose(system, network, internet)

            current_issues = {
                issue["component"]: issue
                for issue in issues
            }

            for component, issue in current_issues.items():
                issue_counts[component] = (
                    issue_counts.get(component, 0) + 1
                )

                if (
                    issue_counts[component] >= CONFIRM_CHECKS
                    and component not in active_issues
                ):
                    print(
                        f"\n[{timestamp()}] WARNING: "
                        f"{issue['message']}"
                    )
                    print(
                        f"Suggestion: "
                        f"{issue['recommendation']}",
                        flush=True
                    )

                    details = issue["message"]

                    if component in ("cpu", "memory"):
                        try:
                            analysis = analyze_processes(limit=3)

                            key = (
                                "top_cpu_processes"
                                if component == "cpu"
                                else "top_ram_processes"
                            )

                            processes = analysis[key]

                            if processes:
                                print(
                                    "[NEXUS] Top processes:",
                                    flush=True
                                )

                                for proc in processes:
                                    usage = (
                                        f"{proc['cpu_percent']}% CPU"
                                        if component == "cpu"
                                        else f"{proc['ram_mb']} MB RAM"
                                    )

                                    print(
                                        f"  {proc['name']} "
                                        f"(PID {proc['pid']}): {usage}",
                                        flush=True,
                                    )

                                top = processes[0]
                                details += (
                                    f"\nTop process: {top['name']}"
                                )

                        except Exception as exc:
                            print(
                                "[NEXUS] Process analysis failed:",
                                type(exc).__name__,
                                flush=True,
                            )

                    send_notification(
                        "NEXUS SYSTEM ALERT",
                        details + "\n" + issue["recommendation"],
                        urgency="normal",
                    )

                    active_issues[component] = issue

            for component in list(active_issues):
                if component not in current_issues:
                    print(
                        f"\n[{timestamp()}] RECOVERED: "
                        f"{component} normal ho gaya.",
                        flush=True
                    )

                    send_notification(
                        "NEXUS RECOVERY",
                        f"{component} normal ho gaya.",
                    )

                    del active_issues[component]

            for component in list(issue_counts):
                if component not in current_issues:
                    del issue_counts[component]

            print(
                f"[{timestamp()}] "
                f"CPU {system['cpu_percent']}% | "
                f"RAM {system['ram_percent']}% | "
                f"Disk {system['disk_percent']}% | "
                f"Wi-Fi "
                f"{'Connected' if network['wifi_connected'] else 'Disconnected'} | "
                f"Internet "
                f"{'Available' if internet['internet_available'] else 'Check failed'}",
                flush=True
            )

            elapsed = time.monotonic() - started
            time.sleep(max(0, CHECK_INTERVAL - elapsed))

    except KeyboardInterrupt:
        print("\nNEXUS monitoring stopped safely.")


if __name__ == "__main__":
    main()
