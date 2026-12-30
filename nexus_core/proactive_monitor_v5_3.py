"""NEXUS-AI — Proactive Monitoring Engine v5.3.0 (Durable SQLite Outbox).

Project:       NEXUS-AI
Component:     Proactive Monitoring Engine
Version:       5.3.0
Release Tag:   nexus-pm-v5.3.0
Code Identity: NEXUS-PM-5.3.0-DURABLE-SQLITE-OUTBOX

Upgrades v5.2 by replacing the process-local pending deque with a durable
SQLite outbox table (``event_outbox``) residing in the existing NEXUS history
database (``~/.local/share/nexus-ai/history.db`` by default).

Key guarantees:
- Preserves v5.2 monitoring thresholds, alert/recovery policies, status output,
  and legacy compatibility with ``event_store.py`` and ``history_store.py``.
- Uses additive, non-destructive schema initialization and migration: existing
  ``system_events`` and ``system_readings`` rows remain untouched, and earlier
  ``event_outbox`` schemas lacking ``outbox_id`` are migrated transactionally.
- Assigns every transition a stable ``event_id`` and preserves its original
  detection timestamp across enqueue retries, outbox persistence, and delivery.
- Delivers outbox events to ``system_events`` in strict FIFO order inside one
  SQLite connection and explicit transaction (``BEGIN IMMEDIATE``), rolling
  back on both ``Exception`` and ``BaseException``.
- Retains failed enqueue transitions in a bounded in-process retry buffer
  (FIFO) so policy state advances do not silently lose events during transient
  SQLite write failures, and reports retry-buffer / outbox capacity overflows
  explicitly.
- Fails safe on startup initialization, migration, or recovery errors without
  starting the monitoring loop or discarding pending outbox rows.
"""

from __future__ import annotations

import sqlite3
import time
import uuid
from collections import deque
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from nexus_core import event_store, history_store
from nexus_core.alert_policy import AlertPolicy
from nexus_core.event_store import initialize_events
from nexus_core.history_store import (
    initialize,
    save_reading,
    cleanup_old_readings,
    set_active_alert,
    clear_active_alert,
    load_active_alerts,
)
from nexus_core.internet_monitor import check_internet
from nexus_core.network_monitor import get_network_status
from nexus_core.notifications import send_notification
from nexus_core.process_analyzer import analyze_processes
from nexus_core.system_monitor import get_system_status

__project__ = "NEXUS-AI"
__component__ = "Proactive Monitoring Engine"
__version__ = "5.3.0"
__release_tag__ = "nexus-pm-v5.3.0"
__code_identity__ = "NEXUS-PM-5.3.0-DURABLE-SQLITE-OUTBOX"

MODULE_METADATA: dict[str, Any] = {
    "project": __project__,
    "component": __component__,
    "version": __version__,
    "release_tag": __release_tag__,
    "code_identity": __code_identity__,
    "compatibility_baseline": "5.2",
    "outbox_table": "event_outbox",
    "event_table": "system_events",
    "reading_table": "system_readings",
}

CHECK_INTERVAL = 15
INTERNET_INTERVAL = 120
CONFIRM_CHECKS = 2

MAX_PENDING_EVENTS = 1024
MAX_EVENT_WRITES_PER_CYCLE = 32
MAX_ENQUEUE_RETRY_BUFFER = 1024
MAX_ENQUEUE_RETRIES_PER_CYCLE = 32
MAX_NOTIFIED_EVENT_IDS = 4096

_REQUIRED_OUTBOX_COLUMNS = (
    "outbox_id",
    "event_id",
    "timestamp",
    "component",
    "event_type",
    "message",
    "details",
    "created_at",
)

_REQUIRED_EVENT_COLUMNS = (
    "id",
    "timestamp",
    "component",
    "event_type",
    "message",
    "details",
    "event_id",
)


class OutboxFullError(RuntimeError):
    """Raised when the durable SQLite outbox has reached its configured bound."""


