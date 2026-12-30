import json
from pathlib import Path

SETTINGS_FILE = Path.home() / ".config" / "nexus-ai" / "settings.json"

DEFAULT_SETTINGS = {
    "cloud": {
        "enabled": False,
        "require_approval": True,
        "share_diagnostics": False,
        "monthly_budget_usd": 0.0,
    },
    "monitoring": {
        "enabled": True,
        "system_interval_seconds": 15,
        "internet_interval_seconds": 120,
    },
}


def load_settings():
    if not SETTINGS_FILE.exists():
        return json.loads(json.dumps(DEFAULT_SETTINGS))

    try:
        data = json.loads(
            SETTINGS_FILE.read_text(encoding="utf-8")
        )

        if not isinstance(data, dict):
            raise ValueError("Invalid settings")

        result = json.loads(json.dumps(DEFAULT_SETTINGS))

        for section in result:
            if isinstance(data.get(section), dict):
                for key in result[section]:
                    if key in data[section]:
                        result[section][key] = data[section][key]

        return result

    except (OSError, ValueError, TypeError):
        print("WARNING: Settings invalid. Using safe defaults.")
        return json.loads(json.dumps(DEFAULT_SETTINGS))


def save_settings(settings):
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(
        json.dumps(settings, indent=2),
        encoding="utf-8",
    )
    SETTINGS_FILE.chmod(0o600)


if __name__ == "__main__":
    settings = load_settings()

    save_settings(settings)

    print("\n=== NEXUS SETTINGS MANAGER ===")
    print(json.dumps(settings, indent=2))
    print("\nSettings location:", SETTINGS_FILE)
    print("✅ Settings saved successfully.")
