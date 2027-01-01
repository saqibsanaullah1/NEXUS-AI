"""NEXUS-AI v5.3.0 — Durable SQLite Outbox Integration Test Suite.

Project:       NEXUS-AI
Component:     Proactive Monitoring Engine
Version:       5.3.6
Release Tag:   v5.3.6
Code Identity: NEXUS-PM-5.3.0-DURABLE-SQLITE-OUTBOX

Fresh rebuild from the intact v5.2 baseline bundle.
Run strictly isolated from the snapshot root:

    python3 -I -B -S tests/test_monitor_v5_3_integration.py -v

Every test owns an isolated temporary SQLite database and never touches
``~/.local/share/nexus-ai/history.db``. Live socket, subprocess, and psutil
operations are blocked for the entire module lifetime.
"""

from __future__ import annotations

import io
import os
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack, closing, redirect_stdout
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
START = datetime(2026, 12, 27, 12, 0, 0)
INTERVAL = 15
REAL_CONNECT = sqlite3.connect
REAL_MKDIR = Path.mkdir

CPU_ON = ("cpu", "alert")
CPU_OFF = ("cpu", "recovered")
MEM_ON = ("memory", "alert")
MEM_OFF = ("memory", "recovered")
DISK_ON = ("storage", "alert")
DISK_OFF = ("storage", "recovered")
WIFI_OFFLINE = ("wifi", "alert")
WIFI_ONLINE = ("wifi", "recovered")
NET_OFF = ("internet", "alert")
NET_ON = ("internet", "recovered")


class SandboxViolation(BaseException):
    """Escape catch-all Exception handlers on any isolation breach."""


def forbidden(*args, **kwargs):
    raise SandboxViolation("Unexpected live I/O or SQLite access outside the fixture")


