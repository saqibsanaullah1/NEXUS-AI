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


READINGS_RETENTION_DAYS = 30


def connect():
    DB_PATH.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    db = sqlite3.connect(
        DB_PATH,
        timeout=5,
    )
    # P1-D: WAL + NORMAL synchronous + busy timeout.
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=NORMAL")
    db.execute("PRAGMA busy_timeout=5000")
    return db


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
        db.execute("""
            CREATE INDEX IF NOT EXISTS idx_system_readings_timestamp
            ON system_readings(timestamp)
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


def migrate_auto_vacuum():
    """One-time migration: set auto_vacuum=INCREMENTAL + VACUUM.

    Run manually via CLI once. Do not call on every startup.
    """
    from contextlib import closing
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(DB_PATH, timeout=5)) as db:
        current = db.execute("PRAGMA auto_vacuum").fetchone()[0]
        if current != 0:
            return False
        db.execute("PRAGMA auto_vacuum=INCREMENTAL")
        db.execute("VACUUM")
        db.commit()
        return True


def cleanup_old_readings(days: int = READINGS_RETENTION_DAYS) -> int:
    """Delete system_readings older than `days` days. Returns deleted row count."""
    if days <= 0:
        raise ValueError("days must be positive")
    from datetime import timedelta
    cutoff = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    with connect() as db:
        cur = db.execute(
            "DELETE FROM system_readings WHERE timestamp < ?",
            (cutoff,),
        )
        deleted = cur.rowcount or 0
    return deleted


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
