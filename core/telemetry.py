"""Star Citizen 5.0.4 streaming telemetry and deterministic 20 Hz simulation."""
from __future__ import annotations

import math
import threading
import time

from .actions import ActionController

FACES = ("front", "back", "left", "right")
STALE_SECONDS = 2.0


def empty_state():
    return {
        "connected": False, "mode": "disconnected", "status_text": "未连接",
        "altitude_m": None, "sea_altitude_m": None, "heading_deg": None,
        "speed_mps": None, "vertical_speed_mps": None,
        "dive_angle_deg": None, "tti_seconds": None, "impact_risk": "safe",
        "shields": dict.fromkeys((*FACES, "avg")),
        "fuel": dict.fromkeys(("hydrogen_pct", "quantum_pct")),
        "boost": {"engaged": False, "reserves_pct": None, "critical": False},
        "vitals": dict.fromkeys((
            "health_pct", "oxygen_pct", "heart_rate", "g_force",
            "hunger_pct", "thirst_pct", "body_temp_c", "intoxication_level",
        )),
        "countermeasures": dict.fromkeys(("flares", "noise")),
        "warnings": [], "ship_name": "", "landing_gear_down": None,
        "vtol_deployed": None, "transformed": None,
        "engines_powered": None, "powerplants_on": None,
        "life_support_on": None, "gravity_gen_on": None,
        "doors": {"open": None, "locked": None},
        "flight_settings": dict.fromkeys(("coupled", "cruise", "speed_limiter", "g_safe", "esp", "prox_assist")),
        "weapons": {"preset": "", "gimbals_locked": None, "total": 0, "ready": 0, "names": []},
        "perf": {"fps": None, "sfps": None, "ping_ms": None, "packet_loss_pct": None, "shard_name": ""},
        "hull_health_pct": None, "lights_enabled": None, "night_vision_on": None,
        "pilot": False, "player_name": "",
        "master_mode": None, "master_mode_spooled": None,
        "quantum_state": None, "quantum_destination": "",
        "quantum_spool_pct": None, "quantum_cal_pct": None,
        "quantum_eta_s": None, "quantum_dist_m": None,
        "location_name": "", "location_path": "", "jurisdiction": "",
        "environment": {
            "temperature_c": None, "breathable": None, "radiation": None,
            "gravity_g": None, "pressure_atm": None, "atmo_density": None,
        },
        "shields_powered": None,
        "is_landed": None, "armistice_zone": None,
        "entered_seat": False, "left_seat": False,
        "actor_downed": False, "actor_dead": False, "actor_respawned": False,
        "contract": None, "uec_balance": None, "crime_stat": 0,
        "timestamp": time.time(),
    }


def _number(value, digits=2):
    return round(value, digits) if math.isfinite(value) else None


def _percent(ratio):
    return round(100 * min(1, max(0, ratio)), 2) if math.isfinite(ratio) else None


