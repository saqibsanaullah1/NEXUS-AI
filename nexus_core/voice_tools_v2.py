import json

from nexus_core.voice_tools import (
    TOOLS as BASE_TOOLS,
    execute_voice_tool as execute_base_tool,
)

from nexus_core.internet_monitor import check_internet


INTERNET_TOOL = {
    "type": "function",
    "name": "get_internet_status",
    "description": (
        "Check actual internet connectivity using DNS and HTTPS. "
        "Use when the user asks whether internet is working, "
        "online connectivity is available, or internet is down. "
        "This does not measure download or upload speed."
    ),
    "parameters": {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    },
}

TOOLS = BASE_TOOLS + [INTERNET_TOOL]


def execute_voice_tool(name):
    if name != "get_internet_status":
        return execute_base_tool(name)

    try:
        status = check_internet()

        return json.dumps({
            "dns_working": status["dns_working"],
            "https_working": status["https_working"],
            "internet_available": status["internet_available"],
            "latency_ms": status["latency_ms"],
            "error": status["error"],
            "note": (
                "Connectivity test only. "
                "Not an internet speed test."
            ),
        })

    except Exception as exc:
        return json.dumps({
            "error": "Internet diagnostic failed.",
            "error_type": type(exc).__name__,
        })


if __name__ == "__main__":
    print("\n=== NEXUS VOICE TOOLS v2 ===")

    for tool in TOOLS:
        name = tool["name"]

        print(f"\nTool: {name}")
        print(execute_voice_tool(name))
