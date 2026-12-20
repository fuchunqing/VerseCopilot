import unittest
from unittest.mock import Mock, patch

from core.actions import ActionController, parse_hotkey
from proto.sc.game.telemetry.v1 import api_pb2 as api


CONFIG = {"controls": {"power_pips_hotkeys": {
    "weapons_inc": "F5", "shields_max": "Shift+F7", "shields_inc": "F7, F7",
    "reset_balance": "F8", "auto_fire": "A", "thrusters_inc": "Alt+F4"}}}


class ControlTests(unittest.TestCase):
    def setUp(self):
        self.stub = Mock()
        actions = api.ListTriggerableActionsResponse()
        for name in ("v_toggle_landing_system", "v_fire", "v_weapon_fire", "v_countermeasure",
                     "v_decoy", "launch_flare", "deploy_chaff", "v_toggle_landing_system_fire",
                     "v_lights", "unreviewed", "weapons_inc", "v_eject", "v_self_destruct"):
            actions.actions.add(action_name=name, category="spaceship_general")
        actions.actions.add(action_name="doors_open_all", category="combat")
        actions.actions.add(action_name="vtol_toggle", category="weapons")
        self.stub.ListTriggerableActions.return_value = actions
        self.stub.TriggerGameAction.return_value = api.TriggerGameActionResponse(status=1)
        self.ctrl = ActionController(CONFIG, stub=self.stub)

    def test_only_audited_names_and_user_gesture(self):
        self.assertEqual(self.ctrl.available(), ["landing_gear_toggle", "ship_lights_toggle"])
        self.assertFalse(self.ctrl.trigger("landing_gear_toggle")["ok"])
        for name in ("v_fire", "launch_flare", "deploy_chaff", "v_countermeasure", "v_decoy",
                     "weapons_inc", "v_weapon_fire", "unreviewed", "doors_open_all",
                     "vtol_toggle", "auto_fire", "v_eject", "v_self_destruct", ""):
            self.assertFalse(self.ctrl.trigger(name, player_initiated=True)["ok"])
        self.stub.TriggerGameAction.assert_not_called()
        self.assertTrue(self.ctrl.trigger("landing_gear_toggle", player_initiated=True)["ok"])
        request = self.stub.TriggerGameAction.call_args.args[0]
        self.assertEqual(request.action_name, "v_toggle_landing_system")
        self.assertFalse(request.HasField("hold_ms"))
        self.ctrl.close()
        self.assertFalse(self.ctrl.trigger("landing_gear_toggle", player_initiated=True)["ok"])
        self.stub.TriggerGameAction.assert_called_once()

    def test_missing_list_or_failure_status(self):
        self.stub.ListTriggerableActions.side_effect = TimeoutError
        self.assertFalse(ActionController(CONFIG, stub=self.stub).available())
        self.assertFalse(ActionController(CONFIG).available(pilot=True))
        self.stub.TriggerGameAction.return_value.status = api.TRIGGER_GAME_ACTION_STATUS_FILTERED
        self.assertFalse(self.ctrl.trigger("ship_lights_toggle", player_initiated=True)["ok"])
        self.stub.TriggerGameAction.side_effect = TimeoutError
        self.assertFalse(self.ctrl.trigger("ship_lights_toggle", player_initiated=True)["ok"])
        self.assertEqual(self.stub.TriggerGameAction.call_count, 2)

    def test_pips_track_only_configured_and_pilot(self):
        self.assertCountEqual(self.ctrl.available(pilot=True), [
            "landing_gear_toggle", "ship_lights_toggle", "shields_max", "weapons_inc", "reset_balance"])
        with patch("core.actions._send_chord", return_value=True) as send:
            self.assertFalse(self.ctrl.trigger("shields_max", player_initiated=True)["ok"])
            self.assertFalse(self.ctrl.trigger("weapons_inc", pilot=True)["ok"])
            self.assertTrue(self.ctrl.trigger("shields_max", pilot=True, player_initiated=True)["ok"])
            send.assert_called_once_with((0x10, 0x76))
            send.return_value = False
            self.assertFalse(self.ctrl.trigger("reset_balance", pilot=True, player_initiated=True)["ok"])
        self.stub.TriggerGameAction.assert_not_called()

    def test_dry_run_never_sends(self):
        with patch("core.actions._send_chord") as send:
            ctrl = ActionController(CONFIG, dry_run=True, stub=self.stub)
            for name in ctrl.available():
                res = ctrl.trigger(name, player_initiated=True)
                self.assertTrue(res["ok"] and res["simulated"])
            send.assert_not_called()
            self.stub.TriggerGameAction.assert_not_called()

    def test_hotkey_grammar(self):
        for invalid in (None, "", "F25", "Ctrl+Ctrl+F7", "F1+F2", "Alt+F4", "Win+R",
                        "F7;F5", "Ctrl+W", "LeftClick", "Shift+", "F5 F6"):
            self.assertFalse(parse_hotkey(invalid))
        self.assertEqual(parse_hotkey("ctrl + Shift + x"), (0x11, 0x10, 88))
        self.assertEqual(parse_hotkey("F8"), (0x77,))
