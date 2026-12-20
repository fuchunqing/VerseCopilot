import json
import math
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, patch

from core.telemetry import mock_snapshot, normalize_frame, TelemetryClient
from proto.sc.game.telemetry.v1 import api_pb2 as api, api_pb2_grpc as rpc, types_pb2 as t
import grpc


def sample():
    data = api.TelemetryStreamResponse()
    ship = data.vehicle.state
    ship.name = "Aurora"
    ship.flight.state.gear = t.VEHICLE_COMPONENT_DEPLOYMENT_STATE_DEPLOYED
    inst = ship.flight.instruments
    inst.speed = 54
    inst.altitude = 2345
    inst.radar_altitude = 22
    inst.hydrogen_fuel = .41
    inst.quantum_fuel = .3
    inst.g_meter.current = -6.5 * 9.80665
    ship.shields.faces.extend([.5, .6, .8, 1])
    ship.shields.level = .725
    ship.annunciators.pwr = 1
    ship.annunciators.wpn = 2
    ship.annunciators.misl = 5
    ship.annunciators.prox = 3
    data.weapons.countermeasures.add(type=1, amount=0)
    data.weapons.countermeasures.add(type=2, amount=6)
    data.actor.state.crew_role = t.ACTOR_CREW_ROLE_PILOT
    data.game.state = t.GAME_STATE_IN_GAME
    vitals = data.actor.vitals
    vitals.health.current, vitals.health.max = 40, 80
    vitals.oxygen.current, vitals.oxygen.max = .99, 1
    vitals.heart_rate, vitals.gravity = 89, .4
    return data


class NormalizationTests(unittest.TestCase):
    def test_generated_contract(self):
        self.assertEqual(api.DESCRIPTOR.package, "sc.game.telemetry.v1")
        methods = api.DESCRIPTOR.services_by_name["GameTelemetryService"].methods_by_name
        self.assertTrue(methods["TelemetryStream"].server_streaming)
        self.assertEqual(set(methods), {"ListTriggerableActions", "TriggerGameAction", "TelemetryStream"})

    def test_real_proto_roundtrip(self):
        frame = sample()
        state = normalize_frame(api.TelemetryStreamResponse.FromString(frame.SerializeToString()))
        self.assertEqual(state["ship_name"], "Aurora")
        self.assertEqual(state["altitude_m"], 22)
        self.assertEqual(state["speed_mps"], 54)
        self.assertTrue(state["landing_gear_down"] and state["pilot"])
        self.assertEqual(state["shields"], dict(front=50, back=60, left=80, right=100, avg=72.5))
        self.assertEqual(state["fuel"], dict(hydrogen_pct=41, quantum_pct=30))
        self.assertEqual(
            {k: state["vitals"][k] for k in ("health_pct", "oxygen_pct", "heart_rate", "g_force")},
            dict(health_pct=50, oxygen_pct=99, heart_rate=89, g_force=-6.5),
        )
        self.assertEqual(state["countermeasures"], dict(flares=0, noise=6))
        self.assertCountEqual(state["warnings"], ["MISL_CRITICAL", "PROX"])

    def test_missing_unknown_and_non_finite(self):
        frame = api.TelemetryStreamResponse()
        frame.actor.vitals.health.max = 0
        s = normalize_frame(frame)
        self.assertIsNone(s["vitals"]["health_pct"])
        self.assertIsNone(s["countermeasures"]["flares"])
        self.assertIsNone(s["shields"]["avg"])
        frame.vehicle.state.flight.instruments.radar_altitude = -1
        frame.vehicle.state.flight.instruments.speed = math.nan
        frame.vehicle.state.flight.state.gear = 2
        frame.vehicle.state.shields.faces.append(.7)
        frame.vehicle.state.shields.level = .7
        s = normalize_frame(frame)
        self.assertIsNone(s["landing_gear_down"])
        self.assertIsNone(s["speed_mps"])
        self.assertIsNone(s["altitude_m"])
        self.assertIsNone(s["fuel"]["quantum_pct"])
        self.assertFalse(s["pilot"])
        self.assertEqual(set(s["shields"].values()), {70})
        json.dumps(s, allow_nan=False)

    def test_two_faces_and_menu(self):
        data = sample()
        data.game.menu_open = True
        data.vehicle.state.shields.faces[:] = [.5, .6]
        state = normalize_frame(data)
        self.assertFalse(state["pilot"])
        self.assertEqual(state["shields"]["right"], 72.5)

    def test_simulator_ranges_and_dynamics(self):
        states = [mock_snapshot(i) for i in range(0, 240)]
        for s in states:
            self.assertEqual(s["mode"], "mock")
            self.assertTrue(0 <= s["altitude_m"] <= 144)
            self.assertTrue(all(0 <= v <= 100 for v in s["shields"].values()))
        self.assertLess(states[47]["altitude_m"], 2)
        self.assertTrue(any(s["warnings"] for s in states))
        for name in ("fuel", "vitals", "shields", "countermeasures"):
            self.assertNotEqual(states[0][name], states[30][name])

    def test_missing_credential_no_network(self):
        callback = Mock()
        with patch("grpc.insecure_channel") as channel:
            client = TelemetryClient({}, callback)
            client.start()
            client.stop()
            channel.assert_not_called()
        self.assertFalse(callback.call_args.args[0]["connected"])
        self.assertTrue(callback.call_args.args[1].dry_run)


