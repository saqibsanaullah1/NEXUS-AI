import json
import time
from datetime import datetime

import psutil


def analyze_processes(limit=5):
    limit = max(1, min(int(limit), 20))

    # CPU measurement ke liye baseline.
    processes = {}

    for proc in psutil.process_iter(["pid", "name"]):
        try:
            proc.cpu_percent(interval=None)
            processes[proc.pid] = proc
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    time.sleep(1)

    results = []

    for pid, proc in processes.items():
        try:
            info = proc.as_dict(
                attrs=["pid", "name", "memory_info"]
            )

            cpu = proc.cpu_percent(interval=None)
            memory = info["memory_info"]

            if memory is None:
                continue

            results.append({
                "pid": pid,
                "name": info["name"],
                "cpu_percent": round(cpu, 1),
                "ram_mb": round(memory.rss / (1024 ** 2), 1),
            })

        except (
            psutil.NoSuchProcess,
            psutil.AccessDenied,
            psutil.ZombieProcess,
        ):
            continue

    top_cpu = sorted(
        results,
        key=lambda p: p["cpu_percent"],
        reverse=True,
    )[:limit]

    top_ram = sorted(
        results,
        key=lambda p: p["ram_mb"],
        reverse=True,
    )[:limit]

    return {
        "timestamp": datetime.now().isoformat(
            timespec="seconds"
        ),
        "total_cpu_percent": psutil.cpu_percent(interval=0.1),
        "total_ram_percent": psutil.virtual_memory().percent,
        "top_cpu_processes": top_cpu,
        "top_ram_processes": top_ram,
    }


if __name__ == "__main__":
    print("\n=== NEXUS PROCESS ANALYZER v1 ===")
    print(json.dumps(analyze_processes(), indent=2))
