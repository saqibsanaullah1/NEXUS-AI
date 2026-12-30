import json

from nexus_core.system_monitor import get_system_status
from nexus_core.network_monitor import get_network_status


TOOLS = [
    {
        "type": "function",
        "name": "get_laptop_performance",
        "description": (
            "Read actual current laptop CPU, RAM, disk and battery "
            "status. Use whenever the user asks about laptop "
            "performance, memory, storage or system health."
        ),
        "parameters": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "get_wifi_status",
        "description": (
            "Check actual Wi-Fi adapter and connection status. "
            "This does not test external internet access."
        ),
        "parameters": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
]


def execute_voice_tool(name):
    try:
        if name == "get_laptop_performance":
            s = get_system_status()

            result = {
                "cpu_percent": s["cpu_percent"],
                "ram_percent": s["ram_percent"],
                "ram_available_gb": s["ram_available_gb"],
                "disk_percent": s["disk_percent"],
                "disk_free_gb": s["disk_free_gb"],
                "battery_percent": s["battery_percent"],
            }

        elif name == "get_wifi_status":
            n = get_network_status()

            result = {
                "wifi_enabled": n["wifi_enabled"],
                "wifi_connected": n["wifi_connected"],
                "adapter_detected": bool(n["wifi_devices"]),
                "default_route_available":
                    n["default_route_available"],
                "internet_tested": False,
            }

        else:
            return json.dumps({
                "error": "Unknown or unauthorized tool."
            })

        return json.dumps(result)

    except Exception as exc:
        return json.dumps({
            "error": "Local diagnostic failed.",
            "error_type": type(exc).__name__,
        })


if __name__ == "__main__":
    for tool in TOOLS:
        name = tool["name"]

        print(f"\n=== {name} ===")
        print(execute_voice_tool(name))
