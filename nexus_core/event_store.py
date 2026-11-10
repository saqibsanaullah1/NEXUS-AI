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
    *,
    event_timestamp=None,
):
    """Persist an event; optionally retain its original detection timestamp."""
    if event_timestamp is not None and not isinstance(event_timestamp, str):
        raise TypeError("event_timestamp must be an ISO timestamp string or None")
    timestamp = (
        datetime.now().isoformat(timespec="seconds")
        if event_timestamp is None else event_timestamp
    )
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
            timestamp,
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