class StartupRecoveryError(RuntimeError):
    """Raised when startup initialization, migration, or outbox recovery fails."""


@dataclass(frozen=True)
class PendingEvent:
    """Immutable monitoring transition event with a stable deduplication ID."""

    event_id: str
    timestamp: str
    component: str
    event_type: str
    message: str
    details: str | None = None

    def __post_init__(self) -> None:
        for field_name in ("event_id", "timestamp", "component", "event_type", "message"):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field_name} must be a non-empty string")
        if self.details is not None and not isinstance(self.details, str):
            raise TypeError("details must be a string or None")


def generate_event_id() -> str:
    """Generate a unique, stable event identifier."""
    return uuid.uuid4().hex


def now() -> str:
    """Return current local wall-clock time formatted for console logs."""
    return datetime.now().strftime("%H:%M:%S")


def get_db_path() -> Path:
    """Return the active SQLite database path from ``history_store.DB_PATH``."""
    return Path(history_store.DB_PATH)


def _resolve_path(db_path: Path | None) -> Path:
    return Path(db_path) if db_path is not None else get_db_path()


def _connect(db_path: Path | None = None) -> sqlite3.Connection:
    """Open a SQLite connection to the NEXUS database without configuration PRAGMAs."""
    path = _resolve_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=5)
    # Use explicit BEGIN IMMEDIATE / COMMIT / ROLLBACK for atomic operations.
    if hasattr(db, "isolation_level"):
        db.isolation_level = None
    return db


def _in_transaction(db: sqlite3.Connection) -> bool:
    return bool(getattr(db, "in_transaction", False))


def _rollback_quietly(db: sqlite3.Connection) -> None:
    if _in_transaction(db):
        try:
            db.execute("ROLLBACK")
        except sqlite3.Error:
            pass


def _table_columns(db: sqlite3.Connection, table_name: str) -> list[str]:
    rows = db.execute(f"PRAGMA table_info({table_name})").fetchall()
    return [row[1] for row in rows]


def _ensure_system_events_schema(db: sqlite3.Connection) -> None:
    columns = _table_columns(db, "system_events")
    if not columns:
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS system_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                component TEXT NOT NULL,
                event_type TEXT NOT NULL,
                message TEXT NOT NULL,
                details TEXT,
                event_id TEXT
            )
            """
        )
    elif "event_id" not in columns:
        db.execute("ALTER TABLE system_events ADD COLUMN event_id TEXT")

    updated_columns = _table_columns(db, "system_events")
    missing = [col for col in _REQUIRED_EVENT_COLUMNS if col not in updated_columns]
    if missing:
        raise StartupRecoveryError(
            f"system_events schema missing required column(s): {', '.join(missing)}"
        )

    db.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_system_events_event_id
        ON system_events(event_id)
        WHERE event_id IS NOT NULL
        """
    )


