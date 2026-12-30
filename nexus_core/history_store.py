import sqlite3
from pathlib import Path
from datetime import datetime


class OutboxFullError(RuntimeError):
    """Raised when the durable SQLite outbox has reached its bound."""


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
        # P1-C: monitor_state table for active alert persistence across restarts.
        db.execute("""
            CREATE TABLE IF NOT EXISTS monitor_state (
                component TEXT PRIMARY KEY,
                active_alert INTEGER NOT NULL DEFAULT 0,
                alert_message TEXT,
                alert_started_at TEXT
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


def set_active_alert(component: str, message: str) -> None:
    """Persist an active alert for `component` (P1-C)."""
    now = datetime.now().isoformat(timespec="seconds")
    with connect() as db:
        db.execute(
            """
            INSERT INTO monitor_state (component, active_alert, alert_message, alert_started_at)
            VALUES (?, 1, ?, ?)
            ON CONFLICT(component) DO UPDATE SET
                active_alert = 1,
                alert_message = excluded.alert_message,
                alert_started_at = COALESCE(monitor_state.alert_started_at, excluded.alert_started_at)
            """,
            (component, message, now),
        )


def clear_active_alert(component: str) -> None:
    """Clear an active alert for `component` (P1-C)."""
    with connect() as db:
        db.execute(
            "UPDATE monitor_state SET active_alert = 0, alert_message = NULL WHERE component = ?",
            (component,),
        )


def load_active_alerts() -> dict[str, str]:
    """Load all active alerts from DB for startup restoration (P1-C).

    Returns dict of {component: message} for rows with active_alert=1.
    """
    with connect() as db:
        rows = db.execute(
            "SELECT component, alert_message FROM monitor_state WHERE active_alert = 1"
        ).fetchall()
    return {comp: (msg or "") for comp, msg in rows}


def set_active_alert_and_enqueue(
    event_id: str,
    timestamp: str,
    component: str,
    event_type: str,
    message: str,
    details: str | None,
    *,
    db_path=None,
    max_pending: int = 1024,
) -> str:
    """GPT R-02: Atomically update monitor_state AND insert into event_outbox.

    Both operations run in ONE BEGIN IMMEDIATE transaction. If either fails,
    both roll back — no inconsistent state.

    Returns:
      "inserted"  — state updated + outbox row inserted
      "duplicate" — event_id already exists (state still updated, outbox skipped)
    Raises:
      OutboxFullError — outbox at capacity (state rolled back too)
    """
    import sqlite3
    from contextlib import closing

    path = Path(db_path) if db_path is not None else DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    created_at = datetime.now().isoformat(timespec="seconds")

    with closing(sqlite3.connect(path, timeout=5)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA busy_timeout=5000")
        db.isolation_level = None  # explicit BEGIN IMMEDIATE
        tx_started = False
        try:
            db.execute("BEGIN IMMEDIATE")
            tx_started = True

            # 1. Check duplicate event_id FIRST (before state mutation)
            dup_outbox = db.execute(
                "SELECT 1 FROM event_outbox WHERE event_id = ? LIMIT 1", (event_id,)
            ).fetchone()
            dup_events = db.execute(
                "SELECT 1 FROM system_events WHERE event_id = ? LIMIT 1", (event_id,)
            ).fetchone()
            if dup_outbox or dup_events:
                # Duplicate: no state change, no outbox insert
                db.execute("COMMIT")
                tx_started = False
                return "duplicate"

            # 2. Update monitor_state (only if not duplicate)
            if event_type == "alert":
                db.execute(
                    """
                    INSERT INTO monitor_state (component, active_alert, alert_message, alert_started_at)
                    VALUES (?, 1, ?, ?)
                    ON CONFLICT(component) DO UPDATE SET
                        active_alert = 1,
                        alert_message = excluded.alert_message,
                        alert_started_at = COALESCE(monitor_state.alert_started_at, excluded.alert_started_at)
                    """,
                    (component, message, timestamp),
                )
            elif event_type == "recovered":
                db.execute(
                    "UPDATE monitor_state SET active_alert = 0, alert_message = NULL WHERE component = ?",
                    (component,),
                )

            # 3. Capacity check
            pending_row = db.execute("SELECT COUNT(*) FROM event_outbox").fetchone()
            pending_count = int(pending_row[0]) if pending_row else 0
            if pending_count >= max_pending:
                db.execute("ROLLBACK")
                tx_started = False
                raise OutboxFullError(
                    f"Durable SQLite outbox full ({pending_count}/{max_pending})"
                )

            # 4. Insert into event_outbox
            db.execute(
                """
                INSERT INTO event_outbox (
                    event_id, timestamp, component, event_type,
                    message, details, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (event_id, timestamp, component, event_type, message, details, created_at),
            )

            db.execute("COMMIT")
            tx_started = False
            return "inserted"
        except BaseException:
            if tx_started:
                try:
                    db.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
            raise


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
