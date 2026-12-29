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


if __name__ == "__main__":
    unittest.main()
