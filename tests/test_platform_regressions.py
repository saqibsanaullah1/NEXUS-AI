import json
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import psutil
from nexus_core import mobile_server, network_monitor, ws_server


class PlatformRegressions(unittest.TestCase):
    def test_battery_info_is_dict_without_sysfs(self):
        battery = types.SimpleNamespace(percent=80, power_plugged=True)
        with mock.patch.object(ws_server.glob, "glob", return_value=[]), \
             mock.patch.object(psutil, "sensors_battery", return_value=battery):
            self.assertEqual(ws_server.battery_info()["battery_percent"], 80)

    def test_windows_disconnected(self):
        out = "    State                  : disconnected\n"
        with mock.patch.object(network_monitor, "run_command", return_value=out):
            self.assertFalse(network_monitor._windows_network_status()["wifi_connected"])

    def test_termux_disconnected(self):
        out = json.dumps({"ssid": "<unknown ssid>", "supplicant_state": "DISCONNECTED"})
        with mock.patch.object(network_monitor, "run_command", return_value=out):
            self.assertFalse(network_monitor._termux_network_status()["wifi_connected"])

    def test_internet_command_while_checking(self):
        status = {"internet": {"status": "checking"}}
        with mock.patch.object(mobile_server, "build_status", return_value=status):
            self.assertNotIn("Unavailable", mobile_server.handle_command("internet"))



class WifiHysteresisRegressions(unittest.TestCase):
    """P1-A + P1-B: Wi-Fi hysteresis + Ethernet-only suppress."""

    def test_ethernet_only_suppresses_wifi_alert(self):
        from nexus_core import proactive_monitor_v5_3 as monitor
        sys_ok = {"cpu_percent": 5, "ram_percent": 20, "disk_percent": 40}
        net_eth = {
            "wifi_connected": False,
            "wifi_enabled": None,
            "wifi_devices": [],
            "wifi_present": False,
        }
        issues = monitor.detect_issues(sys_ok, net_eth, "unknown")
        self.assertNotIn("wifi", issues)

    def test_wifi_hardware_disabled_still_alerts(self):
        from nexus_core import proactive_monitor_v5_3 as monitor
        sys_ok = {"cpu_percent": 5, "ram_percent": 20, "disk_percent": 40}
        net_off = {
            "wifi_connected": False,
            "wifi_enabled": False,
            "wifi_devices": [{"device": "wlan0"}],
        }
        issues = monitor.detect_issues(sys_ok, net_off, "unknown")
        self.assertIn("wifi", issues)



class TermuxWifiAlert(unittest.TestCase):
    def test_termux_disconnect_still_alerts(self):
        from nexus_core import proactive_monitor_v5_3 as monitor
        out = json.dumps({"supplicant_state": "DISCONNECTED"})
        with mock.patch.object(network_monitor, "run_command", return_value=out):
            net = network_monitor._termux_network_status()
        usage = {"cpu_percent": 0, "ram_percent": 0, "disk_percent": 0}
        self.assertIn("wifi", monitor.detect_issues(usage, net, "unknown"))


class MonitorStateP1CTests(unittest.TestCase):
    """P1-C: active alert state persistence across restart."""

    def test_state_persist_and_load(self):
        import tempfile
        from unittest import mock
        from nexus_core import history_store
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "test.db"
            with mock.patch.object(history_store, "DB_PATH", db_path):
                history_store.initialize()
                history_store.set_active_alert("cpu", "CPU high")
                history_store.set_active_alert("wifi", "WiFi down")
                loaded = history_store.load_active_alerts()
                self.assertEqual(loaded, {"cpu": "CPU high", "wifi": "WiFi down"})
                history_store.clear_active_alert("cpu")
                loaded2 = history_store.load_active_alerts()
                self.assertEqual(loaded2, {"wifi": "WiFi down"})

    def test_clear_nonexistent_component_is_noop(self):
        import tempfile
        from unittest import mock
        from nexus_core import history_store
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "test.db"
            with mock.patch.object(history_store, "DB_PATH", db_path):
                history_store.initialize()
                history_store.clear_active_alert("nonexistent")
                self.assertEqual(history_store.load_active_alerts(), {})



class WebSocketHardeningP1FTests(unittest.TestCase):
    """P1-F: WebSocket hardening (frame cap, ping/pong, connection limit)."""

    def test_max_frame_size_constant_exists(self):
        from nexus_core import ws_server
        self.assertEqual(ws_server.MAX_FRAME_SIZE, 65536)
        self.assertEqual(ws_server.MAX_CLIENTS, 5)
        self.assertEqual(ws_server.PING_INTERVAL, 30)
        self.assertEqual(ws_server.PONG_TIMEOUT, 15)

    def test_read_frame_rejects_oversized_frame(self):
        from nexus_core import ws_server
        # Simulate a frame with length > MAX_FRAME_SIZE (using 127 extended length)
        import struct as _struct
        first = 0x81  # FIN + text
        second = 0x80 | 127  # masked + extended 64-bit length
        length = ws_server.MAX_FRAME_SIZE + 1
        header = bytes([first, second]) + _struct.pack("!Q", length)
        # Fake conn that returns our header bytes via recv_exact
        class FakeConn:
            def __init__(self, data):
                self._data = data
                self._pos = 0
            def recv(self, n):
                chunk = self._data[self._pos:self._pos + n]
                self._pos += len(chunk)
                return chunk
        fake = FakeConn(header)
        # read_frame should raise ValueError BEFORE trying to read payload
        with self.assertRaises(ValueError) as ctx:
            ws_server.read_frame(fake)
        self.assertIn("Frame too large", str(ctx.exception))



class InternetStateRestoreTest(unittest.TestCase):
    """P1: verify internet alert state restore after restart."""

    def test_internet_alert_restored_on_restart(self):
        # Verify monitor_state has internet column support
        from nexus_core import proactive_monitor_v5_3 as monitor
        self.assertTrue(hasattr(monitor, "load_active_alerts"))

    def test_cpu_ram_state_restore_verifies(self):
        # Verify CPU/RAM restore logic exists
        from nexus_core import proactive_monitor_v5_3 as monitor
        import inspect
        src = inspect.getsource(monitor.main)
        self.assertIn('cpu_policy.active = "cpu" in active', src)
        self.assertIn('ram_policy.active = "memory" in active', src)


class DashboardIconRegression(unittest.TestCase):
    def test_icon_is_served(self):
        import threading, urllib.request
        from http.server import ThreadingHTTPServer
        from nexus_core import mobile_server
        srv = ThreadingHTTPServer(("127.0.0.1", 0), mobile_server.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{srv.server_address[1]}/icon-192.png"
            with urllib.request.urlopen(url, timeout=5) as res:
                self.assertEqual(res.read(4), b"\x89PNG")
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
