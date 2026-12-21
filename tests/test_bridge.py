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

    def test_station_no_speed_and_retry_budget(self):
        b = self.bridge
        c = Mock(dry_run=False)
        b.ask_copilot("准备自动降落")
        al = b._autoland
        st = dict(mock_snapshot(0), connected=True, pilot=True, mode="live", altitude_m=None,
                  speed_mps=None, landing_gear_down=False, is_landed=False)
        b._state = st
        with patch.object(b, "_run_autoland_action_async") as run:
            for speed in (None, 0, 20, 45):
                st["speed_mps"] = speed
                st["warnings"] = []
                b._tick_autoland_unlocked(st,c)
                run.assert_not_called()
            st["warnings"] = ["PROX"]
            b._tick_autoland_unlocked(st,c)
            run.assert_called_once()
        with patch("core.bridge.threading.Thread") as worker, patch("core.actions._send_chord") as send:
            worker.side_effect = lambda target, **kw: Mock(start=target)
            for allowed in (False, True, True, True, True):
                al["gear_triggered_at"] -= 3
                send.return_value = allowed
                b._tick_autoland_unlocked(st,c)
                if not allowed:
                    self.assertEqual(al["gear_retries"],0)
            self.assertEqual(al["gear_retries"],4)
            self.assertEqual(send.call_args.kwargs["hold_seconds"], .095)
            al["gear_triggered_at"] -= 3
            self.assertTrue(b._tick_autoland_unlocked(st,c))
            self.assertEqual(send.call_count,5)
            self.assertFalse(b._tick_autoland_unlocked(st,c))

    def test_auto_landing_assist_lifecycle(self):
        controller = Mock()
        controller.available.return_value = ["landing_gear_toggle", "engines_off", "engines_toggle"]
        controller.trigger.return_value = {"ok": True, "simulated": False, "message": "ok"}

        # Initiate via voice command (Chinese)
        res = self.bridge.ask_copilot("准备自动降落")
        self.assertTrue(res["ok"])
        self.assertEqual(res["actions_executed"], ["autoland:start"])
        self.assertTrue(self.bridge._autoland["active"])

        # High speed approach -> decel guidance, no gear yet above 80m
        st = mock_snapshot(0)
        st.update(connected=True, pilot=True, mode="live", altitude_m=140.0, speed_mps=110.0,
                  landing_gear_down=False, is_landed=False, engines_powered=True)
        self.bridge._on_frame(None, st, controller)
        self.assertTrue(self.bridge._autoland["decel_guided"])
        self.assertEqual(self.bridge._autoland["stage"], "approach")

        # Enter 100~50m band (75m <= 80m default) -> auto deploy landing gear
        st2 = dict(st, altitude_m=75.0, speed_mps=35.0)
        self.bridge._on_frame(None, st2, controller)
        time.sleep(0.08)
        self.assertEqual(self.bridge._autoland["stage"], "gear_requested")
        called_actions = [c.args[0] for c in controller.trigger.call_args_list]
        self.assertTrue("landing_gear_deploy" in called_actions or "landing_gear_toggle" in called_actions)

        # Telemetry confirms gear deployed -> stage advances to gear_deployed
        st2b = dict(st2, landing_gear_down=True)
        self.bridge._on_frame(None, st2b, controller)
        self.assertEqual(self.bridge._autoland["stage"], "gear_deployed")

        # Touchdown & settled >= 0.8s -> auto shut down engines only (keep power ON)
        st3 = dict(st2, altitude_m=0.0, speed_mps=0.2, landing_gear_down=True, is_landed=True, engines_powered=True)
        self.bridge._on_frame(None, st3, controller)
        self.bridge._autoland["landed_since"] -= 1.0
        self.bridge._on_frame(None, st3, controller)
        time.sleep(0.08)
        self.assertFalse(self.bridge._autoland["active"])
        called_actions = [c.args[0] for c in controller.trigger.call_args_list]
        self.assertIn("engines_off", called_actions)
        self.assertNotIn("power_off", called_actions)

        # English start & abort
        en_start = self.bridge.ask_copilot("Auto Land")
        self.assertTrue(en_start["ok"])
        self.assertTrue(self.bridge._autoland["active"])
        en_abort = self.bridge.ask_copilot("Abort Landing")
        self.assertTrue(en_abort["ok"])
        self.assertFalse(self.bridge._autoland["active"])

    def test_wake_word_parser_and_custom_voice_import(self):
        from core.custom_voices import import_custom_voice_package, list_custom_voices
        matched, cmd = VerseBridge.extract_wake_command("北辰，准备自动降落", "北辰, 副驾, Jarvis")
        self.assertTrue(matched)
        self.assertEqual(cmd, "准备自动降落")
        matched_en, cmd_en = VerseBridge.extract_wake_command("Hey Jarvis, auto land", "北辰, Jarvis")
        self.assertTrue(matched_en)
        self.assertEqual(cmd_en, "auto land")
        matched_none, _ = VerseBridge.extract_wake_command("今天天气不错", "北辰, Jarvis")
        self.assertFalse(matched_none)

        # Custom voice suffix validation & import
        root = self.path.parent / "app_root"
        bad = self.path.parent / "bad.txt"
        bad.write_text("nope", encoding="utf-8")
        self.assertFalse(import_custom_voice_package(root, bad)["ok"])

        good_exe = self.path.parent / "MyVoice.exe"
        good_exe.write_bytes(b"MZfake")
        res = import_custom_voice_package(root, good_exe)
        self.assertTrue(res["ok"])
        self.assertEqual(len(list_custom_voices(root)), 1)
        self.assertEqual(list_custom_voices(root)[0]["id"], "MyVoice")
