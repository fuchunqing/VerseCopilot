import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from core.bridge import VerseBridge
from core.telemetry import mock_snapshot


class BridgeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "settings.json"
        self.cfg = {"tts": {"mute": True},
                    "controls": {"power_pips_hotkeys": {"shields_max": "Shift+F7"}}}
        self.write()
        self.bridge = VerseBridge(self.path)
        self.addCleanup(self.bridge.stop)

    def write(self):
        self.path.write_text(json.dumps(self.cfg), encoding="utf-8-sig")

    def test_contract_lifecycle(self):
        initial = self.path.read_bytes()
        required = {"connected", "mode", "status_text", "altitude_m", "speed_mps", "shields",
                    "fuel", "vitals", "countermeasures", "warnings", "ship_name", "landing_gear_down",
                    "recent_logs", "available_actions", "timestamp"}
        before = self.bridge.get_state()
        self.assertTrue(required <= before.keys())
        self.assertFalse(before["connected"])
        self.assertFalse(self.bridge.trigger_action("landing_gear_toggle")["ok"])
        self.assertEqual(self.bridge.start(mock=True), {"ok": True, "mode": "mock"})
        first = self.bridge.get_state()
        self.assertTrue(first["connected"])
        self.assertTrue(required <= first.keys())
        self.assertIn("shields_max", first["available_actions"])
        self.assertEqual(set(first["recent_logs"][0]), {"ts", "level", "source", "message"})
        first["recent_logs"].clear()
        first["shields"]["front"] = -1
        again = self.bridge.get_state()
        self.assertGreater(len(again["recent_logs"]), 0)
        self.assertGreaterEqual(again["shields"]["front"], 0)
        client = self.bridge._client
        self.bridge.start(mock=True)
        self.assertIs(self.bridge._client, client)
        time.sleep(.16)
        second = self.bridge.get_state()
        self.assertLess(second["altitude_m"], first["altitude_m"])
        json.dumps(second, allow_nan=False)
        self.assertTrue(self.bridge.stop()["ok"])
        self.assertTrue(self.bridge.stop()["ok"])
        self.assertFalse(self.bridge.get_state()["available_actions"])
        self.assertEqual(self.bridge.get_state()["mode"], "disconnected")
        self.assertFalse(any(t.is_alive() for t in client._threads))
        self.assertEqual(initial, self.path.read_bytes())

    def test_config_reload_and_isolation(self):
        self.bridge.start(mock=True)
        self.cfg["controls"]["power_pips_hotkeys"] = {"reset_balance": "F8"}
        self.write()
        self.assertTrue(self.bridge.reload_config()["ok"])
        state = self.bridge.get_state()
        self.assertIn("reset_balance", state["available_actions"])
        self.assertNotIn("shields_max", state["available_actions"])
        self.path.write_text("{", encoding="utf-8")
        self.assertFalse(self.bridge.reload_config()["ok"])
        self.assertTrue(self.bridge.trigger_action("reset_balance")["simulated"])

    def test_automatic_fallback_no_device_or_real_actions(self):
        with patch("core.actions._send_chord") as send, patch("grpc.insecure_channel") as channel:
            self.bridge.start()
            state = self.bridge.get_state()
            self.assertFalse(state["connected"])
            self.assertEqual(state["mode"], "mock")
            self.assertFalse(self.bridge.test_tts()["ok"])
            self.assertFalse(self.bridge.test_deepseek()["ok"])
            self.assertTrue(self.bridge.trigger_action("shields_max")["simulated"])
            self.assertFalse(self.bridge.trigger_action("v_fire")["ok"])
            self.assertFalse(self.bridge.ask_copilot("开火")["ok"])
            self.assertIn("模拟", self.bridge.ask_copilot("打开起落架")["reply"])
            self.assertIn("模拟数据", self.bridge.ask_copilot("报告")["reply"])
            send.assert_not_called()
            channel.assert_not_called()

    def test_stale_and_already_matching_are_not_toggled(self):
        controller = Mock()
        controller.available.return_value = ["landing_gear_toggle"]
        state = mock_snapshot(15)
        state["mode"] = "live"
        self.bridge._on_frame(None, state, controller)
        self.assertTrue(self.bridge.ask_copilot("放下起落架")["ok"])
        state["landing_gear_down"] = None
        self.assertFalse(self.bridge.ask_copilot("收起起落架")["ok"])
        self.bridge._last_frame -= 5
        self.assertFalse(self.bridge.trigger_action("landing_gear_toggle")["ok"])
        controller.trigger.assert_not_called()

    def test_slow_command_cannot_cross_mode_boundary(self):
        self.cfg["deepseek_api_key"] = "temporary"
        self.write()
        self.bridge.reload_config()
        self.bridge.start(mock=True)
        requested, unblock = threading.Event(), threading.Event()
        results = []

        def respond(*args):
            requested.set()
            unblock.wait(3)
            fn = {"name": "trigger_action", "arguments": '{"action_name":"shields_max"}'}
            return {"choices": [{"message": {"tool_calls": [{"type": "function", "function": fn}]}}]}

        with patch("core.ai_brain._request", side_effect=respond), \
                patch("core.actions.ActionController.trigger") as trigger:
            t = threading.Thread(target=lambda: results.append(self.bridge.ask_copilot("护盾供电拉满")))
            t.start()
            try:
                self.assertTrue(requested.wait(2))
                self.bridge.stop()
                self.bridge.start(mock=True)
            finally:
                unblock.set()
                t.join(3)
            self.assertFalse(results[0]["ok"])
            trigger.assert_not_called()

    def test_logs_bounded_and_no_secrets(self):
        self.cfg.update(passphrase="simulated-secret", deepseek_api_key="test-secret")
        self.write()
        self.bridge.reload_config()
        self.bridge.start(mock=True)
        text = self.cfg["passphrase"] + " " + self.cfg["deepseek_api_key"]
        response = {"choices": [{"message": {"content": text}}]}
        with patch("core.ai_brain._request", return_value=response):
            result = self.bridge.ask_copilot(text)
            self.bridge.test_tts(text)
            self.bridge.trigger_action(text)
            self.bridge.test_deepseek()
        output = str(result) + str(self.bridge.get_state())
        self.assertTrue(all(self.cfg[k] not in output for k in ("passphrase", "deepseek_api_key")))
        for _ in range(60):
            self.bridge.trigger_action("invalid")
        self.assertEqual(len(self.bridge.get_state()["recent_logs"]), 50)
