from dataclasses import dataclass


@dataclass
class CloudPolicy:
    enabled: bool = False
    user_approved: bool = False
    internet_available: bool = False
    budget_available: bool = False


def evaluate_cloud_access(route, policy):
    """
    Check whether a cloud request may proceed.

    This function does NOT contact OpenAI.
    """

    if route.get("route") != "cloud_candidate":
        return {
            "allowed": False,
            "reason": "Local processing selected."
        }

    if not policy.enabled:
        return {
            "allowed": False,
            "reason": "Cloud AI disabled."
        }

    if not policy.user_approved:
        return {
            "allowed": False,
            "reason": "User approval required."
        }

    if not policy.internet_available:
        return {
            "allowed": False,
            "reason": "Internet unavailable."
        }

    if not policy.budget_available:
        return {
            "allowed": False,
            "reason": "API budget unavailable."
        }

    return {
        "allowed": True,
        "reason": "Cloud request permitted by policy."
    }


if __name__ == "__main__":
    from nexus_core.decision_router import route_diagnosis

    report = {
        "issues": [
            {"component": "cpu"},
            {"component": "memory"},
            {"component": "internet"},
        ]
    }

    route = route_diagnosis(
        report,
        cloud_enabled=True,
    )

    scenarios = {
        "No user approval": CloudPolicy(
            enabled=True,
            internet_available=True,
            budget_available=True,
        ),
        "Internet unavailable": CloudPolicy(
            enabled=True,
            user_approved=True,
            budget_available=True,
        ),
        "Budget unavailable": CloudPolicy(
            enabled=True,
            user_approved=True,
            internet_available=True,
        ),
        "All conditions satisfied": CloudPolicy(
            enabled=True,
            user_approved=True,
            internet_available=True,
            budget_available=True,
        ),
    }

    print("\n=== NEXUS CLOUD SAFETY TEST ===")

    expected = {
        "No user approval": False,
        "Internet unavailable": False,
        "Budget unavailable": False,
        "All conditions satisfied": True,
    }

    for name, policy in scenarios.items():
        result = evaluate_cloud_access(route, policy)

        assert result["allowed"] == expected[name], (
            f"Unexpected result for {name}: {result}"
        )

        print(f"\n{name}")
        print(f"Allowed: {result['allowed']}")
        print(f"Reason: {result['reason']}")

    print("\n✅ All cloud policy tests passed.")
