import json

from nexus_core.voice_tools import (
    TOOLS as BASE_TOOLS,
    execute_voice_tool as execute_base_tool,
)

from nexus_core.internet_monitor import check_internet
from nexus_core.history_summary import get_summary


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


HISTORY_TOOL = {
    "type": "function",
    "name": "get_recent_performance",
    "description": (
        "Get recent local laptop performance history. "
        "Use when the user asks how the laptop has been performing "
        "recently or asks about CPU, RAM, disk, Wi-Fi, or internet "
        "history during a recent time period."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "minutes": {
                "type": "integer",
                "description": (
                    "Number of recent minutes to summarize. "
                    "Default is 30."
                ),
                "minimum": 5,
                "maximum": 1440,
            }
        },
        "additionalProperties": False,
    },
}


TOOLS = BASE_TOOLS + [
    INTERNET_TOOL,
    HISTORY_TOOL,
]


def get_internet_status():
    status = check_internet()

    return {
        "dns_working": status["dns_working"],
        "https_working": status["https_working"],
        "internet_available": status["internet_available"],
        "latency_ms": status["latency_ms"],
        "error": status["error"],
        "note": (
            "Connectivity test only. "
            "Not an internet speed test."
        ),
    }


def get_recent_performance(minutes=30):
    try:
        minutes = int(minutes)
    except (TypeError, ValueError):
        minutes = 30

    minutes = max(5, min(minutes, 1440))

    summary = get_summary(minutes)

    return {
        "type": "performance_history",
        **summary,
        "note": (
            "Local NEXUS performance history. "
            "No personal file content included."
        ),
    }


def execute_voice_tool(name, arguments=None):
    arguments = arguments or {}

    if name == "get_internet_status":
        try:
            return json.dumps(
                get_internet_status(),
                ensure_ascii=False,
            )

        except Exception as exc:
            return json.dumps({
                "error": "Internet diagnostic failed.",
                "error_type": type(exc).__name__,
            })

    if name == "get_recent_performance":
        try:
            return json.dumps(
                get_recent_performance(
                    arguments.get("minutes", 30)
                ),
                ensure_ascii=False,
            )

        except Exception as exc:
            return json.dumps({
                "error": "Performance history query failed.",
                "error_type": type(exc).__name__,
            })

    return execute_base_tool(name)


if __name__ == "__main__":
    print("\n=== NEXUS VOICE TOOLS v3 ===")

    print("\nInternet:")
    print(execute_voice_tool("get_internet_status"))

    print("\nPerformance history:")
    print(
        execute_voice_tool(
            "get_recent_performance",
            {"minutes": 30},
        )
    )
