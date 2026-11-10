"""NEXUS-WORK-003. From the snapshot root, run only this file:

    python3 -I -B -S tests/test_monitor_v5_2_integration.py -v

The fault cases assert the desired delivery contract. Defects produce ordinary
unittest failures and a nonzero exit status. Each case owns its SQLite file.
"""

import io
import os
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
START = datetime(2026, 11, 6, 12, 0, 0)
INTERVAL = 15
REAL_CONNECT = sqlite3.connect
REAL_MKDIR = Path.mkdir
CPU_ON = ("cpu", "alert")
CPU_OFF = ("cpu", "recovered")
WIFI_OFFLINE = ("wifi", "alert")
WIFI_ONLINE = ("wifi", "recovered")


class SandboxViolation(BaseException):
    """Escape the monitor's catch-all Exception handler on a safety breach."""


def forbidden(*args, **kwargs):
    raise SandboxViolation("Unexpected live I/O or SQLite access outside the fixture")


class SensorStub(ModuleType):
    """The source imports psutil. All actual sensor calls must hit test doubles."""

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

    # These reviewed modules compute path constants on import. No main() runs.
    from nexus_core import event_store, history_store
    from nexus_core import proactive_monitor_v5_2 as monitor

    for module in (monitor, history_store, event_store):
        if Path(module.__file__).resolve().parent != ROOT / "nexus_core":
            raise SandboxViolation(f"Unexpected source location for {module.__name__}")


@dataclass(frozen=True)
class Frame:
    cpu: float = 20
    wifi: bool = True
    ram: float = 30


def cpu_frames(*values):
    return [Frame(cpu=value) for value in values]


def timestamp(cycle):
    return START + timedelta(seconds=(cycle - 1) * INTERVAL)