class Service(rpc.GameTelemetryServiceServicer):
    def __init__(self):
        self.streams = self.lists = 0
        self.bad_auth = False
        self.calls = []
        self.disconnect = threading.Event()

    def check(self, context):
        if dict(context.invocation_metadata()).get("authorization") != "Bearer dummy":
            self.bad_auth = True
            context.abort(grpc.StatusCode.UNAUTHENTICATED, "unauthorized")

    def ListTriggerableActions(self, request, context):
        self.check(context)
        self.lists += 1
        response = api.ListTriggerableActionsResponse()
        for name in ("v_toggle_landing_system", "v_lights", "v_attack", "v_fire"):
            response.actions.add(action_name=name, category="spaceship_general")
        return response

    def TriggerGameAction(self, request, context):
        self.check(context)
        self.calls.append(request.action_name)
        return api.TriggerGameActionResponse(status=api.TRIGGER_GAME_ACTION_STATUS_OK)

    def TelemetryStream(self, request, context):
        self.check(context)
        self.streams += 1
        while context.is_active():
            yield sample()
            if self.streams == 1 and self.disconnect.is_set():
                context.abort(grpc.StatusCode.UNAVAILABLE, "test outage")
            time.sleep(.05)


class LoopbackTests(unittest.TestCase):
    def setUp(self):
        self.service = Service()
        pool = ThreadPoolExecutor(max_workers=4)
        self.addCleanup(pool.shutdown)
        server = grpc.server(pool)
        rpc.add_GameTelemetryServiceServicer_to_server(self.service, server)
        port = server.add_insecure_port("127.0.0.1:0")
        server.start()
        self.addCleanup(lambda: server.stop(0).wait(2))
        self.config = {"telemetry_host": "127.0.0.1", "telemetry_port": port,
                       "passphrase": "dummy", "tts": {"mute": True}}

    def test_authenticated_calls_reconnect_and_revoke(self):
        first, dropped, second = (threading.Event() for _ in range(3))
        sessions = []

        def accept(state, controller):
            if state["mode"] == "live":
                if controller not in sessions:
                    sessions.append(controller)
                (first if len(sessions) == 1 else second).set()
            elif sessions:
                dropped.set()

        client = TelemetryClient(self.config, accept)
        self.addCleanup(client.stop)
        client.start()
        self.assertTrue(first.wait(4))
        self.assertEqual(self.service.calls, [])
        self.assertEqual(sessions[0].available(), ["landing_gear_toggle", "ship_lights_toggle"])
        result = sessions[0].trigger("ship_lights_toggle", player_initiated=True)
        self.assertTrue(result["ok"])
        self.service.disconnect.set()
        self.assertTrue(dropped.wait(3))
        self.assertFalse(sessions[0].available())
        self.assertTrue(second.wait(5))
        self.assertFalse(self.service.bad_auth)
        self.assertEqual(self.service.lists, 2)
        self.assertEqual(self.service.calls, ["v_lights"])
        client.stop()
        self.assertFalse(any(thread.is_alive() for thread in client._threads))

    def test_bad_auth_falls_back_without_exposure(self):
        event = threading.Event()

        def observe(state, controller):
            if "认证失败" in state["status_text"] and controller.dry_run:
                event.set()
        client = TelemetryClient(dict(self.config, passphrase="incorrect"), observe)
        self.addCleanup(client.stop)
        client.start()
        self.assertTrue(event.wait(4))
        self.assertEqual(self.service.calls, [])
