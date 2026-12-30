import json

from nexus_core.cloud_controller import (
    CloudPolicy,
    evaluate_cloud_access,
)
from nexus_core.decision_router import route_diagnosis


ALLOWED_COMPONENTS = {
    "cpu",
    "memory",
    "storage",
    "wifi",
    "internet",
    "unknown",
}


def prepare_diagnostic_payload(report):
    """
    Prepare a minimal diagnostic summary.

    Do not include names, files, network identifiers,
    environment variables, or process command lines.
    """

    system = report.get("system", {})
    issues = report.get("issues", [])

    payload = {
        "type": "nexus_system_diagnostic",
        "system": {},
        "issue_components": [],
    }

    allowed_metrics = {
        "cpu_percent",
        "ram_percent",
        "disk_percent",
    }

    for key in allowed_metrics:
        value = system.get(key)

        if (
            type(value) in (int, float)
            and 0 <= value <= 100
        ):
            payload["system"][key] = value

    payload["issue_components"] = sorted({
        issue.get("component")
        for issue in issues
        if isinstance(issue, dict)
        and issue.get("component") in ALLOWED_COMPONENTS
    })

    return payload


def cloud_gateway_dry_run(report, policy):
    route = route_diagnosis(
        report,
        cloud_enabled=policy.enabled,
    )

    access = evaluate_cloud_access(route, policy)

    if not access["allowed"]:
        return {
            "status": "blocked",
            "reason": access["reason"],
            "api_called": False,
        }

    payload = prepare_diagnostic_payload(report)

    return {
        "status": "ready_for_review",
        "payload": payload,
        "api_called": False,
    }


if __name__ == "__main__":
    report = {
        "system": {
            "cpu_percent": 96,
            "ram_percent": 94,
            "disk_percent": 40,
            "wifi_password": "PRIVATE_TEST_PASSWORD",
            "api_key": "PRIVATE_TEST_KEY",
        },
        "issues": [
            {"component": "cpu"},
            {"component": "memory"},
            {"component": "unknown"},
        ],
    }

    policy = CloudPolicy(
        enabled=True,
        user_approved=True,
        internet_available=True,
        budget_available=True,
    )

    result = cloud_gateway_dry_run(
        report,
        policy,
    )

    assert result["api_called"] is False

    output = json.dumps(result, indent=2)

    assert "PRIVATE_TEST_PASSWORD" not in output
    assert "PRIVATE_TEST_KEY" not in output
    assert result["status"] == "ready_for_review"

    print("\n=== NEXUS CLOUD GATEWAY DRY RUN ===")
    print(output)
    print("\n✅ Privacy filtering test passed.")
    print("✅ No API request sent.")