class Run:
    """Run the actual main loop once per frame and inspect committed rows."""

    def __init__(self, case, directory, frames, fail_insert=None, *,
                 fail_inserts=(), max_pending=None, fail_notice_cycles=()):
        self.case = case
        self.db_path = directory / "test-history.sqlite3"
        self.frames = frames
        self.cycle = 1
        self.fail_insert = fail_insert  # Optional (one-based cycle, SQLite table).
        self.expected_denials = set(fail_inserts)
        if fail_insert is not None:
            self.expected_denials.add(fail_insert)
        self.max_pending = max_pending
        self.fail_notice_cycles = set(fail_notice_cycles)
        self.denied = []
        self.connections = []
        self.open_count = 0
        self.event_attempts = []
        self.notices = []
        self.probes = []
        self.finished_cycles = 0

    def authorize(self, operation, table, column, database, source):
        if operation in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH):
            return sqlite3.SQLITE_DENY
        point = (self.cycle, table)
        if operation == sqlite3.SQLITE_INSERT and point in self.expected_denials and point not in self.denied:
            self.denied.append(point)
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    def connect(self, database, *args, **kwargs):
        # Accept only the literal absolute fixture path, including for readback.
        # Rejected paths (including URI and memory forms) are never resolved/opened.
        if os.fspath(database) != str(self.db_path) or kwargs.get("uri"):
            raise SandboxViolation(f"Rejected SQLite target: {database!r}")
        connection = REAL_CONNECT(self.db_path, *args, **kwargs)
        self.connections.append(connection)
        self.open_count += 1
        connection.set_authorizer(self.authorize)
        return connection

    def mkdir_in_fixture(self, directory, *args, **kwargs):
        if directory != self.db_path.parent:
            raise SandboxViolation(f"Unexpected directory creation: {directory!r}")
        return REAL_MKDIR(directory, *args, **kwargs)

    def close_connections(self):
        # Production 'with connection' commits/rolls back but does not close.
        for connection in self.connections:
            connection.close()
        self.connections.clear()

    def system(self):
        frame = self.frames[self.cycle - 1]
        return {"cpu_percent": frame.cpu, "ram_percent": frame.ram, "disk_percent": 40.0}

    def network(self):
        return {"wifi_connected": self.frames[self.cycle - 1].wifi}

    def internet(self):
        self.probes.append(self.cycle)
        return {"internet_available": True}

    def notify(self, title, message, urgency="normal"):
        if self.cycle in self.fail_notice_cycles:
            raise RuntimeError("synthetic notification failure")
        self.notices.append((self.cycle, title, message))
        return True

    def save_event(self, component, kind, message, details=None, *, event_timestamp=None):
        # Observe attempts, including refused ones, while executing the real store.
        self.event_attempts.append((self.cycle, component, kind))
        return event_store.save_event(
            component, kind, message, details, event_timestamp=event_timestamp
        )

    def sleep(self, seconds):
        self.case.assertEqual(seconds, INTERVAL)
        self.finished_cycles += 1
        if self.finished_cycles == len(self.frames):
            raise KeyboardInterrupt
        self.cycle += 1

    def execute(self):
        self.case.assertTrue(self.frames)
        clock = SimpleNamespace(monotonic=lambda: (self.cycle - 1) * INTERVAL,
                                sleep=self.sleep)
        wall = SimpleNamespace(now=lambda: timestamp(self.cycle))
        processes = {"top_cpu_processes": [{"name": "fixture-cpu", "pid": 17}],
                     "top_ram_processes": [{"name": "fixture-ram", "pid": 18}]}
        output = io.StringIO()
        with ExitStack() as stack:
            stack.callback(self.close_connections)
            for store in (history_store, event_store):
                stack.enter_context(patch.object(store, "DB_PATH", self.db_path))
                stack.enter_context(patch.object(store, "datetime", wall))
            for api in (sqlite3, sqlite3.dbapi2):
                stack.enter_context(patch.object(api, "connect", self.connect))
            # history_store.connect calls parent.mkdir before sqlite3.connect.
            stack.enter_context(patch.object(Path, "mkdir", autospec=True,
                                             side_effect=self.mkdir_in_fixture))
            stack.enter_context(patch.multiple(
                monitor, get_system_status=self.system, get_network_status=self.network,
                check_internet=self.internet, analyze_processes=lambda limit: processes,
                send_notification=self.notify, save_event=self.save_event, time=clock,
                datetime=wall,
            ))
            if self.max_pending is not None:
                stack.enter_context(patch.object(monitor, "MAX_PENDING_EVENTS", self.max_pending))
            with redirect_stdout(output):
                monitor.main()
            self.log = output.getvalue()

            self.case.assertEqual(self.finished_cycles, len(self.frames))
            self.case.assertIn("stopped safely", output.getvalue())
            self.case.assertEqual(sorted(self.denied), sorted(self.expected_denials))
            self.errors = [s for s in output.getvalue().splitlines() if "Monitor error:" in s]
            if not self.expected_denials:
                self.case.assertEqual(self.errors, [])
            else:
                for error in self.errors:
                    self.case.assertIn("DatabaseError not authorized", error)
            self.case.assertGreater(self.open_count, 0)
            self.close_connections()  # All writer handles end before a new reader opens.
            with closing(sqlite3.connect(self.db_path)) as reader:
                self.case.assertEqual(reader.execute("PRAGMA database_list").fetchall(),
                                      [(0, "main", str(self.db_path))])
                self.events = reader.execute(
                    "SELECT id,timestamp,component,event_type,message,details "
                    "FROM system_events ORDER BY id"
                ).fetchall()
                self.readings = reader.execute(
                    "SELECT id,timestamp,cpu_percent,ram_percent,disk_percent,"
                    "wifi_connected,internet_state FROM system_readings ORDER BY id"
                ).fetchall()
        return self

    def pairs(self):
        return [(row[2], row[3]) for row in self.events]

    def transitions(self):
        return [(row[1], row[2], row[3]) for row in self.events]

    def evidence(self):
        def label(cycle, component, kind):
            return f"{component}/{kind}@{cycle}"

        stored = []
        for _, when, component, kind, _, _ in self.events:
            seconds = (datetime.fromisoformat(when) - START).total_seconds()
            stored.append(label(int(seconds / INTERVAL) + 1, component, kind))
        notices = [(cycle, title.split()[-1]) for cycle, title, _ in self.notices]
        return (f"attempts={[label(*item) for item in self.event_attempts]} "
                f"rows={stored} notices={notices} "
                f"readings={len(self.readings)}/{len(self.frames)} "
                f"denied={self.denied} errors={self.errors}")


