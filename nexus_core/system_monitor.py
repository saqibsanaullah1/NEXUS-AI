import glob
import json
import os
import psutil
from datetime import datetime



def _battery_fallback():
    for d in glob.glob("/sys/class/power_supply/*"):
        try:
            if open(os.path.join(d, "type")).read().strip() != "Battery":
                continue
            percent = float(open(os.path.join(d, "capacity")).read().strip())
            state = open(os.path.join(d, "status")).read().strip()
            return percent, state != "Discharging"
        except Exception:
            continue
    return None, None


def get_system_status():
    cpu = psutil.cpu_percent(interval=1)
    memory = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    battery = psutil.sensors_battery()
    if battery:
        battery_percent, charging = battery.percent, battery.power_plugged
    else:
        battery_percent, charging = _battery_fallback()

    status = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "cpu_percent": cpu,
        "ram_percent": memory.percent,
        "ram_available_gb": round(memory.available / (1024 ** 3), 2),
        "disk_percent": disk.percent,
        "disk_free_gb": round(disk.free / (1024 ** 3), 2),
        "battery_percent": battery_percent,
        "charging": charging,
    }

    return status


if __name__ == "__main__":
    status = get_system_status()

    print("\n=== NEXUS SYSTEM MONITOR ===")
    print(json.dumps(status, indent=2))