def normalize_frame(frame, contract_cache=None):
    """Use terrain clearance (not sea level). Missing readings stay unknown."""
    from proto.sc.game.telemetry.v1 import types_pb2 as types

    snap = empty_state()
    snap.update(connected=True, mode="live", status_text="已连接 (Live)")
    vitals = snap["vitals"]
    actor = frame.actor
    if actor.HasField("vitals"):
        for key in ("health", "oxygen", "hunger", "thirst"):
            gauge = getattr(actor.vitals, key)
            if gauge.max > 0 and math.isfinite(gauge.max):
                vitals[key + "_pct"] = _percent(gauge.current / gauge.max)
        if actor.vitals.HasField("body_temperature") and math.isfinite(actor.vitals.body_temperature.current):
            if actor.vitals.body_temperature.current > 0:
                vitals["body_temp_c"] = _number(actor.vitals.body_temperature.current, 1)
        vitals["intoxication_level"] = int(actor.vitals.intoxication_level)
        vitals["heart_rate"] = _number(actor.vitals.heart_rate, 1)
        snap["environment"]["gravity_g"] = _number(actor.vitals.gravity, 2)
        snap["environment"]["pressure_atm"] = _number(actor.vitals.pressure, 2)
    if actor.HasField("environment"):
        env = actor.environment
        snap["environment"]["temperature_c"] = _number(env.external_temperature, 1)
        snap["environment"]["radiation"] = _number(env.ambient_radiation_rate, 2)
        snap["environment"]["breathable"] = bool(env.breathable_atmosphere)
    if actor.HasField("state"):
        st = actor.state
        snap["uec_balance"] = int(st.uec_balance)
        snap["crime_stat"] = int(st.crime_stat)
        if getattr(st, "player_name", ""):
            snap["player_name"] = str(st.player_name).strip()[:64]
        if st.HasField("location"):
            loc = st.location
            snap["armistice_zone"] = bool(loc.armistice_zone)
            if loc.HasField("jurisdiction") and loc.jurisdiction.display_name:
                snap["jurisdiction"] = loc.jurisdiction.display_name[:64]
            if loc.hierarchy:
                names = [item.display_name for item in loc.hierarchy if item.display_name]
                if names:
                    snap["location_name"] = names[-1][:128]
                    snap["location_path"] = " · ".join(names)[-160:]
        if st.HasField("tracked_contract"):
            tc = st.tracked_contract
            details = None
            if tc.HasField("details"):
                d = tc.details
                details = {
                    "revision": int(tc.revision),
                    "id": (d.contract_id or "")[:128],
                    "title": (d.title or "")[:160],
                    "giver": (d.giver_name or "")[:128],
                    "objective": (d.current_objective.text[:240] if d.HasField("current_objective") else ""),
                    "completed": int(d.objectives_completed),
                    "total": int(d.objectives_total),
                    "ends_at_unix_ms": (int(d.ends_at_unix_ms) if d.HasField("ends_at_unix_ms") else None),
                }
                if contract_cache is not None:
                    contract_cache["details"] = details
            elif contract_cache is not None:
                details = contract_cache.get("details")
            if details:
                c_out = dict(details)
                ends_ms = c_out.get("ends_at_unix_ms")
                if ends_ms is not None:
                    now_ms = (
                        int(frame.header.game_time_unix_ms)
                        if frame.HasField("header") and frame.header.game_time_unix_ms > 0
                        else int(time.time() * 1000)
                    )
                    c_out["remaining_s"] = max(0.0, round((ends_ms - now_ms) / 1000.0, 1))
                else:
                    c_out["remaining_s"] = None
                snap["contract"] = c_out
        elif contract_cache is not None:
            contract_cache.pop("details", None)
    if frame.HasField("events"):
        for event in frame.events.events:
            if event.type == types.GameEvent.GAME_EVENT_TYPE_ACTOR_ENTER_SEAT:
                snap["entered_seat"] = True
            elif event.type == types.GameEvent.GAME_EVENT_TYPE_ACTOR_LEAVE_SEAT:
                snap["left_seat"] = True
            elif event.type == types.GameEvent.GAME_EVENT_TYPE_ACTOR_DOWNED:
                snap["actor_downed"] = True
            elif event.type == types.GameEvent.GAME_EVENT_TYPE_ACTOR_DEAD:
                snap["actor_dead"] = True
            elif event.type == types.GameEvent.GAME_EVENT_TYPE_ACTOR_RESPAWN:
                snap["actor_respawned"] = True
    if frame.vehicle.HasField("state"):
        ship = frame.vehicle.state
        snap["ship_name"] = (ship.name or ship.class_name)[:128]
        snap["lights_enabled"] = ship.lights_enabled
        snap["pilot"] = (actor.state.crew_role == types.ACTOR_CREW_ROLE_PILOT
                         and frame.game.state == types.GAME_STATE_IN_GAME
                         and not frame.game.menu_open)
        if ship.HasField("health"):
            snap["hull_health_pct"] = _percent(ship.health)
        if ship.HasField("power"):
            snap["powerplants_on"] = bool(ship.power.powerplants)
            snap["engines_powered"] = bool(ship.power.engines)
            snap["life_support_on"] = bool(ship.power.life_support)
            snap["gravity_gen_on"] = bool(ship.power.gravity_generators)
            snap["shields_powered"] = bool(
                ship.power.powerplants and ship.power.shield_generators and ship.power.shield_emitters
            )
        if ship.HasField("doors"):
            d_open = ship.doors.open_state
            if d_open in (types.VehicleDoorState.DOOR_OPEN_STATE_OPENED, types.VehicleDoorState.DOOR_OPEN_STATE_CLOSED):
                snap["doors"]["open"] = d_open == types.VehicleDoorState.DOOR_OPEN_STATE_OPENED
            d_lock = ship.doors.lock_state
            if d_lock in (types.VehicleDoorState.DOOR_LOCK_STATE_LOCKED, types.VehicleDoorState.DOOR_LOCK_STATE_UNLOCKED):
                snap["doors"]["locked"] = d_lock == types.VehicleDoorState.DOOR_LOCK_STATE_LOCKED
        if ship.HasField("master_mode"):
            mode_map = {
                types.VEHICLE_MASTER_MODE_NAVIGATION: "navigation",
                types.VEHICLE_MASTER_MODE_SCM: "scm",
                types.VEHICLE_MASTER_MODE_STEALTH: "stealth",
            }
            snap["master_mode"] = mode_map.get(ship.master_mode.mode)
            snap["master_mode_spooled"] = bool(ship.master_mode.spooled)
        if (snap["master_mode"] is None and actor.HasField("state")
                and actor.state.operator_mode == types.ACTOR_OPERATOR_MODE_QUANTUM_NAVIGATION):
            snap["master_mode"] = "navigation"
        if ship.HasField("quantum_travel"):
            qt = ship.quantum_travel
            qt_map = {
                types.QUANTUM_TRAVEL_STATE_OFF: "off",
                types.QUANTUM_TRAVEL_STATE_IDLE: "idle",
                types.QUANTUM_TRAVEL_STATE_ALIGNING: "aligning",
                types.QUANTUM_TRAVEL_STATE_TRAVELING: "traveling",
                types.QUANTUM_TRAVEL_STATE_COOLDOWN: "cooldown",
            }
            snap["quantum_state"] = qt_map.get(qt.state)
            snap["quantum_spool_pct"] = _percent(qt.spool_ratio)
            snap["quantum_cal_pct"] = _percent(qt.calibration_ratio)
            if qt.HasField("destination") and qt.destination.display_name:
                snap["quantum_destination"] = qt.destination.display_name[:128]
            if qt.HasField("eta_seconds"):
                snap["quantum_eta_s"] = _number(qt.eta_seconds, 1)
            if qt.HasField("remaining_distance_m"):
                snap["quantum_dist_m"] = _number(qt.remaining_distance_m, 0)
        if ship.HasField("shields"):
            faces = [_percent(v) for v in ship.shields.faces]
            avg = _percent(ship.shields.level)
            if len(faces) == 1:
                faces *= 4
            for i, name in enumerate(FACES):
                snap["shields"][name] = faces[i] if i < len(faces) else avg
            snap["shields"]["avg"] = avg
        for field, value in ship.annunciators.ListFields():
            if value >= types.VehicleAnnunciator.ANNUNCIATOR_STATE_MINOR_FLASHING:
                suffix = "_CRITICAL" if value >= 5 else ""
                snap["warnings"].append(field.name.upper() + suffix)
        flight = ship.flight
        if flight.HasField("state"):
            snap["is_landed"] = bool(flight.state.is_landed)
        if flight.HasField("settings"):
            fset = flight.settings
            snap["night_vision_on"] = bool(fset.flight_light_amplification)
            fs = snap["flight_settings"]
            for dst, src in (
                ("coupled", "ifcs_coupled"),
                ("cruise", "ifcs_cruise_mode"),
                ("speed_limiter", "ifcs_speed_limiter"),
                ("g_safe", "ifcs_g_safe"),
                ("esp", "ifcs_esp"),
                ("prox_assist", "ifcs_proximity_assist"),
            ):
                if fset.HasField(src):
                    avail = getattr(fset, src)
                    if avail.enabled:
                        fs[dst] = bool(avail.active)
        gear = flight.state.gear
        if gear in (types.VEHICLE_COMPONENT_DEPLOYMENT_STATE_DEPLOYED,
                    types.VEHICLE_COMPONENT_DEPLOYMENT_STATE_RETRACTED):
            snap["landing_gear_down"] = gear == types.VEHICLE_COMPONENT_DEPLOYMENT_STATE_DEPLOYED
        vtol = flight.state.vtol
        if vtol in (types.VEHICLE_COMPONENT_DEPLOYMENT_STATE_DEPLOYED,
                    types.VEHICLE_COMPONENT_DEPLOYMENT_STATE_RETRACTED):
            snap["vtol_deployed"] = vtol == types.VEHICLE_COMPONENT_DEPLOYMENT_STATE_DEPLOYED
        xform = flight.state.transformation
        if xform in (types.VEHICLE_COMPONENT_DEPLOYMENT_STATE_DEPLOYED,
                     types.VEHICLE_COMPONENT_DEPLOYMENT_STATE_RETRACTED):
            snap["transformed"] = xform == types.VEHICLE_COMPONENT_DEPLOYMENT_STATE_DEPLOYED
        if flight.HasField("instruments"):
            instruments = flight.instruments
            if 0 <= instruments.radar_altitude < 1e7:
                snap["altitude_m"] = _number(instruments.radar_altitude)
            if instruments.HasField("altitude") and -1e6 < instruments.altitude < 1e7:
                snap["sea_altitude_m"] = _number(instruments.altitude, 1)
            if math.isfinite(instruments.heading):
                snap["heading_deg"] = round(instruments.heading % 360.0, 1)
            if instruments.HasField("boost"):
                snap["boost"] = {
                    "engaged": bool(instruments.boost.engaged),
                    "reserves_pct": _percent(instruments.boost.reserves),
                    "critical": bool(instruments.boost.critical),
                }
            snap["speed_mps"] = _number(instruments.speed)
            vsi = _number(instruments.vertical_speed_indicator)
            snap["vertical_speed_mps"] = vsi
            # Gravity-adjusted Pythagorean dive decomposition + GPWS stopping distance
            alt = snap["altitude_m"]
            spd = snap["speed_mps"]
            grav_g = snap["environment"].get("gravity_g")
            grav_a = max(0.0, grav_g) * 9.81 if grav_g is not None else 9.81
            brake_a = max(8.0, 35.0 - grav_a)
            if spd is not None and spd > 1.0 and snap["is_landed"] is not True:
                snap["braking_distance_m"] = round((spd * spd) / (2.0 * brake_a) + spd * 1.2, 1)
            if alt is not None and vsi is not None and vsi < -1.0 and snap["is_landed"] is not True:
                v_down = -vsi
                eff_spd = max(spd or v_down, v_down)
                ratio = min(1.0, max(0.0, v_down / eff_spd)) if eff_spd > 0 else 0.0
                snap["dive_angle_deg"] = round(math.degrees(math.asin(ratio)), 1)
                tti = alt / v_down
                snap["tti_seconds"] = round(tti, 1)
                stop_h = (v_down * v_down) / (2.0 * brake_a) + v_down * 1.2
                slant_dist = alt / ratio if ratio > 0.05 else alt
                stop_slant = (eff_spd * eff_spd) / (2.0 * brake_a) + eff_spd * 1.2
                snap["braking_distance_m"] = round(stop_slant, 1)
                if alt > 4.0 and v_down >= 15.0:
                    if alt <= stop_h or slant_dist <= stop_slant or tti <= 4.0:
                        snap["impact_risk"] = "pull_up"
                    elif alt <= stop_h * 1.6 or slant_dist <= stop_slant * 1.5 or tti <= 6.5:
                        snap["impact_risk"] = "caution"
            snap["fuel"]["hydrogen_pct"] = _percent(instruments.hydrogen_fuel)
            if instruments.HasField("quantum_fuel"):
                snap["fuel"]["quantum_pct"] = _percent(instruments.quantum_fuel)
            if instruments.HasField("g_meter"):
                # Live SC 5.0 g_meter reports acceleration in m/s^2 (e.g. peak 149.85 m/s^2 ~= 15.3 G); convert to G.
                raw_g = instruments.g_meter.current
                vitals["g_force"] = _number(raw_g / 9.80665, 2) if math.isfinite(raw_g) else None
            snap["environment"]["atmo_density"] = _number(instruments.atmospheric_density, 3)
    if frame.HasField("weapons"):
        wp = frame.weapons
        names = [w.name[:64] for w in wp.weapons if w.name]
        ready_cnt = sum(1 for w in wp.weapons if w.ready_to_fire)
        snap["weapons"] = {
            "preset": (wp.preset_name or "")[:64],
            "gimbals_locked": (bool(wp.settings.gimbals_locked) if wp.HasField("settings") else None),
            "total": len(wp.weapons),
            "ready": ready_cnt,
            "names": names[:8],
        }
        for cm in wp.countermeasures:
            name = {types.Countermeasures.COUNTERMEASURE_TYPE_DECOY: "flares",
                    types.Countermeasures.COUNTERMEASURE_TYPE_NOISE: "noise"}.get(cm.type)
            if name:
                counts = snap["countermeasures"]
                counts[name] = (counts[name] or 0) + cm.amount
    if frame.HasField("game") and frame.game.HasField("debug"):
        dbg = frame.game.debug
        snap["perf"]["fps"] = _number(dbg.fps, 1)
        if dbg.HasField("server"):
            snap["perf"]["sfps"] = _number(dbg.server.fps, 1)
        if dbg.HasField("network"):
            snap["perf"]["ping_ms"] = _number(dbg.network.ping_ms, 0)
            snap["perf"]["packet_loss_pct"] = _number(dbg.network.packet_loss_percent, 1)
        if dbg.HasField("shard_name") and dbg.shard_name:
            snap["perf"]["shard_name"] = dbg.shard_name[:64]
    return snap