def _create_outbox_table(db: sqlite3.Connection, table_name: str) -> None:
    db.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {table_name} (
            outbox_id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id TEXT NOT NULL UNIQUE,
            timestamp TEXT NOT NULL,
            component TEXT NOT NULL,
            event_type TEXT NOT NULL,
            message TEXT NOT NULL,
            details TEXT,
            created_at TEXT NOT NULL
        )
        """
    )


def _ensure_event_outbox_schema(db: sqlite3.Connection) -> None:
    columns = _table_columns(db, "event_outbox")
    if not columns:
        _create_outbox_table(db, "event_outbox")
        return

    if "outbox_id" not in columns:
        required_legacy = ("event_id", "timestamp", "component", "event_type", "message")
        missing_legacy = [col for col in required_legacy if col not in columns]
        if missing_legacy:
            raise StartupRecoveryError(
                "Legacy event_outbox schema cannot be migrated; missing column(s): "
                + ", ".join(missing_legacy)
            )
        details_expr = "details" if "details" in columns else "NULL"
        created_expr = "COALESCE(created_at, timestamp)" if "created_at" in columns else "timestamp"

        db.execute("DROP TABLE IF EXISTS event_outbox_v53_new")
        _create_outbox_table(db, "event_outbox_v53_new")
        db.execute(
            f"""
            INSERT INTO event_outbox_v53_new (
                event_id,
                timestamp,
                component,
                event_type,
                message,
                details,
                created_at
            )
            SELECT
                event_id,
                timestamp,
                component,
                event_type,
                message,
                {details_expr},
                {created_expr}
            FROM event_outbox
            ORDER BY rowid ASC
            """
        )
        db.execute("DROP TABLE event_outbox")
        db.execute("ALTER TABLE event_outbox_v53_new RENAME TO event_outbox")

    final_columns = _table_columns(db, "event_outbox")
    missing = [col for col in _REQUIRED_OUTBOX_COLUMNS if col not in final_columns]
    if missing:
        raise StartupRecoveryError(
            f"event_outbox schema missing required column(s): {', '.join(missing)}"
        )


def initialize_outbox(db_path: Path | None = None) -> None:
    """Initialize and additively migrate ``system_events`` and ``event_outbox``.

    Preserves all existing ``system_events`` and ``system_readings`` records and
    migrates any earlier ``event_outbox`` schema lacking ``outbox_id`` atomically
    while preserving FIFO ordering.
    """
    with closing(_connect(db_path)) as db:
        tx_started = False
        try:
            db.execute("BEGIN IMMEDIATE")
            tx_started = True
            _ensure_system_events_schema(db)
            _ensure_event_outbox_schema(db)
            db.execute("COMMIT")
            tx_started = False
        except BaseException:
            if tx_started:
                _rollback_quietly(db)
            raise


def count_pending_events(db_path: Path | None = None) -> int:
    """Return the number of pending events stored in ``event_outbox``."""
    with closing(_connect(db_path)) as db:
        row = db.execute("SELECT COUNT(*) FROM event_outbox").fetchone()
        return int(row[0]) if row is not None else 0


def _safe_count_pending(db_path: Path | None = None) -> int | None:
    try:
        return count_pending_events(db_path=db_path)
    except Exception:
        return None


def _event_exists_in_tables(db: sqlite3.Connection, event_id: str) -> bool:
    in_outbox = db.execute(
        "SELECT 1 FROM event_outbox WHERE event_id = ? LIMIT 1",
        (event_id,),
    ).fetchone()
    if in_outbox is not None:
        return True
    in_events = db.execute(
        "SELECT 1 FROM system_events WHERE event_id = ? LIMIT 1",
        (event_id,),
    ).fetchone()
    return in_events is not None


def enqueue_event_with_status(
    event: PendingEvent,
    *,
    db_path: Path | None = None,
    max_pending: int = MAX_PENDING_EVENTS,
) -> str:
    """Persist ``event`` in the durable SQLite outbox idempotently.

    Returns ``"inserted"`` when a new row is added, or ``"duplicate"`` when
    ``event.event_id`` is already present in ``event_outbox`` or ``system_events``.
    Raises ``OutboxFullError`` when the outbox has reached ``max_pending``.
    """
    if not isinstance(event, PendingEvent):
        raise TypeError("event must be a PendingEvent instance")
    if max_pending <= 0:
        raise ValueError("max_pending must be positive")

    created_at = datetime.now().isoformat(timespec="seconds")

    with closing(_connect(db_path)) as db:
        tx_started = False
        try:
            db.execute("BEGIN IMMEDIATE")
            tx_started = True

            if _event_exists_in_tables(db, event.event_id):
                db.execute("COMMIT")
                tx_started = False
                return "duplicate"

            pending_row = db.execute("SELECT COUNT(*) FROM event_outbox").fetchone()
            pending_count = int(pending_row[0]) if pending_row is not None else 0
            if pending_count >= max_pending:
                db.execute("ROLLBACK")
                tx_started = False
                raise OutboxFullError(
                    f"Durable SQLite outbox full ({pending_count}/{max_pending}); "
                    f"cannot enqueue {event.component}/{event.event_type} "
                    f"id={event.event_id}"
                )

            try:
                db.execute(
                    """
                    INSERT INTO event_outbox (
                        event_id,
                        timestamp,
                        component,
                        event_type,
                        message,
                        details,
                        created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event.event_id,
                        event.timestamp,
                        event.component,
                        event.event_type,
                        event.message,
                        event.details,
                        created_at,
                    ),
                )
            except sqlite3.IntegrityError:
                if _event_exists_in_tables(db, event.event_id):
                    db.execute("COMMIT")
                    tx_started = False
                    return "duplicate"
                raise

            db.execute("COMMIT")
            tx_started = False
            return "inserted"
        except BaseException:
            if tx_started:
                _rollback_quietly(db)
            raise


