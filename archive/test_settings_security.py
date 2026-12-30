from nexus_core.settings_manager import load_settings
from nexus_core.cloud_controller import (
    CloudPolicy,
    evaluate_cloud_access,
)
from nexus_core.decision_router import route_diagnosis


def main():
    settings = load_settings()
    cloud = settings["cloud"]

    print("\n=== NEXUS SETTINGS SECURITY TEST ===")

    print("Cloud enabled:", cloud["enabled"])
    print("Approval required:", cloud["require_approval"])
    print("Diagnostic sharing:", cloud["share_diagnostics"])
    print("Monthly budget:", cloud["monthly_budget_usd"])

    # Check default security configuration.
    assert cloud["enabled"] is False
    assert cloud["require_approval"] is True
    assert cloud["share_diagnostics"] is False
    assert cloud["monthly_budget_usd"] == 0.0

    report = {
        "issues": [
            {"component": "cpu"},
            {"component": "memory"},
            {"component": "unknown"},
        ]
    }

    route = route_diagnosis(
        report,
        cloud_enabled=cloud["enabled"],
    )

    # Budget tracking is not implemented yet.
    # Never treat configured budget as verified available funds.
    policy = CloudPolicy(
        enabled=cloud["enabled"] is True,
        user_approved=False,
        internet_available=True,
        budget_available=False,
    )

    result = evaluate_cloud_access(route, policy)

    assert result["allowed"] is False

    print("\nCloud request allowed:", result["allowed"])
    print("Reason:", result["reason"])

    print("\n✅ Default security settings verified.")
    print("✅ Cloud request blocked.")
    print("✅ No OpenAI API request sent.")


if __name__ == "__main__":
    main()
