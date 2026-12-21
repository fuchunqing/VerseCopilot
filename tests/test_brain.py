import json
import sys
import unittest
from unittest.mock import Mock, patch
import urllib.error

from core import ai_brain as ai
from core.telemetry import mock_snapshot


def call(action, **extra):
    arguments = {"action_name": action, **extra}
    return {"type": "function", "function": {"name": "trigger_action",
                                            "arguments": json.dumps(arguments)}}


def message(*calls, content=None):
    return {"choices": [{"message": {"content": content, "tool_calls": list(calls)}}]}


class BrainTests(unittest.TestCase):
    def setUp(self):
        self.cfg = {"deepseek_api_key": "unit-test-credential",
                    "passphrase": "unit-test-connection", "offline_fallback": True}
        self.brain = ai.AIBrain(self.cfg)
        self.state = mock_snapshot(1)
        self.state["available_actions"] = ["landing_gear_toggle", "ship_lights_toggle",
                                            "shields_max", "reset_balance"]
        self.execute = Mock(return_value={"ok": True, "message": "accepted"})

    def ask(self, text):
        return self.brain.ask(text, self.state, self.execute)

    @patch("core.ai_brain._request")
    def test_offline_commands_and_queries(self, request):
        self.brain = ai.AIBrain({})
        self.assertIn("氢燃料", self.ask("汇报当前护盾和油量")["reply"])
        for text in ("如果高度低于 50 米打开起落架", "别开灯", "请问能打开起落架吗？",
                     "打开起落架然后开灯", "不要切换灯光", "自动释放干扰弹", "开火", "deploy chaff",
                     "请一直开灯", "切换起落架？", "reset_balance?"):
            self.assertFalse(self.ask(text)["actions_executed"])
        self.execute.assert_not_called()
        self.assertTrue(self.ask("副驾，请帮我打开起落架。")["ok"])
        self.execute.assert_called_once_with(ai.Command("landing_gear_toggle", "landing_gear_down", True))
        self.assertEqual(self.ask("护盾供电拉满")["actions_executed"], ["shields_max"])
        # Natural conversational landing intent (no need to memorize rigid commands)
        for natural_start in ("我准备降落了", "马上落地了，帮我盯着点", "I'm about to land"):
            res_land = self.ask(natural_start)
            self.assertEqual(res_land["actions_executed"], ["start_auto_landing"])
        for natural_abort in ("算了不降了", "拉起来不落了", "go around"):
            res_abort = self.ask(natural_abort)
            self.assertEqual(res_abort["actions_executed"], ["cancel_auto_landing"])
        request.assert_not_called()

    @patch("core.ai_brain._request")
    def test_one_matching_function_with_context(self, request):
        request.return_value = message(call("ship_lights_toggle"))
        self.state["recent_logs"] = ["private-log"]
        result = self.ask("打开飞船大灯")
        body = request.call_args.args[-1]
        self.assertEqual(result["actions_executed"], ["ship_lights_toggle"])
        self.assertEqual(body["tools"][0]["function"]["name"], "trigger_action")
        self.assertIn("hydrogen_pct", body["messages"][0]["content"])
        self.assertNotIn("private-log", str(body))
        self.execute.assert_called_once_with(ai.Command("ship_lights_toggle", "lights_enabled", True))

        # Full-whitelist natural freeform AI intent (e.g. casual phrase not in rigid aliases)
        self.execute.reset_mock()
        request.return_value = message(call("reset_balance"))
        free_res = self.ask("把全船电力重新均分一下吧")
        self.assertEqual(free_res["actions_executed"], ["reset_balance"])
        self.execute.assert_called_once_with(ai.Command("reset_balance"))

    @patch("core.ai_brain._request")
    def test_model_cannot_authorize_or_widen_command(self, request):
        gear = call("landing_gear_toggle")
        for response in (message(call("ship_lights_toggle")), message(call("fire")),
                         message(gear, gear), message(call("landing_gear_toggle", repeat=2)),
                         message({"type": "function", "function": {"name": "other"}}),
                         message(content="done")):
            request.return_value = response
            self.assertFalse(self.ask("放下起落架")["ok"])
        request.return_value = message(gear)
        for query in ("天气如何", "不要放下起落架", "如果太低就放下起落架", "自动战斗"):
            self.assertFalse(self.ask(query)["actions_executed"])
        self.execute.assert_not_called()

    @patch("core.ai_brain._request")
    def test_outage_fallback_disabled_and_enabled(self, request):
        request.side_effect = TimeoutError
        self.assertEqual(self.ask("平衡供电")["actions_executed"], ["reset_balance"])
        self.assertIn("离线", self.ask("状态")["reply"])
        self.cfg["offline_fallback"] = False
        self.assertFalse(self.ask("平衡供电")["ok"])
        self.execute.assert_called_once()

    @patch("core.ai_brain._request")
    def test_local_only_live_data(self, request):
        self.state.update(mode="live", ship_name="sensitive-ship", warnings=["private-alert"])
        request.return_value = message(content="收到")
        self.assertIn("氢燃料", self.ask("状态汇报")["reply"])
        request.assert_not_called()
        self.ask("你好")
        body = request.call_args.args[-1]
        self.assertNotIn("sensitive-ship", str(body))
        self.assertNotIn("private-alert", str(body))
        self.cfg["deepseek_base_url"] = "http://127.0.0.1:8001/v1"
        self.ask("你好")
        self.assertIn("sensitive-ship", str(request.call_args.args[-1]))

    @patch("core.ai_brain._request")
    def test_secret_suppression(self, request):
        leak = " ".join(self.cfg[k] for k in ("passphrase", "deepseek_api_key"))
        request.return_value = message(content=leak)
        result = self.ask(leak)
        for k in ("passphrase", "deepseek_api_key"):
            self.assertTrue(self.cfg[k] not in str(result) and self.cfg[k] not in str(request.call_args.args[-1]))
        request.side_effect = OSError(leak)
        result = ai.test_connection(self.cfg["deepseek_api_key"])
        self.assertFalse(result["ok"])
        self.assertTrue(leak not in str(result))

    @patch("urllib.request.build_opener")
    def test_http_contract_and_models(self, build):
        response = build.return_value.open.return_value.__enter__.return_value
        response.status = 200
        response.read.return_value = b'{"data":[{"id":"copilot"}]}'
        self.assertTrue(ai.test_connection("dummy", "https://example.org/v1/", "copilot")["ok"])
        req = build.return_value.open.call_args.args[0]
        self.assertEqual(req.full_url, "https://example.org/v1/models")
        self.assertTrue(req.get_header("Authorization") == "Bearer dummy")
        self.assertFalse(ai.test_connection("dummy", "https://example.org", "missing")["ok"])
        self.assertFalse(ai.test_connection("dummy", "http://example.org", "copilot")["ok"])
        self.assertFalse(ai.test_connection("")["ok"])
        build.return_value.open.side_effect = urllib.error.HTTPError("", 401, "", {}, None)
        self.assertIn("401", ai.test_connection("dummy")["message"])

    def test_ptt_degrades(self):
        ptt = ai.PushToTalk()
        with patch.dict(sys.modules, {"faster_whisper": None, "sounddevice": None}):
            self.assertFalse(ptt.press())
            self.assertEqual(ptt.release(), "")
            ptt.close()
