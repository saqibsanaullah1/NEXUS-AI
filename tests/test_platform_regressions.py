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


if __name__ == "__main__":
    unittest.main()
