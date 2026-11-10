import json
import psutil
from datetime import datetime


def get_system_status():
    cpu = psutil.cpu_percent(interval=1)
    memory = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    battery = psutil.sensors_battery()

    status = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "cpu_percent": cpu,
        "ram_percent": memory.percent,
        "ram_available_gb": round(memory.available / (1024 ** 3), 2),
        "disk_percent": disk.percent,
        "disk_free_gb": round(disk.free / (1024 ** 3), 2),
        "battery_percent": battery.percent if battery else None,
        "charging": battery.power_plugged if battery else None,
    }

    return status


if __name__ == "__main__":
    status = get_system_status()

    print("\n=== NEXUS SYSTEM MONITOR ===")
    print(json.dumps(status, indent=2))
