import json
import sys
import subprocess
from datetime import datetime


def run_command(command):
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )

        if result.returncode != 0:
            return None

        return result.stdout.strip()

    except (OSError, subprocess.TimeoutExpired):
        return None


def _windows_network_status():
    """Windows 11: netsh wlan show interfaces se Wi-Fi state."""
    data = run_command(["netsh", "wlan", "show", "interfaces"])
    wifi_enabled = True if data else None
    wifi_connected = False
    network_name = None
    if data:
        for line in data.splitlines():
            l = line.strip()
            if l.startswith("State") and ":" in l:
                wifi_connected = l.split(":", 1)[1].strip().lower() == "connected"
            if l.startswith("SSID") and "BSSID" not in l and ":" in l:
                network_name = l.split(":", 1)[1].strip()
    return {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "wifi_enabled": wifi_enabled,
        "wifi_devices": [],
        # GPT N-05: netsh call succeeded => Wi-Fi hardware present
        "wifi_present": True if data is not None else None,
        "wifi_connected": wifi_connected,
        "network_name": network_name,
        "default_route_available": True,
        "internet_status": "not_tested",
    }


def _termux_network_status():
    """Termux: termux-wifi-connectioninfo se Wi-Fi state."""
    out = run_command(["termux-wifi-connectioninfo"])
    if out:
        try:
            data = json.loads(out)
            connected = data.get("supplicant_state") == "COMPLETED"
            ssid = data.get("ssid")
            if not connected or ssid == "<unknown ssid>":
                ssid = None
            return {
                "timestamp": datetime.now().isoformat(timespec="seconds"),
                "wifi_enabled": True if connected else None,
                "wifi_devices": [],
                # GPT N-05: termux-wifi-connectioninfo succeeded => Wi-Fi hardware present
                "wifi_present": True,
                "wifi_connected": connected,
                "network_name": ssid,
                "default_route_available": True,
                "internet_status": "not_tested",
            }
        except Exception:
            pass
    return None


def get_network_status():
    if sys.platform == "win32":
        return _windows_network_status()
    if sys.platform.startswith("linux") and run_command(["termux-wifi-connectioninfo"]):
        t = _termux_network_status()
        if t:
            return t
    wifi_state = run_command([
        "nmcli", "-g", "WIFI", "general"
    ])

    device_data = run_command([
        "nmcli",
        "-t",
        "-f", "DEVICE,TYPE,STATE,CONNECTION",
        "device",
    ])

    wifi_devices = []

    if device_data:
        for line in device_data.splitlines():
            parts = line.split(":", 3)

            if len(parts) != 4:
                continue

            device, device_type, state, connection = parts

            if device_type == "wifi":
                wifi_devices.append({
                    "device": device,
                    "state": state,
                    "connection": connection,
                })

    connected_devices = [
        device for device in wifi_devices
        if device["state"] == "connected"
    ]

    route = run_command([
        "ip", "-4", "route", "show", "default"
    ])

    status = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "wifi_enabled": wifi_state == "enabled"
            if wifi_state is not None else None,
        "wifi_devices": wifi_devices,
        "wifi_present": bool(wifi_devices) if device_data is not None else None,
        "wifi_connected": bool(connected_devices),
        "network_name": (
            connected_devices[0]["connection"]
            if connected_devices else None
        ),
        "default_route_available": bool(route),
        "internet_status": "not_tested",
    }

    return status


if __name__ == "__main__":
    print("\n=== NEXUS NETWORK MONITOR ===")
    print(json.dumps(get_network_status(), indent=2))
