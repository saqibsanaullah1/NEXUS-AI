import sqlite3
from pathlib import Path
from datetime import datetime


DB_PATH = (
    Path.home()
    / ".local"
    / "share"
    / "nexus-ai"
    / "history.db"
)


def connect():
    DB_PATH.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    return sqlite3.connect(
        DB_PATH,
        timeout=5,
    )


def initialize():
    with connect() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS system_readings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                cpu_percent REAL NOT NULL,
                ram_percent REAL NOT NULL,
                disk_percent REAL NOT NULL,
                wifi_connected INTEGER NOT NULL,
                internet_state TEXT
            )
        """)


def save_reading(system, network, internet_state):
    with connect() as db:
        db.execute("""
            INSERT INTO system_readings (
                timestamp,
                cpu_percent,
                ram_percent,
                disk_percent,
                wifi_connected,
                internet_state
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            datetime.now().isoformat(
                timespec="seconds"
            ),
            float(system["cpu_percent"]),
            float(system["ram_percent"]),
            float(system["disk_percent"]),
            int(bool(network["wifi_connected"])),
            internet_state,
        ))


def count_readings():
    with connect() as db:
        row = db.execute(
            "SELECT COUNT(*) FROM system_readings"
        ).fetchone()

    return row[0]


if __name__ == "__main__":
    initialize()

    print("\n=== NEXUS HISTORY DATABASE ===")
    print("Database:", DB_PATH)
    print("Saved readings:", count_readings())
    print("✅ Database initialized.")