class SensorStub(ModuleType):
    """Block accidental real psutil sensor reads."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        raise SandboxViolation(f"Unexpected real sensor operation: psutil.{name}")


def setUpModule():
    global monitor, history_store, event_store
    enter = unittest.enterModuleContext
    enter(patch.object(sys, "path", [str(ROOT), *sys.path]))
    enter(patch.dict(sys.modules, {"psutil": SensorStub("psutil")}))
    enter(patch.object(socket, "getaddrinfo", forbidden))
    enter(patch.object(socket.socket, "connect", forbidden))
    enter(patch.object(socket.socket, "connect_ex", forbidden))
    enter(patch.object(subprocess, "Popen", forbidden))
    enter(patch.object(sqlite3, "connect", forbidden))
    enter(patch.object(sqlite3.dbapi2, "connect", forbidden))

    from nexus_core import event_store, history_store
    from nexus_core import proactive_monitor_v5_3 as monitor

    for module in (monitor, history_store, event_store):
        if Path(module.__file__).resolve().parent != ROOT / "nexus_core":
            raise SandboxViolation(f"Unexpected source location for {module.__name__}")


@dataclass(frozen=True)
class Frame:
    cpu: float = 20.0
    ram: float = 30.0
    disk: float = 40.0
    wifi: bool = True
    internet: bool = True


def cpu_frames(*values):
    return [Frame(cpu=value) for value in values]


def timestamp(cycle: int) -> datetime:
    return START + timedelta(seconds=(cycle - 1) * INTERVAL)


class RecordingConn:
    """Wrapper around a real sqlite3.Connection recording SQL statements and ops."""

    def __init__(self, inner: sqlite3.Connection, conn_id: int, log: list):
        self._inner = inner
        self.conn_id = conn_id
        self._log = log

    @property
    def in_transaction(self) -> bool:
        return self._inner.in_transaction

    @property
    def isolation_level(self):
        return self._inner.isolation_level

    @isolation_level.setter
    def isolation_level(self, value):
        self._inner.isolation_level = value

    def execute(self, sql, parameters=()):
        self._log.append((self.conn_id, sql))
        return self._inner.execute(sql, parameters)

    def executescript(self, sql_script):
        self._log.append((self.conn_id, sql_script))
        return self._inner.executescript(sql_script)

    def commit(self):
        self._log.append((self.conn_id, "COMMIT"))
        return self._inner.commit()

    def rollback(self):
        self._log.append((self.conn_id, "ROLLBACK"))
        return self._inner.rollback()

    def set_authorizer(self, callback):
        return self._inner.set_authorizer(callback)

    def close(self):
        return self._inner.close()

    def __enter__(self):
        self._inner.__enter__()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return self._inner.__exit__(exc_type, exc_val, exc_tb)


class InterruptConn(RecordingConn):
    """Raise a caller-supplied exception or BaseException after matching SQL."""

    def __init__(self, inner: sqlite3.Connection, conn_id: int, log: list, trigger):
        super().__init__(inner, conn_id, log)
        self._trigger = trigger

    def execute(self, sql, parameters=()):
        result = super().execute(sql, parameters)
        exc = self._trigger(self.conn_id, sql, parameters)
        if exc is not None:
            raise exc
        return result


class Run:
    """Execute ``monitor.main()`` across deterministic frames against an isolated DB."""

    def __init__(
        self,
        case: unittest.TestCase,
        directory: Path,
        frames: list[Frame],
        *,
        fail_inserts=(),
        fail_deletes=(),
        fail_notice_cycles=(),
        fail_reads=(),
        max_pending: int | None = None,
        max_writes: int | None = None,
        max_retry_buffer: int | None = None,
        max_retry_per_cycle: int | None = None,
        max_notified_ids: int | None = None,
        db_name: str = "test-history.sqlite3",
        conn_factory=None,
    ):
        self.case = case
        self.db_path = directory / db_name
        self.frames = frames
        self.cycle = 1
        self.expected_insert_denials = set(fail_inserts)
        self.expected_delete_denials = set(fail_deletes)
        self.expected_read_denials = set(fail_reads)
        self.fail_notice_cycles = set(fail_notice_cycles)
        self.max_pending = max_pending
        self.max_writes = max_writes
        self.max_retry_buffer = max_retry_buffer
        self.max_retry_per_cycle = max_retry_per_cycle
        self.max_notified_ids = max_notified_ids
        self.conn_factory = conn_factory

        self.denied_inserts: list[tuple[int, str]] = []
        self.denied_deletes: list[tuple[int, str]] = []
        self.denied_reads: list[tuple[int, str]] = []
        self.connections: list = []
        self.sql_log: list[tuple[int, str]] = []
        self.open_count = 0
        self.notices: list[tuple[int, str, str]] = []
        self.probes: list[int] = []
        self.finished_cycles = 0
        self.return_code: int | None = None
        self.log = ""
        self.events: list[tuple] = []
        self.readings: list[tuple] = []
        self.outbox: list[tuple] = []

    def authorize(self, operation, table, column, database, source):
        if operation in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH):
            return sqlite3.SQLITE_DENY
        point = (self.cycle, table)
        if (
            operation == sqlite3.SQLITE_INSERT
            and point in self.expected_insert_denials
            and point not in self.denied_inserts
        ):
            self.denied_inserts.append(point)
            return sqlite3.SQLITE_DENY
        if (
            operation == sqlite3.SQLITE_DELETE
            and point in self.expected_delete_denials
            and point not in self.denied_deletes
        ):
            self.denied_deletes.append(point)
            return sqlite3.SQLITE_DENY
        if (
            operation == sqlite3.SQLITE_READ
            and point in self.expected_read_denials
            and point not in self.denied_reads
        ):
            self.denied_reads.append(point)
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    def connect(self, database, *args, **kwargs):
        if os.fspath(database) != str(self.db_path) or kwargs.get("uri"):
            raise SandboxViolation(f"Rejected SQLite target: {database!r}")
        raw = REAL_CONNECT(self.db_path, *args, **kwargs)
        raw.set_authorizer(self.authorize)
        self.open_count += 1
        conn_id = self.open_count
        if self.conn_factory is not None:
            wrapped = self.conn_factory(raw, conn_id, self.sql_log)
        else:
            wrapped = RecordingConn(raw, conn_id, self.sql_log)
        self.connections.append(wrapped)
        return wrapped

    def mkdir_in_fixture(self, directory, *args, **kwargs):
        if directory != self.db_path.parent:
            raise SandboxViolation(f"Unexpected directory creation: {directory!r}")
        return REAL_MKDIR(directory, *args, **kwargs)

    def close_connections(self):
        for conn in self.connections:
            try:
                conn.close()
            except Exception:
                pass
        self.connections.clear()

    def system(self):
        frame = self.frames[self.cycle - 1]
        return {
            "cpu_percent": frame.cpu,
            "ram_percent": frame.ram,
            "disk_percent": frame.disk,
        }

    def network(self):
        return {"wifi_connected": self.frames[self.cycle - 1].wifi}

    def internet(self):
        self.probes.append(self.cycle)
        return {"internet_available": self.frames[self.cycle - 1].internet}

    def notify(self, title, message, urgency="normal"):
        if self.cycle in self.fail_notice_cycles:
            raise RuntimeError("synthetic notification failure")
        self.notices.append((self.cycle, title, message))
        return True

    def sleep(self, seconds):
        self.case.assertEqual(seconds, INTERVAL)
        self.finished_cycles += 1
        if self.finished_cycles == len(self.frames):
            raise KeyboardInterrupt
        self.cycle += 1

    def readback(self):
        self.close_connections()
        with closing(REAL_CONNECT(self.db_path)) as reader:
            self.case.assertEqual(
                reader.execute("PRAGMA database_list").fetchall(),
                [(0, "main", str(self.db_path))],
            )
            tables = {
                r[0]
                for r in reader.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            self.events = (
                reader.execute(
                    "SELECT id, timestamp, component, event_type, message, details, event_id "
                    "FROM system_events ORDER BY id"
                ).fetchall()
                if "system_events" in tables
                else []
            )
            self.readings = (
                reader.execute(
                    "SELECT id, timestamp, cpu_percent, ram_percent, disk_percent, "
                    "wifi_connected, internet_state FROM system_readings ORDER BY id"
                ).fetchall()
                if "system_readings" in tables
                else []
            )
            self.outbox = (
                reader.execute(
                    "SELECT outbox_id, event_id, timestamp, component, event_type, "
                    "message, details, created_at FROM event_outbox ORDER BY outbox_id"
                ).fetchall()
                if "event_outbox" in tables
                else []
            )

    def execute(self, *, expect_exit_code: int = 0, extra_patches=None):
        clock = SimpleNamespace(
            monotonic=lambda: (self.cycle - 1) * INTERVAL,
            sleep=self.sleep,
        )
        wall = SimpleNamespace(now=lambda: timestamp(self.cycle))
        processes = {
            "top_cpu_processes": [{"name": "fixture-cpu", "pid": 17}],
            "top_ram_processes": [{"name": "fixture-ram", "pid": 18}],
        }
        buf = io.StringIO()
        with ExitStack() as stack:
            stack.callback(self.close_connections)
            for store in (history_store, event_store):
                stack.enter_context(patch.object(store, "DB_PATH", self.db_path))
                stack.enter_context(patch.object(store, "datetime", wall))
            for api in (sqlite3, sqlite3.dbapi2):
                stack.enter_context(patch.object(api, "connect", self.connect))
            stack.enter_context(
                patch.object(Path, "mkdir", autospec=True, side_effect=self.mkdir_in_fixture)
            )
            stack.enter_context(
                patch.multiple(
                    monitor,
                    get_system_status=self.system,
                    get_network_status=self.network,
                    check_internet=self.internet,
                    analyze_processes=lambda limit: processes,
                    send_notification=self.notify,
                    time=clock,
                    datetime=wall,
                )
            )
            if self.max_pending is not None:
                stack.enter_context(patch.object(monitor, "MAX_PENDING_EVENTS", self.max_pending))
            if self.max_writes is not None:
                stack.enter_context(
                    patch.object(monitor, "MAX_EVENT_WRITES_PER_CYCLE", self.max_writes)
                )
            if self.max_retry_buffer is not None:
                stack.enter_context(
                    patch.object(monitor, "MAX_ENQUEUE_RETRY_BUFFER", self.max_retry_buffer)
                )
            if self.max_retry_per_cycle is not None:
                stack.enter_context(
                    patch.object(monitor, "MAX_ENQUEUE_RETRIES_PER_CYCLE", self.max_retry_per_cycle)
                )
            if self.max_notified_ids is not None:
                stack.enter_context(
                    patch.object(monitor, "MAX_NOTIFIED_EVENT_IDS", self.max_notified_ids)
                )
            if extra_patches:
                for ctx in extra_patches:
                    stack.enter_context(ctx)
            with redirect_stdout(buf):
                self.return_code = monitor.main()
        self.log = buf.getvalue()
        self.case.assertEqual(self.return_code, expect_exit_code, self.log)
        if expect_exit_code == 0:
            self.case.assertEqual(self.finished_cycles, len(self.frames))
            self.case.assertIn("stopped safely", self.log)
        self.readback()
        return self

    def pairs(self):
        return [(row[2], row[3]) for row in self.events]

    def transitions(self):
        return [(row[1], row[2], row[3]) for row in self.events]


class MonitorV53IntegrationTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(
            tempfile.TemporaryDirectory(prefix=".nexus-v53-", dir=ROOT / "tests")
        )
        self.directory = Path(temp)
        self.db_path = self.directory / "fixture.sqlite3"

    def _connect_fixture(self):
        return closing(REAL_CONNECT(self.db_path))

    def _patch_env(self, *, wall=None, conn_fn=None):
        stack = ExitStack()
        stack.enter_context(patch.object(history_store, "DB_PATH", self.db_path))
        stack.enter_context(patch.object(event_store, "DB_PATH", self.db_path))
        if wall is not None:
            stack.enter_context(patch.object(monitor, "datetime", wall))
            stack.enter_context(patch.object(event_store, "datetime", wall))
            stack.enter_context(patch.object(history_store, "datetime", wall))
        if conn_fn is None:
            conn_fn = self._strict_connect
        stack.enter_context(patch.object(sqlite3, "connect", conn_fn))
        stack.enter_context(patch.object(sqlite3.dbapi2, "connect", conn_fn))
        stack.enter_context(
            patch.object(Path, "mkdir", autospec=True, side_effect=self._mkdir_in_fixture)
        )
        return stack

    def _strict_connect(self, database, *args, **kwargs):
        if os.fspath(database) != str(self.db_path) or kwargs.get("uri"):
            raise SandboxViolation(f"Rejected SQLite target: {database!r}")
        conn = REAL_CONNECT(self.db_path, *args, **kwargs)
        conn.set_authorizer(
            lambda op, *_: sqlite3.SQLITE_DENY
            if op in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH)
            else sqlite3.SQLITE_OK
        )
        return conn

    def _mkdir_in_fixture(self, directory, *args, **kwargs):
        if directory != self.db_path.parent:
            raise SandboxViolation(f"Unexpected directory creation: {directory!r}")
        return REAL_MKDIR(directory, *args, **kwargs)

    def _seed_outbox(self, events):
        with self._patch_env():
            history_store.initialize()
            event_store.initialize_events()
            monitor.initialize_outbox()
            for ev in events:
                monitor.enqueue_event_with_status(ev)

    def _make_event(self, event_id, offset_s=0, component="cpu", event_type="alert",
                    message="msg", details=None):
        ts = (START + timedelta(seconds=offset_s)).isoformat(timespec="seconds")
        return monitor.PendingEvent(
            event_id=event_id,
            timestamp=ts,
            component=component,
            event_type=event_type,
            message=message,
            details=details,
        )

    def _observe(self, frames, *, extra_patches=None, **options):
        return Run(self, self.directory, frames, **options).execute(extra_patches=extra_patches)

    def assert_at(self, run: Run, expected):
        rows = [
            (timestamp(cycle).isoformat(timespec="seconds"), *pair)
            for cycle, pair in expected
        ]
        self.assertEqual(run.transitions(), rows, run.log)

    # ── Identity & schema policy ──────────────────────────────────────────

    def test_01_project_identity_and_metadata(self):
        self.assertEqual(monitor.__project__, "NEXUS-AI")
        self.assertEqual(monitor.__component__, "Proactive Monitoring Engine")
        self.assertRegex(monitor.__version__, r"^\d+\.\d+\.\d+$")
        self.assertRegex(monitor.__release_tag__, r"^v\d+\.\d+\.\d+$")
        self.assertEqual(monitor.__code_identity__, "NEXUS-PM-5.3.0-DURABLE-SQLITE-OUTBOX")
        self.assertRegex(monitor.MODULE_METADATA["version"], r"^\d+\.\d+\.\d+$")
        self.assertRegex(monitor.MODULE_METADATA["release_tag"], r"^v\d+\.\d+\.\d+$")
        self.assertEqual(
            monitor.MODULE_METADATA["code_identity"], "NEXUS-PM-5.3.0-DURABLE-SQLITE-OUTBOX"
        )
        self.assertIn("NEXUS-PM-5.3.0-DURABLE-SQLITE-OUTBOX", monitor.__doc__)

    def test_02_no_sqlite_configuration_pragmas_issued(self):
        run = self._observe([Frame()])
        pragma_statements = [
            sql for _, sql in run.sql_log if re.search(r"\bPRAGMA\b", sql, re.IGNORECASE)
        ]
        self.assertTrue(pragma_statements)
        # P1-D: allowed PRAGMAs for WAL + concurrency setup (v5.3.1)
        allowed = (
            r"^PRAGMA\s+table_info\(",
            r"^PRAGMA\s+journal_mode=WAL$",
            r"^PRAGMA\s+synchronous=NORMAL$",
            r"^PRAGMA\s+busy_timeout=5000$",
        )
        for stmt in pragma_statements:
            s = stmt.strip()
            self.assertTrue(
                any(re.match(pat, s) for pat in allowed),
                f"Unexpected PRAGMA: {s}",
            )

    def test_03_startup_banner_contains_identity(self):
        run = self._observe([Frame()])
        self.assertRegex(run.log, r"v\d+\.\d+\.\d+")
        self.assertRegex(run.log, r"v\d+\.\d+\.\d+")
        self.assertIn("NEXUS-PM-5.3.0-DURABLE-SQLITE-OUTBOX", run.log)
        self.assertIn("Durable SQLite Outbox", run.log)

    def test_04_pending_event_validation(self):
        ev = self._make_event("valid-1", details="detail")
        self.assertEqual(ev.event_id, "valid-1")
        for bad in ("", "   ", None):
            with self.assertRaises(ValueError):
                monitor.PendingEvent(bad, "2026-12-27T12:00:00", "cpu", "alert", "msg")
        with self.assertRaises(TypeError):
            monitor.PendingEvent("id-1", "2026-12-27T12:00:00", "cpu", "alert", "msg", 123)

    # ── Initialization & additive migrations ──────────────────────────────

    def test_05_initialize_creates_tables_and_unique_index(self):
        with self._patch_env():
            history_store.initialize()
            event_store.initialize_events()
            monitor.initialize_outbox()
        with self._connect_fixture() as db:
            tables = {
                r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            self.assertTrue({"system_readings", "system_events", "event_outbox"} <= tables)
            outbox_cols = [r[1] for r in db.execute("PRAGMA table_info(event_outbox)")]
            self.assertEqual(
                outbox_cols,
                [
                    "outbox_id", "event_id", "timestamp", "component",
                    "event_type", "message", "details", "created_at",
                ],
            )
            indexes = {
                r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='index'")
            }
            self.assertIn("idx_system_events_event_id", indexes)

    def test_06_additive_migration_preserves_legacy_events_and_readings(self):
        with closing(REAL_CONNECT(self.db_path)) as db:
            db.execute(
                """CREATE TABLE system_readings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL, cpu_percent REAL NOT NULL,
                    ram_percent REAL NOT NULL, disk_percent REAL NOT NULL,
                    wifi_connected INTEGER NOT NULL, internet_state TEXT
                )"""
            )
            db.execute(
                """CREATE TABLE system_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL, component TEXT NOT NULL,
                    event_type TEXT NOT NULL, message TEXT NOT NULL, details TEXT
                )"""
            )
            db.execute(
                "INSERT INTO system_readings VALUES (1, '2026-11-01T00:00:00', 11.0, 22.0, 33.0, 1, 'available')"
            )
            db.execute(
                "INSERT INTO system_events VALUES (1, '2026-11-01T00:00:00', 'cpu', 'alert', 'legacy-1', NULL)"
            )
            db.execute(
                "INSERT INTO system_events VALUES (2, '2026-11-01T00:01:00', 'cpu', 'recovered', 'legacy-2', 'ok')"
            )
            db.commit()

        with self._patch_env():
            monitor.initialize_outbox()
            monitor.initialize_outbox()  # Idempotent second call

        with self._connect_fixture() as db:
            readings = db.execute("SELECT * FROM system_readings ORDER BY id").fetchall()
            events = db.execute("SELECT * FROM system_events ORDER BY id").fetchall()
        self.assertEqual(len(readings), 1)
        self.assertEqual(events, [
            (1, "2026-11-01T00:00:00", "cpu", "alert", "legacy-1", None, None),
            (2, "2026-11-01T00:01:00", "cpu", "recovered", "legacy-2", "ok", None),
        ])

    def test_07_migrate_earlier_outbox_without_outbox_id_preserves_fifo(self):
        with closing(REAL_CONNECT(self.db_path)) as db:
            db.execute(
                """CREATE TABLE event_outbox (
                    event_id TEXT NOT NULL UNIQUE,
                    timestamp TEXT NOT NULL,
                    component TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    message TEXT NOT NULL,
                    details TEXT
                )"""
            )
            db.execute(
                "INSERT INTO event_outbox VALUES ('m-1', '2026-11-02T10:00:00', 'cpu', 'alert', 'first', NULL)"
            )
            db.execute(
                "INSERT INTO event_outbox VALUES ('m-2', '2026-11-02T10:00:15', 'memory', 'alert', 'second', 'd2')"
            )
            db.commit()

        with self._patch_env():
            monitor.initialize_outbox()
            delivered = monitor.recover_pending_events()

        self.assertEqual(delivered, 2)
        with self._connect_fixture() as db:
            rows = db.execute(
                "SELECT event_id, timestamp, component, details FROM system_events ORDER BY id"
            ).fetchall()
            self.assertEqual(rows, [
                ("m-1", "2026-11-02T10:00:00", "cpu", None),
                ("m-2", "2026-11-02T10:00:15", "memory", "d2"),
            ])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM event_outbox").fetchone()[0], 0)

    def test_08_migrate_legacy_outbox_missing_required_column_fails_safe(self):
        with closing(REAL_CONNECT(self.db_path)) as db:
            db.execute("CREATE TABLE event_outbox (event_id TEXT, timestamp TEXT)")
            db.commit()
        with self._patch_env():
            with self.assertRaises(monitor.StartupRecoveryError):
                monitor.initialize_outbox()

    # ── Enqueue, idempotency, capacity ────────────────────────────────────

    def test_09_enqueue_inserts_and_counts_pending(self):
        ev = self._make_event("e-1")
        with self._patch_env():
            monitor.initialize_outbox()
            self.assertEqual(monitor.enqueue_event_with_status(ev), "inserted")
            self.assertEqual(monitor.count_pending_events(), 1)

    def test_10_duplicate_event_id_in_outbox_is_idempotent(self):
        ev = self._make_event("dup-1")
        with self._patch_env():
            monitor.initialize_outbox()
            self.assertTrue(monitor.enqueue_event(ev))
            self.assertFalse(monitor.enqueue_event(ev))
            self.assertEqual(monitor.enqueue_event_with_status(ev), "duplicate")
            self.assertEqual(monitor.count_pending_events(), 1)

    def test_11_duplicate_event_id_already_delivered_is_idempotent(self):
        ev = self._make_event("dup-delivered")
        self._seed_outbox([ev])
        with self._patch_env():
            self.assertTrue(monitor.deliver_next_event())
            self.assertEqual(monitor.enqueue_event_with_status(ev), "duplicate")
            self.assertEqual(monitor.count_pending_events(), 0)

    def test_12_enqueue_capacity_raises_outbox_full_error(self):
        with self._patch_env():
            monitor.initialize_outbox()
            monitor.enqueue_event(self._make_event("c-1"), max_pending=2)
            monitor.enqueue_event(self._make_event("c-2"), max_pending=2)
            with self.assertRaises(monitor.OutboxFullError):
                monitor.enqueue_event(self._make_event("c-3"), max_pending=2)
            # Duplicate of existing ID is still recognized cleanly even when full.
            self.assertEqual(
                monitor.enqueue_event_with_status(self._make_event("c-1"), max_pending=2),
                "duplicate",
            )
            self.assertEqual(monitor.count_pending_events(), 2)

    def test_13_enqueue_rejects_invalid_arguments(self):
        with self._patch_env():
            monitor.initialize_outbox()
            with self.assertRaises(TypeError):
                monitor.enqueue_event_with_status("not-an-event")
            with self.assertRaises(ValueError):
                monitor.enqueue_event_with_status(self._make_event("x"), max_pending=0)

    def test_14_generate_event_id_produces_unique_non_empty_strings(self):
        ids = {monitor.generate_event_id() for _ in range(50)}
        self.assertEqual(len(ids), 50)
        for value in ids:
            self.assertIsInstance(value, str)
            self.assertTrue(value.strip())

    # ── Atomic delivery, rollback & single-connection guarantee ───────────

    def test_15_deliver_next_event_empty_returns_false(self):
        with self._patch_env():
            monitor.initialize_outbox()
            self.assertFalse(monitor.deliver_next_event())

    def test_16_delivery_insert_and_delete_share_single_connection_and_tx(self):
        self._seed_outbox([self._make_event("tx-1")])
        log = []
        counter = [0]

        def tracked(database, *args, **kwargs):
            counter[0] += 1
            return RecordingConn(self._strict_connect(database, *args, **kwargs), counter[0], log)

        with self._patch_env(conn_fn=tracked):
            self.assertTrue(monitor.deliver_next_event())

        tx_ops = [(cid, sql) for cid, sql in log if any(
            k in sql for k in ("BEGIN IMMEDIATE", "INSERT INTO system_events", "DELETE FROM event_outbox", "COMMIT")
        )]
        self.assertEqual(len(tx_ops), 4, tx_ops)
        conn_ids = {cid for cid, _ in tx_ops}
        self.assertEqual(len(conn_ids), 1, tx_ops)
        self.assertIn("BEGIN IMMEDIATE", tx_ops[0][1])
        self.assertIn("INSERT INTO system_events", tx_ops[1][1])
        self.assertIn("DELETE FROM event_outbox", tx_ops[2][1])
        self.assertIn("COMMIT", tx_ops[3][1])

    def test_17_delivery_rollback_on_exception_authorizer_on_insert(self):
        self._seed_outbox([self._make_event("rb-ins")])

        def deny_insert(database, *args, **kwargs):
            conn = REAL_CONNECT(self.db_path, *args, **kwargs)
            conn.set_authorizer(
                lambda op, tbl, *_: sqlite3.SQLITE_DENY
                if op == sqlite3.SQLITE_INSERT and tbl == "system_events"
                else sqlite3.SQLITE_OK
            )
            return conn

        with self._patch_env(conn_fn=deny_insert):
            with self.assertRaises(sqlite3.DatabaseError):
                monitor.deliver_next_event()

        with self._connect_fixture() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM system_events").fetchone()[0], 0)
            self.assertEqual(
                [r[0] for r in db.execute("SELECT event_id FROM event_outbox")], ["rb-ins"]
            )

    def test_18_delivery_rollback_on_exception_authorizer_on_delete(self):
        self._seed_outbox([self._make_event("rb-del")])

        def deny_delete(database, *args, **kwargs):
            conn = REAL_CONNECT(self.db_path, *args, **kwargs)
            conn.set_authorizer(
                lambda op, tbl, *_: sqlite3.SQLITE_DENY
                if op == sqlite3.SQLITE_DELETE and tbl == "event_outbox"
                else sqlite3.SQLITE_OK
            )
            return conn

        with self._patch_env(conn_fn=deny_delete):
            with self.assertRaises(sqlite3.DatabaseError):
                monitor.deliver_next_event()

        with self._connect_fixture() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM system_events").fetchone()[0], 0)
            self.assertEqual(
                [r[0] for r in db.execute("SELECT event_id FROM event_outbox")], ["rb-del"]
            )

    def test_19_delivery_rollback_on_base_exception_between_insert_and_delete(self):
        self._seed_outbox([self._make_event("rb-base")])

        class CustomBaseInterrupt(BaseException):
            pass

        def interrupt_conn(database, *args, **kwargs):
            raw = self._strict_connect(database, *args, **kwargs)
            return InterruptConn(
                raw, 1, [],
                lambda cid, sql, params: CustomBaseInterrupt("boom")
                if "INSERT INTO system_events" in sql
                else None,
            )

        with self._patch_env(conn_fn=interrupt_conn):
            with self.assertRaises(CustomBaseInterrupt):
                monitor.deliver_next_event()

        with self._connect_fixture() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM system_events").fetchone()[0], 0)
            self.assertEqual(
                [r[0] for r in db.execute("SELECT event_id FROM event_outbox")], ["rb-base"]
            )

    def test_20_delivery_deduplicates_preexisting_event_id_in_system_events(self):
        ev = self._make_event("pre-1", component="wifi", event_type="alert", message="orig")
        self._seed_outbox([ev])
        with self._connect_fixture() as db:
            db.execute(
                "INSERT INTO system_events (timestamp, component, event_type, message, details, event_id) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (ev.timestamp, ev.component, ev.event_type, ev.message, ev.details, ev.event_id),
            )
            db.commit()
        with self._patch_env():
            self.assertTrue(monitor.deliver_next_event())
        with self._connect_fixture() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM system_events WHERE event_id='pre-1'").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM event_outbox").fetchone()[0], 0)

    def test_21_deliver_pending_events_respects_max_writes_and_fifo(self):
        evs = [self._make_event(f"f-{i}", offset_s=i) for i in range(5)]
        self._seed_outbox(evs)
        with self._patch_env():
            first = monitor.deliver_pending_events(max_writes=2)
            second = monitor.deliver_pending_events(max_writes=10)
        self.assertEqual((first, second), (2, 3))
        with self._connect_fixture() as db:
            self.assertEqual(
                [r[0] for r in db.execute("SELECT event_id FROM system_events ORDER BY id")],
                [f"f-{i}" for i in range(5)],
            )

    def test_22_deliver_pending_events_stops_at_first_failure(self):
        self._seed_outbox([self._make_event("p-1"), self._make_event("p-2")])
        calls = [0]
        real_deliver = monitor.deliver_next_event

        def flaky(**kwargs):
            calls[0] += 1
            if calls[0] == 2:
                raise sqlite3.OperationalError("locked")
            return real_deliver(**kwargs)

        buf = io.StringIO()
        with self._patch_env(), patch.object(monitor, "deliver_next_event", side_effect=flaky), redirect_stdout(buf):
            moved = monitor.deliver_pending_events(max_writes=5)
        self.assertEqual(moved, 1)
        self.assertIn("Monitor error: OperationalError locked", buf.getvalue())
        with self._connect_fixture() as db:
            self.assertEqual([r[0] for r in db.execute("SELECT event_id FROM system_events")], ["p-1"])
            self.assertEqual([r[0] for r in db.execute("SELECT event_id FROM event_outbox")], ["p-2"])

    # ── Legacy event_store compatibility ──────────────────────────────────

    def test_23_legacy_event_store_compatible_with_migrated_schema(self):
        with self._patch_env(wall=SimpleNamespace(now=lambda: timestamp(1))):
            event_store.initialize_events()
            monitor.initialize_outbox()
            event_store.save_event("cpu", "alert", "legacy-call")
            event_store.save_event(
                "cpu", "recovered", "explicit-ts", event_timestamp="2026-12-27T11:50:00"
            )
            self.assertEqual(event_store.count_events(), 2)
        with self._connect_fixture() as db:
            rows = db.execute("SELECT timestamp, message, event_id FROM system_events ORDER BY id").fetchall()
        self.assertEqual(rows, [
            (timestamp(1).isoformat(timespec="seconds"), "legacy-call", None),
            ("2026-12-27T11:50:00", "explicit-ts", None),
        ])

    # ── Monitoring thresholds, recovery & connectivity ────────────────────

    def test_24_healthy_cpu_produces_no_events_or_notices(self):
        run = self._observe(cpu_frames(20, 30, 84))
        self.assertEqual(run.events, [])
        self.assertEqual(run.notices, [])
        self.assertEqual(len(run.readings), 3)

    def test_25_cpu_spike_and_two_high_samples_do_not_alert(self):
        run = self._observe(cpu_frames(20, 96, 20, 85, 85, 20))
        self.assertEqual(run.events, [])
        self.assertEqual(run.notices, [])

    def test_26_cpu_alert_and_no_duplicate_while_high(self):
        run = self._observe(cpu_frames(20, 85, 85, 85, 92, 92))
        self.assert_at(run, [(4, CPU_ON)])
        self.assertEqual([n[0] for n in run.notices], [4])
        self.assertEqual(run.events[0][5], "Top process: fixture-cpu")

    def test_27_cpu_recovery_requires_two_strictly_below_sixty(self):
        run = self._observe(cpu_frames(85, 85, 85, 59, 60, 59, 59, 50))
        self.assert_at(run, [(3, CPU_ON), (7, CPU_OFF)])
        self.assertEqual([n[0] for n in run.notices], [3, 7])

    def test_28_ram_alert_and_recovery_thresholds(self):
        frames = [Frame(ram=v) for v in (85, 85, 85, 70, 69, 69)]
        run = self._observe(frames)
        self.assert_at(run, [(3, MEM_ON), (6, MEM_OFF)])
        self.assertEqual(run.events[0][5], "Top process: fixture-ram")

    def test_29_storage_alert_and_recovery(self):
        frames = [Frame(disk=v) for v in (89.9, 90.0, 95.0, 89.0)]
        run = self._observe(frames)
        self.assert_at(run, [(2, DISK_ON), (4, DISK_OFF)])

    def test_30_wifi_immediate_transitions_and_suppresses_internet_alert(self):
        frames = [
            Frame(wifi=True, internet=True),
            Frame(wifi=False, internet=False),
            Frame(wifi=False, internet=False),
            Frame(wifi=True, internet=True),
        ]
        run = self._observe(frames)
        # P1-A: Wi-Fi alert ab 2nd consecutive disconnected sample par (cycle 3)
        self.assert_at(run, [(3, WIFI_OFFLINE), (4, WIFI_ONLINE)])
        self.assertEqual(run.probes, [1, 4])

    def test_31_internet_alert_after_two_failures_and_recovery(self):
        # INTERNET_INTERVAL = 120s (every 8 cycles at 15s interval)
        frames = [Frame(wifi=True, internet=False) for _ in range(10)]
        frames += [Frame(wifi=True, internet=True) for _ in range(8)]
        run = self._observe(frames)
        self.assertEqual(run.probes, [1, 9, 17])
        self.assert_at(run, [(9, NET_OFF), (17, NET_ON)])

    def test_32_failed_history_insert_does_not_suppress_detection(self):
        run = self._observe(
            cpu_frames(85, 85, 85, 50, 50),
            fail_inserts=[(3, "system_readings")],
        )
        self.assertEqual(len(run.readings), 4)
        self.assert_at(run, [(3, CPU_ON), (5, CPU_OFF)])

    # ── Retry buffer, outbox overflow & notification behavior ─────────────

    def test_33_retry_buffer_preserves_fifo_timestamp_and_event_id_on_enqueue_failure(self):
        # GPT R-02: record_transition now uses set_active_alert_and_enqueue (atomic).
        # We simulate enqueue failure by patching the atomic function.
        from nexus_core import history_store
        frames = [Frame(wifi=False), Frame(wifi=False), Frame(wifi=True), Frame(wifi=True)]
        real_atomic = history_store.set_active_alert_and_enqueue
        calls = [0]
        seen_ids = []

        def flaky_atomic(event_id, timestamp, component, event_type, message, details, **kwargs):
            calls[0] += 1
            seen_ids.append((calls[0], component, event_type, event_id, timestamp))
            if calls[0] == 1:
                raise sqlite3.OperationalError("transient busy")
            return real_atomic(event_id, timestamp, component, event_type, message, details, **kwargs)

        run = self._observe(frames, extra_patches=[
            # Patch monitor's import (not history_store's) — monitor did `from ... import`
            patch.object(monitor, "set_active_alert_and_enqueue", side_effect=flaky_atomic),
        ])
        self.assert_at(run, [(2, WIFI_OFFLINE), (3, WIFI_ONLINE)])
        # Event ID and original timestamp for cycle 2 wifi/alert match on retry.
        self.assertEqual(seen_ids[0][3], seen_ids[1][3])
        self.assertEqual(seen_ids[0][4], seen_ids[1][4])
        self.assertEqual(run.events[0][6], seen_ids[0][3])
        # Notification fired exactly once per transition despite enqueue retry.
        self.assertEqual([n[0] for n in run.notices], [2, 3])

    def test_34_retry_buffer_retains_event_when_outbox_hits_capacity(self):
        # Cycle 1 blocks system_events insert so wifi/alert stays in outbox (filling max_pending=1).
        # Cycle 2 detects wifi/recovered while outbox is full -> retained in retry_buffer.
        # Cycle 3 drains wifi/alert from the outbox; cycle 4 flushes & delivers wifi/recovered.
        frames = [
            Frame(wifi=False), Frame(wifi=False), Frame(wifi=True),
            Frame(wifi=True), Frame(wifi=True),
        ]
        run = self._observe(
            frames,
            max_pending=1,
            fail_inserts=[(2, "system_events")],
        )
        self.assertIn("CRITICAL: durable outbox full", run.log)
        self.assert_at(run, [(2, WIFI_OFFLINE), (3, WIFI_ONLINE)])
        self.assertEqual(len(run.outbox), 0)

    def test_35_outbox_full_rejection_and_retry_buffer_overflow_reported_honestly(self):
        # GPT R-02: record_transition now uses set_active_alert_and_enqueue (atomic).
        # We simulate failure via atomic function patch.
        from nexus_core import history_store
        frames = [Frame(wifi=False), Frame(wifi=False), Frame(wifi=True), Frame(wifi=True), Frame(wifi=False), Frame(wifi=False)]
        calls = [0]

        def fail_then_full(event_id, timestamp, component, event_type, message, details, **kwargs):
            calls[0] += 1
            if calls[0] == 1:
                raise sqlite3.OperationalError("write lock")
            raise monitor.OutboxFullError("synthetic full outbox")

        run = self._observe(
            frames,
            max_retry_buffer=1,
            extra_patches=[
                patch.object(monitor, "set_active_alert_and_enqueue", side_effect=fail_then_full),
            ],
        )
        self.assertIn("CRITICAL: retry buffer full", run.log)
        self.assertIn("CRITICAL: durable outbox full during retry", run.log)
        self.assertIn("total lost=", run.log)
        self.assertIn("in-memory retry event(s) (NOT durable across restart)", run.log)
        self.assertIn("retry buffer overflow loss(es)", run.log)

    def test_36_delivery_failure_retains_event_durably_across_restart(self):
        frames1 = [Frame(wifi=False), Frame(wifi=False)]
        run1 = self._observe(frames1, fail_inserts=[(2, "system_events")])
        self.assertEqual(run1.events, [])
        self.assertEqual(len(run1.outbox), 1)
        self.assertIn("1 durable pending event(s) retained in outbox", run1.log)

        # Restart against the same DB file recovers the pending durable event.
        # P1-C: monitor_state persists active alerts -> restart sees WiFi connected
        # (Frame default wifi=True) and emits downtime recovery event.
        run2 = self._observe([Frame(wifi=True)], db_name=run1.db_path.name)
        self.assertEqual(len(run2.outbox), 0)
        self.assertEqual(run2.pairs(), [WIFI_OFFLINE, WIFI_ONLINE])
        self.assertEqual(run2.events[0][6], run1.outbox[0][1])
        self.assertEqual(run2.events[0][1], run1.outbox[0][2])
        self.assertIn("Startup recovery complete: delivered 1 pending event(s).", run2.log)
        self.assertIn("State restore: 1 active alert(s) loaded from DB: wifi", run2.log)

    def test_37_notification_failure_does_not_block_storage_or_duplicate(self):
        run = self._observe(
            [Frame(wifi=False), Frame(wifi=False), Frame(wifi=True)],
            fail_notice_cycles=(2,),
        )
        self.assert_at(run, [(2, WIFI_OFFLINE), (3, WIFI_ONLINE)])
        self.assertEqual([n[0] for n in run.notices], [3])
        self.assertIn("Notification error: RuntimeError", run.log)

    def test_38_notification_deduplication_bound_evicts_oldest(self):
        # Set MAX_NOTIFIED_EVENT_IDS=2 and trigger 3 distinct transitions.
        frames = [Frame(wifi=False), Frame(wifi=False), Frame(wifi=True), Frame(wifi=True), Frame(wifi=False), Frame(wifi=False)]
        run = self._observe(frames, max_notified_ids=2)
        self.assertEqual([n[0] for n in run.notices], [2, 3, 6])
        self.assert_at(run, [(2, WIFI_OFFLINE), (3, WIFI_ONLINE), (6, WIFI_OFFLINE)])

    # ── Startup recovery & fail-safe abort ────────────────────────────────

    def test_39_startup_abort_on_initialize_failure_returns_1(self):
        def boom():
            raise sqlite3.OperationalError("disk full")

        run = Run(self, self.directory, [Frame()])
        with self._patch_env(), patch.object(monitor, "initialize", side_effect=boom):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = monitor.main()
        self.assertEqual(rc, 1)
        self.assertIn("CRITICAL: startup failed", buf.getvalue())
        self.assertIn("initialize()", buf.getvalue())
        self.assertEqual(run.finished_cycles, 0)

    def test_40_startup_abort_on_initialize_outbox_failure_preserves_db(self):
        self._seed_outbox([self._make_event("keep-1")])

        def boom():
            raise monitor.StartupRecoveryError("schema mismatch")

        with self._patch_env(), patch.object(monitor, "initialize_outbox", side_effect=boom):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = monitor.main()
        self.assertEqual(rc, 1)
        self.assertIn("CRITICAL: startup failed", buf.getvalue())
        self.assertIn("initialize_outbox()", buf.getvalue())
        with self._connect_fixture() as db:
            self.assertEqual(
                [r[0] for r in db.execute("SELECT event_id FROM event_outbox")],
                ["keep-1"],
            )

    def test_41_startup_abort_on_recovery_delivery_failure_preserves_outbox(self):
        self._seed_outbox([
            self._make_event("s-1", offset_s=0),
            self._make_event("s-2", offset_s=15),
        ])
        calls = [0]
        real_deliver = monitor.deliver_next_event

        def fail_second(**kwargs):
            calls[0] += 1
            if calls[0] == 2:
                raise sqlite3.OperationalError("locked during recovery")
            return real_deliver(**kwargs)

        with self._patch_env(), patch.object(monitor, "deliver_next_event", side_effect=fail_second):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = monitor.main()
        self.assertEqual(rc, 1)
        self.assertIn("after delivering 1/2 event(s) (remaining=1)", buf.getvalue())
        with self._connect_fixture() as db:
            delivered_ids = [
                r[0]
                for r in db.execute(
                    "SELECT event_id FROM system_events ORDER BY id"
                ).fetchall()
            ]
            self.assertEqual(delivered_ids, ["s-1"])
            self.assertEqual(len(delivered_ids), len(set(delivered_ids)))
            self.assertEqual(
                db.execute(
                    "SELECT COUNT(*) FROM system_events WHERE event_id = 's-1'"
                ).fetchone()[0],
                1,
            )
            self.assertEqual(
                db.execute(
                    "SELECT COUNT(*) FROM system_events WHERE event_id = 's-2'"
                ).fetchone()[0],
                0,
            )
            self.assertEqual(
                [r[0] for r in db.execute("SELECT event_id FROM event_outbox")],
                ["s-2"],
            )

    def test_42_startup_recovery_drains_multiple_batches_fifo(self):
        events = [self._make_event(f"b-{i}", offset_s=i) for i in range(5)]
        self._seed_outbox(events)
        with self._patch_env(), redirect_stdout(io.StringIO()):
            moved = monitor.recover_pending_events(batch_size=2)
        self.assertEqual(moved, 5)
        with self._connect_fixture() as db:
            self.assertEqual(
                [r[0] for r in db.execute("SELECT event_id FROM system_events ORDER BY id")],
                [f"b-{i}" for i in range(5)],
            )
            self.assertEqual(db.execute("SELECT COUNT(*) FROM event_outbox").fetchone()[0], 0)

    def test_43_startup_propagates_base_exception_interrupt(self):
        buf = io.StringIO()
        with (
            self._patch_env(),
            patch.object(monitor, "initialize_outbox", side_effect=KeyboardInterrupt),
            redirect_stdout(buf),
        ):
            with self.assertRaises(KeyboardInterrupt):
                monitor.main()

    def test_44_shutdown_reports_unreadable_durable_count(self):
        real_count = monitor.count_pending_events
        calls = [0]

        def fail_on_shutdown(**kwargs):
            calls[0] += 1
            if calls[0] >= 2:
                raise sqlite3.OperationalError("unreadable")
            return real_count(**kwargs)

        run = self._observe(
            [Frame()],
            extra_patches=[
                patch.object(monitor, "count_pending_events", side_effect=fail_on_shutdown)
            ],
        )
        self.assertIn("CRITICAL: unable to read pending durable outbox count at shutdown", run.log)

    # ── Isolation & guard verification ────────────────────────────────────

    def test_45_database_guard_rejects_unapproved_targets_and_attach(self):
        other = self.directory / "unapproved.sqlite3"
        with self._patch_env():
            for path in (other, ":memory:", other.as_uri()):
                with self.subTest(path=path), self.assertRaises(SandboxViolation):
                    sqlite3.connect(path)
            with closing(sqlite3.connect(self.db_path)) as db:
                with self.assertRaises(sqlite3.DatabaseError):
                    db.execute("ATTACH DATABASE ? AS other", (str(other),))
        self.assertFalse(other.exists())

    def test_46_live_io_guards_block_socket_subprocess_and_psutil(self):
        with self.assertRaises(SandboxViolation):
            socket.getaddrinfo("example.com", 80)
        with self.assertRaises(SandboxViolation):
            subprocess.Popen(["true"])
        with self.assertRaises(SandboxViolation):
            sys.modules["psutil"].cpu_percent()


if __name__ == "__main__":
    unittest.main(verbosity=2)