def mock_snapshot(elapsed: float):
    """One minute per approach. Counts represent synthetic inventory only."""
    t = elapsed % 60.0
    altitude = 144 * max(0, 1 - t / 48) ** 2 if t < 51 else 144 * ((t - 51) / 9) ** 2
    shields = {side: round(55 + 44 * math.cos(0.18 * t + offset), 1)
               for side, offset in zip(FACES, (0, .7, 1.5, 2.1))}
    shields["avg"] = round(sum(shields.values()) / 4, 1)
    state = empty_state()
    state.update(
        mode="mock", connected=True, status_text="模拟模式 (Mock)",
        ship_name="Anvil F7C Hornet Mk II (Mock)", landing_gear_down=7 <= t < 56,
        lights_enabled=False, master_mode="scm", master_mode_spooled=True,
        quantum_state="off", shields_powered=True, altitude_m=round(altitude, 2),
        speed_mps=round(65 * max(0, 1 - t / 48) + 5 * max(0, t - 51), 1),
        shields=shields,
        fuel={"hydrogen_pct": round(80 - elapsed % 240 * .28, 2),
              "quantum_pct": round(67 - elapsed % 240 * .21, 2)},
        vitals={"health_pct": round(96 - 4 * math.sin(.15 * t), 1),
                "oxygen_pct": round(97 + 2 * math.cos(.31 * t), 1),
                "heart_rate": int(85 + 15 * math.sin(.3 * t)),
                "g_force": round(1 + .15 * math.sin(t) + max(0, t - 51) * .38, 2)},
        countermeasures={"flares": 16 - int(elapsed / 9) % 15,
                         "noise": 8 - int(elapsed / 19) % 8},
        warnings=["PROX"] if 0 < altitude < 8 else [],
    )
    return state


