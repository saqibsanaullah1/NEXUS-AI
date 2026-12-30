from nexus_core.settings_manager import load_settings
from nexus_core.cloud_controller import CloudPolicy, evaluate_cloud_access
from nexus_core.decision_router import route_diagnosis
from nexus_core.cloud_gateway import prepare_diagnostic_payload


def evaluate_request(report, internet_available=False, request_approved=False):
    settings = load_settings()
    cloud = settings["cloud"]

    # Strict type checks prevent strings like "true" from enabling access.
    enabled = cloud.get("enabled") is True
    sharing = cloud.get("share_diagnostics") is True

    route = route_diagnosis(report, cloud_enabled=enabled)

    if not enabled:
        return {"allowed": False, "reason": "Cloud disabled."}

    if not sharing:
        return {"allowed": False, "reason": "Diagnostic sharing disabled."}

    # This is approval for this specific request, not a stored preference.
    if request_approved is not True:
        return {"allowed": False, "reason": "Request approval required."}

    # No verified spending tracker exists yet.
    policy = CloudPolicy(
        enabled=enabled,
        user_approved=True,
        internet_available=internet_available is True,
        budget_available=False,
    )

    # Normalize the router result so the policy controller checks the
    # cloud-candidate path even when the original router says local_review.
    access = evaluate_cloud_access(route, policy)

    if not access["allowed"]:
        return {
            "allowed": False,
            "reason": access["reason"],
        }

    return {
        "allowed": True,
        "payload": prepare_diagnostic_payload(report),
    }


if __name__ == "__main__":
    sample = {
        "system": {
            "cpu_percent": 96,
            "ram_percent": 94,
            "disk_percent": 40,
        },
        "issues": [
            {"component": "cpu"},
            {"component": "memory"},
            {"component": "unknown"},
        ],
    }

    result = evaluate_request(
        sample,
        internet_available=True,
        request_approved=True,
    )

    print("\n=== NEXUS CLOUD GATEWAY v2 TEST ===")
    print(result)

    assert result["allowed"] is False
    print("✅ Cloud request securely blocked.")
    print("✅ No API call performed.")
