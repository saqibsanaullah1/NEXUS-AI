import json
from datetime import datetime

from nexus_core.system_monitor import get_system_status
from nexus_core.network_monitor import get_network_status
from nexus_core.internet_monitor import check_internet


def diagnose(system, network, internet):
    issues = []

    # CPU health
    if system["cpu_percent"] >= 90:
        issues.append({
            "severity": "warning",
            "component": "cpu",
            "message": "CPU usage bohat zyada hai.",
            "recommendation": "Running processes check karein."
        })

    # RAM health
    if system["ram_percent"] >= 90:
        issues.append({
            "severity": "warning",
            "component": "memory",
            "message": "RAM usage bohat zyada hai.",
            "recommendation": "Memory-heavy applications check karein."
        })

    # Storage health
    if system["disk_percent"] >= 90:
        issues.append({
            "severity": "warning",
            "component": "storage",
            "message": "Storage space kam hai.",
            "recommendation": "Disk usage analyze karein."
        })

    # Wi-Fi health
    if not network["wifi_devices"]:
        issues.append({
            "severity": "info",
            "component": "wifi",
            "message": "Wi-Fi device detect nahi hua.",
            "recommendation": "Adapter aur drivers check karein."
        })

    elif not network["wifi_connected"]:
        issues.append({
            "severity": "warning",
            "component": "wifi",
            "message": "Wi-Fi connected nahi hai.",
            "recommendation": "Wi-Fi connection check karein."
        })

    # Internet health
    if not internet["internet_available"]:
        issues.append({
            "severity": "warning",
            "component": "internet",
            "message": "Internet connectivity test unsuccessful raha.",
            "recommendation": (
                "Network, DNS aur HTTPS connectivity investigate karein."
            )
        })

    return issues


def get_diagnostic_report():
    system = get_system_status()
    network = get_network_status()
    internet = check_internet()

    issues = diagnose(system, network, internet)

    return {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "overall_status": "attention_needed" if issues else "normal",
        "system": system,
        "network": network,
        "internet": internet,
        "issues": issues,
        "issue_count": len(issues),
    }


if __name__ == "__main__":
    report = get_diagnostic_report()

    print("\n=== NEXUS DIAGNOSTIC REPORT ===")
    print(json.dumps(report, indent=2))

    if report["issue_count"] == 0:
        print("\n✅ NEXUS: Koi obvious problem detect nahi hui.")
    else:
        print(
            f"\n⚠️ NEXUS: {report['issue_count']} "
            "possible issues detect huay."
        )