def _target(config):
    host = str(config.get("telemetry_host") or "127.0.0.1").strip()
    port = int(config.get("telemetry_port", 2942))
    if not 0 < port <= 65535 or any(c in host for c in "/\\@?# \r\n"):
        raise ValueError("Invalid endpoint")
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"{host}:{port}"


class TelemetryClient:
    """One-shot session. The simulator also watches for a stalled gRPC stream."""

    def __init__(self, config, on_frame, *, mock=False):
        self.config = config
        self._publish = on_frame
        self.mock = mock
        self._stop = threading.Event()
        self._guard = threading.Lock()
        self._channel = None
        self._live = None
        self._sim = None
        self._threads = []
        self._reason = "连接中"
        self._since = time.monotonic()
        self._last = 0.0
        self._contract_cache = {}

    def start(self):
        if self._threads or self._stop.is_set():
            return
        self._since = time.monotonic()
        credential = self.config.get("passphrase") or ""
        valid = (isinstance(credential, str) and bool(credential.strip())
                 and credential.isascii() and credential.isprintable())
        if not self.mock and not valid:
            self._reason = "未配置有效遥测凭据"
        self._simulate()
        jobs = [self._watch]
        if not self.mock and valid:
            jobs.append(self._connect)
        for job in jobs:
            thread = threading.Thread(target=job, daemon=True, name="Verse" + job.__name__)
            self._threads.append(thread)
            thread.start()

    def stop(self):
        self._stop.set()
        with self._guard:
            for controller in (self._live, self._sim):
                if controller:
                    controller.close()
            channel = self._channel
        if channel:
            channel.close()
        for thread in self._threads:
            if thread is not threading.current_thread():
                thread.join(timeout=2)

    def _simulate(self):
        if not self._sim:
            self._sim = ActionController(self.config, dry_run=True)
            self._since = time.monotonic()
        state = mock_snapshot(time.monotonic() - self._since)
        if not self.mock:
            state.update(connected=False, status_text=self._reason + " · 模拟数据 (Mock)")
        self._publish(state, self._sim)

    def _watch(self):
        while not self._stop.wait(.05):
            stale = None
            with self._guard:
                if self._stop.is_set():
                    return
                timeout = STALE_SECONDS if self._live else 5.0
                if self._channel is not None and time.monotonic() - self._last > timeout:
                    stale, self._channel = self._channel, None
                    if self._live:
                        self._live.close()
                    self._live = None
                    self._reason = "遥测超时，等待重连"
                if self._live is None:
                    self._simulate()
            if stale:
                stale.close()

    def _connect(self):
        try:
            import grpc
            from proto.sc.game.telemetry.v1 import api_pb2 as api, api_pb2_grpc as rpc
            target = _target(self.config)
        except (ImportError, OSError, RuntimeError, TypeError, ValueError):
            self._reason = "请检查 gRPC 依赖与地址"
            return

        metadata = (("authorization", "Bearer " + self.config["passphrase"]),)
        delay = 1.0
        while not self._stop.is_set():
            channel = controller = None
            reason = "遥测断开，等待重连"
            try:
                channel = grpc.insecure_channel(
                    target, options=(("grpc.enable_http_proxy", 0), ("grpc.enable_retries", 0)))
                with self._guard:
                    if self._stop.is_set():
                        return
                    self._channel = channel
                    self._last = time.monotonic()
                stub = rpc.GameTelemetryServiceStub(channel)
                controller = ActionController(self.config, stub=stub, metadata=metadata)
                if self._stop.is_set():
                    return
                stream = stub.TelemetryStream(api.TelemetryStreamRequest(), metadata=metadata)
                for frame in stream:
                    state = normalize_frame(frame, self._contract_cache)
                    with self._guard:
                        if self._stop.is_set() or channel is not self._channel:
                            break
                        if self._sim:
                            self._sim.close()
                            self._sim = None
                        self._live = controller
                        self._last = time.monotonic()
                        # The original protobuf is valid for this callback only. Keep
                        # it out of UI snapshots, AI prompts and persistent logs.
                        self.starbox_frame = frame
                        try:
                            self._publish(state, controller)
                        finally:
                            self.starbox_frame = None
                    delay = 1.0
            except grpc.RpcError as exc:
                if exc.code() in (grpc.StatusCode.UNAUTHENTICATED, grpc.StatusCode.PERMISSION_DENIED):
                    reason = "遥测认证失败，请检查游戏设置"
                    delay = max(15, delay)
                else:
                    reason = "遥测不可用，等待重连"
            except Exception:
                reason = "遥测读取失败，等待重连"
            finally:
                if controller:
                    controller.close()
                with self._guard:
                    self._channel = self._live = None
                    self._contract_cache.clear()
                    self._reason = reason
                    if not self._stop.is_set():
                        self._simulate()
                if channel:
                    channel.close()
            self._stop.wait(delay)
            delay = min(30, delay * 2)