class MonitorIntegration(unittest.TestCase):
    def setUp(self):
        # Keep all SQLite files and sidecars inside this working copy.
        temp = self.enterContext(tempfile.TemporaryDirectory(prefix=".nexus-", dir=ROOT / "tests"))
        self.directory = Path(temp)

    def observe(self, frames, fail_insert=None, **options):
        run = Run(self, self.directory, frames, fail_insert, **options).execute()
        print("  " + run.evidence(), file=sys.stderr)
        return run

    def assert_at(self, run, expected):
        rows = [(timestamp(cycle).isoformat(timespec="seconds"), *pair)
                for cycle, pair in expected]
        self.assertEqual(run.transitions(), rows, run.evidence())

    def test_healthy_cpu(self):
        run = self.observe(cpu_frames(20, 30, 84))
        self.assertEqual(run.events, [])
        self.assertEqual(run.notices, [])
        self.assertEqual(len(run.readings), 3)

    def test_one_spike_and_two_high_samples(self):
        run = self.observe(cpu_frames(20, 96, 20, 85, 85, 20))
        self.assertEqual(run.events, [])
        self.assertEqual(run.notices, [])

    def test_third_high_sample_and_no_duplicate_while_high(self):
        run = self.observe(cpu_frames(20, 85, 85, 85, 92, 92))
        self.assert_at(run, [(4, CPU_ON)])
        self.assertEqual([n[0] for n in run.notices], [4])

    def test_two_strictly_low_samples_with_sixty_reset(self):
        run = self.observe(cpu_frames(85, 85, 85, 59, 60, 59, 59, 50))
        self.assert_at(run, [(3, CPU_ON), (7, CPU_OFF)])
        self.assertEqual([n[0] for n in run.notices], [3, 7])

    def test_wifi_immediate_transitions(self):
        run = self.observe([Frame(wifi=w) for w in (True, False, False, True, True)])
        self.assert_at(run, [(2, WIFI_OFFLINE), (4, WIFI_ONLINE)])
        self.assertEqual([n[0] for n in run.notices], [2, 4])
        self.assertEqual(run.probes, [1, 4])

    def test_combined_reopened_sqlite_rows(self):
        frames = cpu_frames(20, 85, 85, 85, 90, 59, 59)
        frames += [Frame(wifi=False), Frame(wifi=False), Frame(), Frame()]
        run = self.observe(frames)
        expected = [
            (4, CPU_ON, "CPU usage sustained high hai.", "Top process: fixture-cpu"),
            (7, CPU_OFF, "cpu normal ho gaya.", None),
            (8, WIFI_OFFLINE, "Wi-Fi disconnected hai.", None),
            (10, WIFI_ONLINE, "wifi normal ho gaya.", None),
        ]
        self.assertEqual(run.events, [
            (row_id, timestamp(cycle).isoformat(timespec="seconds"), *pair, message, details)
            for row_id, (cycle, pair, message, details) in enumerate(expected, 1)
        ])
        self.assertEqual(run.readings, [
            (cycle, timestamp(cycle).isoformat(timespec="seconds"), f.cpu, f.ram, 40,
             int(f.wifi), "available" if f.wifi else "unknown")
            for cycle, f in enumerate(frames, 1)
        ])
        self.assertEqual([n[0] for n in run.notices], [4, 7, 8, 10])
        self.assertEqual(run.probes, [1, 10])

    def test_database_guard_rejects_other_targets_and_attach(self):
        run = Run(self, self.directory, [Frame()])
        self.addCleanup(run.close_connections)
        other = self.directory / "unapproved.sqlite3"
        with patch.object(sqlite3, "connect", run.connect):
            for path in (other, ":memory:", other.as_uri()):
                with self.subTest(path=path), self.assertRaises(SandboxViolation):
                    sqlite3.connect(path)
            self.assertEqual(run.open_count, 0)
            with closing(sqlite3.connect(run.db_path)) as db:
                with self.assertRaises(sqlite3.DatabaseError):
                    db.execute("ATTACH DATABASE ? AS other", (str(other),))
        self.assertFalse(other.exists())

    def test_cpu_alert_delivery_across_two_incidents_after_insert_failure(self):
        run = self.observe(cpu_frames(85, 85, 85, 90, 90, 50, 50, 85, 85, 85, 90, 50, 50),
                           (3, "system_events"))
        self.assertEqual(run.pairs(), [CPU_ON, CPU_OFF, CPU_ON, CPU_OFF], run.evidence())

    def test_cpu_recovery_delivery_across_two_incidents_after_insert_failure(self):
        run = self.observe(cpu_frames(85, 85, 85, 50, 50, 50, 85, 85, 85, 50, 50, 50),
                           (5, "system_events"))
        self.assertEqual(run.pairs(), [CPU_ON, CPU_OFF, CPU_ON, CPU_OFF], run.evidence())

    def test_history_failure_does_not_suppress_detection(self):
        run = self.observe(cpu_frames(85, 85, 85, 50, 50, 20, 85, 85, 85, 50, 50),
                           (3, "system_readings"))
        self.assertGreaterEqual(len(run.readings), len(run.frames) - 1, run.evidence())
        self.assertEqual(run.pairs(), [CPU_ON, CPU_OFF, CPU_ON, CPU_OFF], run.evidence())

    def test_wifi_alert_retry_delivers_once_without_duplicate_notice(self):
        run = self.observe([Frame(wifi=w) for w in (True, False, False, False, True, True)],
                           (2, "system_events"))
        self.assertEqual(run.pairs(), [WIFI_OFFLINE, WIFI_ONLINE], run.evidence())
        self.assertEqual([n[1] for n in run.notices], ["NEXUS SYSTEM ALERT", "NEXUS RECOVERY"],
                         run.evidence())

    def test_wifi_recovery_retry_delivers_once_without_duplicate_notice(self):
        run = self.observe([Frame(wifi=w) for w in (True, False, True, True, True)],
                           (3, "system_events"))
        self.assertEqual(run.pairs(), [WIFI_OFFLINE, WIFI_ONLINE], run.evidence())
        self.assertEqual([n[1] for n in run.notices], ["NEXUS SYSTEM ALERT", "NEXUS RECOVERY"],
                         run.evidence())

    def test_one_cycle_wifi_outage_survives_insert_failure(self):
        run = self.observe([Frame(wifi=w) for w in (True, False, True, True)],
                           (2, "system_events"))
        self.assertEqual(run.pairs(), [WIFI_OFFLINE, WIFI_ONLINE], run.evidence())

    def test_cpu_failure_does_not_discard_simultaneous_memory_alert(self):
        frames = [Frame(cpu=85, ram=85)] * 4 + [Frame(cpu=50, ram=50)] * 3
        run = self.observe(frames, (3, "system_events"))
        self.assertEqual([pair for pair in run.pairs() if pair[0] == "memory"],
                         [("memory", "alert"), ("memory", "recovered")], run.evidence())
        self.assert_at(run, [
            (3, CPU_ON), (3, ("memory", "alert")),
            (6, CPU_OFF), (6, ("memory", "recovered")),
        ])

    def test_three_consecutive_failures_preserve_fifo_and_timestamps(self):
        run = self.observe(
            cpu_frames(85, 85, 85, 50, 50, 50, 50),
            fail_inserts=[
                (3, "system_events"),
                (4, "system_events"),
                (5, "system_events"),
            ],
        )
        self.assert_at(run, [(3, CPU_ON), (5, CPU_OFF)])
        self.assertEqual([n[0] for n in run.notices], [3, 5])
        self.assertEqual([attempt[0] for attempt in run.event_attempts], [3, 4, 5, 6, 6])

    def test_delayed_wifi_persistence_keeps_original_detection_times(self):
        run = self.observe(
            [Frame(wifi=w) for w in (True, False, True, True)],
            fail_insert=(2, "system_events"),
        )
        self.assert_at(run, [(2, WIFI_OFFLINE), (3, WIFI_ONLINE)])
        self.assertEqual([n[0] for n in run.notices], [2, 3])

    def test_pending_events_warn_on_shutdown_without_claiming_delivery(self):
        run = self.observe([Frame(wifi=False)], fail_insert=(1, "system_events"))
        self.assertEqual(run.events, [])
        self.assertIn("CRITICAL: 1 unsaved pending events at shutdown", run.log)

    def test_bounded_queue_overflow_is_visible_not_silent(self):
        frames = [Frame(cpu=85, ram=85)] * 3 + [Frame(cpu=85, ram=85)]
        run = self.observe(frames, fail_insert=(3, "system_events"), max_pending=1)
        self.assertIn("CRITICAL: pending queue full", run.log)
        self.assertIn("memory/alert NOT queued", run.log)
        self.assertIn("total lost=1", run.log)
        self.assert_at(run, [(3, CPU_ON)])

    def test_notification_exception_does_not_block_event_storage(self):
        run = self.observe(
            [Frame(wifi=w) for w in (True, False, True)],
            fail_notice_cycles=(2,),
        )
        self.assert_at(run, [(2, WIFI_OFFLINE), (3, WIFI_ONLINE)])
        self.assertEqual([n[0] for n in run.notices], [3])
        self.assertIn("Notification error: RuntimeError", run.log)

    def test_event_store_legacy_call_and_explicit_timestamp(self):
        run = Run(self, self.directory, [Frame()])
        self.addCleanup(run.close_connections)
        first = timestamp(1).isoformat(timespec="seconds")
        earlier = timestamp(1) - timedelta(minutes=10)
        with patch.object(event_store, "DB_PATH", run.db_path), \
             patch.object(event_store, "datetime", SimpleNamespace(now=lambda: timestamp(1))), \
             patch.object(sqlite3, "connect", run.connect):
            event_store.save_event("cpu", "alert", "legacy")
            event_store.save_event(
                "cpu", "recovered", "delayed", event_timestamp=earlier.isoformat(timespec="seconds")
            )
        run.close_connections()
        with closing(REAL_CONNECT(run.db_path)) as reader:
            rows = reader.execute("SELECT timestamp,message FROM system_events ORDER BY id").fetchall()
        self.assertEqual(rows, [
            (first, "legacy"),
            (earlier.isoformat(timespec="seconds"), "delayed"),
        ])


if __name__ == "__main__":
    unittest.main(verbosity=2)
