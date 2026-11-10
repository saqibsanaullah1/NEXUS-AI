import sqlite3
from datetime import datetime, timedelta

from nexus_core.history_store import DB_PATH


def get_summary(minutes=30):
    cutoff = (
        datetime.now() - timedelta(minutes=minutes)
    ).isoformat(timespec="seconds")

    with sqlite3.connect(DB_PATH) as db:
        row = db.execute("""
            SELECT
                COUNT(*),
                AVG(cpu_percent),
                MAX(cpu_percent),
                AVG(ram_percent),
                MAX(ram_percent),
                AVG(disk_percent),
                MAX(disk_percent),
                SUM(
                    CASE
                        WHEN wifi_connected = 0
                        THEN 1
                        ELSE 0
                    END
                ),
                SUM(
                    CASE
                        WHEN internet_state = 'unavailable'
                        THEN 1
                        ELSE 0
                    END
                )
            FROM system_readings
            WHERE timestamp >= ?
        """, (cutoff,)).fetchone()

    count = row[0]

    if not count:
        return {
            "minutes": minutes,
            "readings": 0,
            "message": "Is period ke liye history available nahi."
        }

    return {
        "minutes": minutes,
        "readings": count,
        "cpu_avg": round(row[1], 1),
        "cpu_peak": round(row[2], 1),
        "ram_avg": round(row[3], 1),
        "ram_peak": round(row[4], 1),
        "disk_avg": round(row[5], 1),
        "disk_peak": round(row[6], 1),
        "wifi_disconnected_readings": row[7] or 0,
        "internet_unavailable_readings": row[8] or 0,
    }


if __name__ == "__main__":
    summary = get_summary(30)

    print("=== NEXUS HISTORY SUMMARY ===")

    for key, value in summary.items():
        print(f"{key}: {value}")
