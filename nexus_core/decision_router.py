import json
from datetime import datetime


def route_diagnosis(report, cloud_enabled=False):
    issues = report.get("issues", [])

    result = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "route": "local",
        "cloud_required": False,
        "cloud_allowed": bool(cloud_enabled),
        "reason": "",
        "issue_count": len(issues),
    }

    if not issues:
        result["reason"] = "System normal hai."
        return result

    components = {
        issue.get("component")
        for issue in issues
    }

    local_components = {
        "cpu", "memory", "storage", "wifi", "internet"
    }

    if not components.issubset(local_components):
        result["cloud_required"] = True
        result["reason"] = (
            "Unknown issue detected. Advanced analysis useful ho sakti hai."
        )

    elif len(issues) >= 3:
        result["cloud_required"] = True
        result["reason"] = (
            "Multiple issues detected. Advanced correlation useful ho sakti hai."
        )

    else:
        result["reason"] = (
            "Known system issue. Local diagnosis available hai."
        )

    if result["cloud_required"]:
        result["route"] = (
            "cloud_candidate"
            if cloud_enabled
            else "local_review"
        )

    return result


if __name__ == "__main__":
    test_cases = [
        {
            "name": "Healthy system",
            "issues": [],
        },
        {
            "name": "High RAM",
            "issues": [{"component": "memory"}],
        },
        {
            "name": "Multiple issues",
            "issues": [
                {"component": "cpu"},
                {"component": "memory"},
                {"component": "internet"},
            ],
        },
        {
            "name": "Unknown issue",
            "issues": [{"component": "unknown"}],
        },
    ]

    print("\n=== NEXUS DECISION ROUTER TEST ===")

    for case in test_cases:
        result = route_diagnosis(
            case,
            cloud_enabled=True,
        )

        print(f"\n{case['name']}:")
        print(json.dumps(result, indent=2))
