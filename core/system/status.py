import os
import platform


def get_memory_info():
    memory = {}

    with open("/proc/meminfo", encoding="utf-8") as file:
        for line in file:
            key, value = line.split(":", 1)

            if key in ("MemTotal", "MemAvailable"):
                memory[key] = int(value.strip().split()[0])

    return {
        "total_gib": round(memory["MemTotal"] / 1024**2, 2),
        "available_gib": round(memory["MemAvailable"] / 1024**2, 2),
    }


def get_system_status():
    memory = get_memory_info()

    return {
        "os": platform.system(),
        "cpu_threads": os.cpu_count(),
        "ram_total": memory["total_gib"],
        "ram_available": memory["available_gib"],
    }


if __name__ == "__main__":
    status = get_system_status()

    print("NEXUS SYSTEM STATUS")
    print("-------------------")
    print(f"Operating System: {status['os']}")
    print(f"CPU Logical Threads: {status['cpu_threads']}")
    print(f"Total RAM: {status['ram_total']} GiB")
    print(f"Available RAM: {status['ram_available']} GiB")
