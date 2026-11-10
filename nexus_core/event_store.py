import sqlite3
from datetime import datetime

from nexus_core.history_store import DB_PATH


def initialize_events():
    with sqlite3.connect(DB_PATH) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS system_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                component TEXT NOT NULL,
                event_type TEXT NOT NULL,
                message TEXT NOT NULL,
                details TEXT
            )
        """)


def save_event(
    component,
    event_type,
    message,
    details=None,
):
    initialize_events()

    with sqlite3.connect(DB_PATH) as db:
        db.execute("""
            INSERT INTO system_events (
                timestamp,
                component,
                event_type,
                message,
                details
            )
            VALUES (?, ?, ?, ?, ?)
        """, (
            datetime.now().isoformat(
                timespec="seconds"
            ),
            component,
            event_type,
            message,
            details,
        ))


def count_events():
    initialize_events()

    with sqlite3.connect(DB_PATH) as db:
        row = db.execute(
            "SELECT COUNT(*) FROM system_events"
        ).fetchone()

    return row[0]


if __name__ == "__main__":
    initialize_events()

    print("=== NEXUS EVENT STORE ===")
    print("Database:", DB_PATH)
    print("Saved events:", count_events())
    print("✅ Event table initialized.")