def enqueue_event(
    event: PendingEvent,
    *,
    db_path: Path | None = None,
    max_pending: int = MAX_PENDING_EVENTS,
) -> bool:
    """Enqueue ``event`` durably; return ``True`` if inserted, ``False`` if duplicate."""
    return (
        enqueue_event_with_status(event, db_path=db_path, max_pending=max_pending)
        == "inserted"
    )


def deliver_next_event(db_path: Path | None = None) -> bool:
    """Atomically deliver the oldest pending outbox event into ``system_events``.

    Runs the destination ``INSERT`` and outbox ``DELETE`` on the exact same
    SQLite connection inside a single ``BEGIN IMMEDIATE`` transaction. Any
    ``Exception`` or ``BaseException`` rolls back the entire transaction so the
    event remains in ``event_outbox`` without duplication or loss.

    Returns ``True`` if an event was delivered (or deduplicated and removed),
    or ``False`` if the outbox was empty.
    """
    with closing(_connect(db_path)) as db:
        tx_started = False
        try:
            db.execute("BEGIN IMMEDIATE")
            tx_started = True

            row = db.execute(
                """
                SELECT
                    outbox_id,
                    event_id,
                    timestamp,
                    component,
                    event_type,
                    message,
                    details
                FROM event_outbox
                ORDER BY outbox_id ASC
                LIMIT 1
                """
            ).fetchone()

            if row is None:
                db.execute("COMMIT")
                tx_started = False
                return False

            outbox_id, event_id, timestamp, component, event_type, message, details = row

            existing = db.execute(
                "SELECT 1 FROM system_events WHERE event_id = ? LIMIT 1",
                (event_id,),
            ).fetchone()

            if existing is None:
                try:
                    db.execute(
                        """
                        INSERT INTO system_events (
                            timestamp,
                            component,
                            event_type,
                            message,
                            details,
                            event_id
                        )
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (timestamp, component, event_type, message, details, event_id),
                    )
                except sqlite3.IntegrityError:
                    dup_check = db.execute(
                        "SELECT 1 FROM system_events WHERE event_id = ? LIMIT 1",
                        (event_id,),
                    ).fetchone()
                    if dup_check is None:
                        raise

            db.execute(
                "DELETE FROM event_outbox WHERE outbox_id = ?",
                (outbox_id,),
            )

            db.execute("COMMIT")
            tx_started = False
            return True
        except BaseException:
            if tx_started:
                _rollback_quietly(db)
            raise


def deliver_pending_events(
    *,
    max_writes: int = MAX_EVENT_WRITES_PER_CYCLE,
    db_path: Path | None = None,
) -> int:
    """Deliver up to ``max_writes`` pending outbox events in strict FIFO order.

    Stops at the first delivery failure to preserve original ordering.
    """
    if max_writes <= 0:
        raise ValueError("max_writes must be positive")

    delivered = 0
    for _ in range(max_writes):
        try:
            moved = deliver_next_event(db_path=db_path)
        except Exception as exc:
            print(
                f"[{now()}] Monitor error: {type(exc).__name__} {exc}",
                flush=True,
            )
            return delivered
        if not moved:
            return delivered
        delivered += 1
    return delivered


def recover_pending_events(
    *,
    db_path: Path | None = None,
    batch_size: int = MAX_EVENT_WRITES_PER_CYCLE,
) -> int:
    """Drain all pending outbox events at startup in atomic FIFO batches.

    Increments the cumulative ``delivered`` counter immediately after each
    committed delivery so mid-batch failures report accurate partial progress.
    Raises ``StartupRecoveryError`` if delivery fails or rows remain pending.
    """
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")

    initial_pending = count_pending_events(db_path=db_path)
    if initial_pending == 0:
        return 0

    print(
        f"[{now()}] Startup recovery: found {initial_pending} pending durable event(s).",
        flush=True,
    )

    delivered = 0
    while True:
        batch_delivered = 0
        for _ in range(batch_size):
            try:
                moved = deliver_next_event(db_path=db_path)
            except Exception as exc:
                remaining = _safe_count_pending(db_path=db_path)
                remaining_text = str(remaining) if remaining is not None else "unknown"
                raise StartupRecoveryError(
                    f"Startup recovery delivery failed after delivering "
                    f"{delivered}/{initial_pending} event(s) "
                    f"(remaining={remaining_text}): {type(exc).__name__}: {exc}"
                ) from exc
            if not moved:
                break
            delivered += 1
            batch_delivered += 1
        if batch_delivered == 0:
            break

    remaining = count_pending_events(db_path=db_path)
    if remaining != 0:
        raise StartupRecoveryError(
            f"Startup recovery incomplete: {remaining} event(s) still pending "
            f"after delivering {delivered}/{initial_pending} event(s)."
        )

    print(
        f"[{now()}] Startup recovery complete: delivered {delivered} pending event(s).",
        flush=True,
    )
    return delivered


def detect_issues(
    system: dict[str, Any],
    network: dict[str, Any],
    internet_state: str,
) -> dict[str, str]:
    """Detect threshold and connectivity issues using v5.2 rules."""
    issues: dict[str, str] = {}

    if system["cpu_percent"] >= 85:
        issues["cpu"] = "CPU usage 85% se zyada hai."

    if system["ram_percent"] >= 85:
        issues["memory"] = "RAM usage 85% se zyada hai."

    if system["disk_percent"] >= 90:
        issues["storage"] = "Storage 90% se zyada bhar chuki hai."

    # P1-B: sirf tab suppress jab adapter ne pakka bataya ho ke Wi-Fi
    # hardware nahi (False). None = pata nahi, alert chalne do.
    if network.get("wifi_present") is not False and not network["wifi_connected"]:
        issues["wifi"] = "Wi-Fi disconnected hai."

    # Wi-Fi disconnected hone par alag internet alert nahi.
    if network["wifi_connected"] and internet_state == "unavailable":
        issues["internet"] = "Internet connectivity test fail hua."

    return issues


def investigate(component: str) -> str:
    """Inspect top processes for CPU or memory alerts (v5.2 compatible)."""
    if component not in ("cpu", "memory"):
        return ""

    try:
        report = analyze_processes(limit=3)
        key = "top_cpu_processes" if component == "cpu" else "top_ram_processes"
        processes = report[key]
        if not processes:
            return ""
        top = processes[0]
        print(
            f"[NEXUS] Top {component} process:",
            top["name"],
            f"PID={top['pid']}",
            flush=True,
        )
        return f"Top process: {top['name']}"
    except Exception as exc:
        print(
            "[NEXUS] Investigation error:",
            type(exc).__name__,
            flush=True,
        )
        return ""


def _startup_initialize() -> None:
    def _cleanup():
        try:
            deleted = cleanup_old_readings(days=30)
            if deleted:
                print(f"[{now()}] Cleanup: deleted {deleted} old reading(s)", flush=True)
        except Exception as exc:
            print(f"[{now()}] Cleanup skipped: {type(exc).__name__}", flush=True)

    for step_name, action in (
        ("initialize()", initialize),
        ("cleanup_old_readings(30)", _cleanup),
        ("initialize_events()", initialize_events),
        ("initialize_outbox()", initialize_outbox),
        ("recover_pending_events()", recover_pending_events),
    ):
        try:
            action()
        except Exception as exc:
            raise StartupRecoveryError(
                f"Startup step {step_name} failed: {type(exc).__name__}: {exc}"
            ) from exc


def main() -> int:
    """Run the NEXUS-AI Proactive Monitoring Engine v5.3.0 main loop."""
    print(f"\n=== NEXUS PROACTIVE MONITOR v{__version__} ===")
    print(f"Release tag: {__release_tag__}")
    print(f"Code identity: {__code_identity__}")
    print(f"System interval: {CHECK_INTERVAL} seconds")
    print(f"Internet interval: {INTERNET_INTERVAL} seconds")
    print("Mode: Local / Offline-first (Durable SQLite Outbox)")
    print("Stop: Ctrl+C\n", flush=True)

    try:
        _startup_initialize()
    except Exception as exc:
        print(
            f"[{now()}] CRITICAL: startup failed; monitoring loop aborted "
            f"and pending outbox records were preserved. {exc}",
            flush=True,
        )
        return 1

    active: dict[str, str] = {}
    # P1-C: restore active alerts from DB (survives restart)
    try:
        restored = load_active_alerts()
        active.update(restored)
        if restored:
            print(
                f"[{now()}] State restore: {len(restored)} active alert(s) loaded from DB: "
                f"{', '.join(sorted(restored.keys()))}",
                flush=True,
            )
    except Exception as exc:
        print(
            f"[{now()}] State restore error: {type(exc).__name__} {exc}",
            flush=True,
        )
    retry_buffer: deque[PendingEvent] = deque()
    retry_overflow_count = 0
    outbox_overflow_count = 0
    notified_event_ids: set[str] = set()
    notified_order: deque[str] = deque()

    cpu_policy = AlertPolicy(
        high_threshold=85,
        recovery_threshold=60,
        high_checks=3,
        recovery_checks=2,
    )
    ram_policy = AlertPolicy(
        high_threshold=85,
        recovery_threshold=70,
        high_checks=3,
        recovery_checks=2,
    )

    internet_state = "unknown"
    internet_failures = 0
    next_internet_check = 0.0
    # P1-C: restored alerts ke liye policy/counter bhi restore karo,
    # warna recovery kabhi nahi aati ya jhooti aati hai.
    cpu_policy.active = "cpu" in active
    ram_policy.active = "memory" in active
    wifi_failures = CONFIRM_CHECKS if "wifi" in active else 0

    def mark_notified(event_id: str) -> bool:
        """Return ``True`` if notification has not yet been attempted for ``event_id``."""
        if event_id in notified_event_ids:
            return False
        if len(notified_order) >= MAX_NOTIFIED_EVENT_IDS:
            oldest = notified_order.popleft()
            notified_event_ids.discard(oldest)
        notified_order.append(event_id)
        notified_event_ids.add(event_id)
        return True

    def notify_once(event: PendingEvent) -> None:
        if not mark_notified(event.event_id):
            return
        title = "NEXUS SYSTEM ALERT" if event.event_type == "alert" else "NEXUS RECOVERY"
        notice = event.message + ("\n" + event.details if event.details else "")
        try:
            send_notification(title, notice, urgency="normal")
        except Exception as exc:
            print(f"[{now()}] Notification error: {type(exc).__name__}", flush=True)

    def retain_for_retry(event: PendingEvent, reason: str) -> None:
        nonlocal retry_overflow_count
        if len(retry_buffer) >= MAX_ENQUEUE_RETRY_BUFFER:
            retry_overflow_count += 1
            print(
                f"[{now()}] CRITICAL: retry buffer full; "
                f"{event.component}/{event.event_type} id={event.event_id} NOT retained "
                f"({reason}; total lost={retry_overflow_count})",
                flush=True,
            )
            return
        retry_buffer.append(event)

    def flush_retry_buffer() -> int:
        nonlocal outbox_overflow_count
        flushed = 0
        for _ in range(MAX_ENQUEUE_RETRIES_PER_CYCLE):
            if not retry_buffer:
                return flushed
            event = retry_buffer[0]
            try:
                enqueue_event_with_status(event, max_pending=MAX_PENDING_EVENTS)
            except OutboxFullError as exc:
                outbox_overflow_count += 1
                print(
                    f"[{now()}] CRITICAL: durable outbox full during retry; "
                    f"retaining {event.component}/{event.event_type} id={event.event_id} "
                    f"in retry buffer (total outbox rejections={outbox_overflow_count}): {exc}",
                    flush=True,
                )
                return flushed
            except Exception as exc:
                print(
                    f"[{now()}] Monitor error: {type(exc).__name__} {exc}",
                    flush=True,
                )
                return flushed
            retry_buffer.popleft()
            flushed += 1
        return flushed

    def record_transition(
        component: str,
        event_type: str,
        message: str,
        details: str | None = None,
    ) -> None:
        """Persist transition durably (or retain in FIFO retry buffer) and notify once."""
        nonlocal outbox_overflow_count
        observed_at = datetime.now().isoformat(timespec="seconds")
        event = PendingEvent(
            event_id=generate_event_id(),
            timestamp=observed_at,
            component=component,
            event_type=event_type,
            message=message,
            details=details,
        )

        # Preserve strict FIFO order when earlier transitions await retry.
        if retry_buffer:
            retain_for_retry(event, reason="earlier transition awaiting retry")
        else:
            try:
                enqueue_event_with_status(event, max_pending=MAX_PENDING_EVENTS)
            except OutboxFullError as exc:
                outbox_overflow_count += 1
                print(
                    f"[{now()}] CRITICAL: durable outbox full; "
                    f"{component}/{event_type} id={event.event_id} NOT queued in outbox "
                    f"(total outbox rejections={outbox_overflow_count}): {exc}",
                    flush=True,
                )
                retain_for_retry(event, reason="outbox full")
            except Exception as exc:
                print(
                    f"[{now()}] Monitor error: {type(exc).__name__} {exc}",
                    flush=True,
                )
                retain_for_retry(event, reason=f"enqueue failed: {type(exc).__name__}")

        notify_once(event)

    try:
        while True:
            cycle_start = time.monotonic()

            # Retry any previously un-enqueued transitions before observing new ones
            # so FIFO order and timestamps remain intact across cycles.
            flush_retry_buffer()

            try:
                system = get_system_status()
                network = get_network_status()

                # P1-A: Wi-Fi hysteresis — 2 consecutive disconnected checks
                if not network["wifi_connected"]:
                    wifi_failures += 1
                    internet_state = "unknown"
                    internet_failures = 0
                    next_internet_check = 0.0
                else:
                    wifi_failures = 0
                if network["wifi_connected"] and cycle_start >= next_internet_check:
                    result = check_internet()
                    if result["internet_available"]:
                        internet_failures = 0
                        internet_state = "available"
                    else:
                        internet_failures += 1
                        internet_state = (
                            "unavailable"
                            if internet_failures >= CONFIRM_CHECKS
                            else "unknown"
                        )
                    next_internet_check = time.monotonic() + INTERNET_INTERVAL

                try:
                    save_reading(system, network, internet_state)
                except Exception as exc:
                    print(
                        f"[{now()}] Monitor error: {type(exc).__name__} {exc}",
                        flush=True,
                    )

                cpu_event = cpu_policy.update(system["cpu_percent"])
                ram_event = ram_policy.update(system["ram_percent"])
                for component, event_type, message in (
                    ("cpu", cpu_event, "CPU usage sustained high hai."),
                    ("memory", ram_event, "RAM usage sustained high hai."),
                ):
                    if event_type == "alert":
                        details = investigate(component)
                        notice = message + ("\n" + details if details else "")
                        print(f"[{now()}] ALERT: {notice}", flush=True)
                        active[component] = message
                        try:
                            set_active_alert(component, message)
                        except Exception as exc:
                            print(
                                f"[{now()}] State persist error: {type(exc).__name__}",
                                flush=True,
                            )
                        record_transition(component, "alert", message, details or None)
                    elif event_type == "recovered":
                        print(f"[{now()}] RECOVERED: {component}", flush=True)
                        active.pop(component, None)
                        try:
                            clear_active_alert(component)
                        except Exception as exc:
                            print(
                                f"[{now()}] State clear error: {type(exc).__name__}",
                                flush=True,
                            )
                        record_transition(
                            component, "recovered", f"{component} normal ho gaya."
                        )

                effective_network = dict(network)
                effective_network["wifi_connected"] = (
                    network["wifi_connected"] or wifi_failures < CONFIRM_CHECKS
                )
                other_issues = detect_issues(
                    {**system, "cpu_percent": 0, "ram_percent": 0},
                    effective_network,
                    internet_state,
                )
                for component, message in other_issues.items():
                    if component not in active:
                        active[component] = message
                        try:
                            set_active_alert(component, message)
                        except Exception as exc:
                            print(
                                f"[{now()}] State persist error: {type(exc).__name__}",
                                flush=True,
                            )
                        record_transition(component, "alert", message)

                for component in ("storage", "wifi", "internet"):
                    if component in active and component not in other_issues:
                        if component == "internet" and internet_state != "available":
                            continue
                        active.pop(component, None)
                        try:
                            clear_active_alert(component)
                        except Exception as exc:
                            print(
                                f"[{now()}] State clear error: {type(exc).__name__}",
                                flush=True,
                            )
                        record_transition(
                            component, "recovered", f"{component} normal ho gaya."
                        )

                print(
                    f"[{now()}] "
                    f"CPU={system['cpu_percent']}% | "
                    f"RAM={system['ram_percent']}% | "
                    f"Disk={system['disk_percent']}% | "
                    f"Wi-Fi={'ON' if network['wifi_connected'] else 'OFF'} | "
                    f"Internet={internet_state}",
                    flush=True,
                )

            except Exception as exc:
                print(
                    f"[{now()}] Monitor error: {type(exc).__name__} {exc}",
                    flush=True,
                )

            # Retry buffer flush and outbox delivery run even if sensing failed.
            flush_retry_buffer()
            deliver_pending_events(max_writes=MAX_EVENT_WRITES_PER_CYCLE)

            elapsed = time.monotonic() - cycle_start
            time.sleep(max(0.0, CHECK_INTERVAL - elapsed))

    except KeyboardInterrupt:
        print(f"\n✅ NEXUS v{__version__} stopped safely.", flush=True)
        remaining_outbox = _safe_count_pending()
        if remaining_outbox is None:
            print(
                "CRITICAL: unable to read pending durable outbox count at shutdown.",
                flush=True,
            )
        if (
            (remaining_outbox is not None and remaining_outbox > 0)
            or retry_buffer
            or outbox_overflow_count
            or retry_overflow_count
        ):
            durable_text = (
                str(remaining_outbox) if remaining_outbox is not None else "unknown"
            )
            print(
                f"CRITICAL: shutdown status — "
                f"{durable_text} durable pending event(s) retained in outbox; "
                f"{len(retry_buffer)} in-memory retry event(s) (NOT durable across restart); "
                f"{outbox_overflow_count} outbox capacity rejection(s); "
                f"{retry_overflow_count} retry buffer overflow loss(es).",
                flush=True,
            )
        return 0


if __name__ == "__main__":
    raise SystemExit(main())

