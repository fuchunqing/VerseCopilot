"""Local-only alerts. No network, model or ship control dependencies."""
from __future__ import annotations

import asyncio
import ctypes
import hashlib
import heapq
import math
from pathlib import Path
import re
import sys
import threading
import time
import wave


def _float(value, default):
    try:
        value = float(value)
        return value if math.isfinite(value) else default
    except (ValueError, TypeError, OverflowError):
        return default


LIGHTS = {
    "PWR": "电源", "WPN": "武器系统", "THR": "推进器", "SHLD": "护盾系统",
    "COOL": "冷却系统", "QDRV": "量子引擎", "RADR": "雷达",
    "PROX": "碰撞预警", "HIT": "机体受击", "MISL": "导弹来袭",
}


class FastAlerts:
    def __init__(self, thresholds=None):
        self.cfg = thresholds or {}
        self.cooldown = max(0, _float(self.cfg.get("cooldown_seconds"), 8))
        heights = self.cfg.get("landing_callouts_m", [100, 50, 40, 30, 20, 10, 5, 2])
        self.heights = sorted({_float(h, 0) for h in heights if _float(h, 0) > 0})
        self._last = {}
        self._altitude = None
        self._shield_charging = False
        self._prev_weakest_shield = None
        self._prev_pilot = None
        self._prev_ship_name = None
        self._prev_lights = set()
        self._prev_cm = {}
        self._cm_settle_until = -math.inf
        self._cm_prev_power = None
        self._cm_prev_pilot = None
        self._cm_prev_ship = ""
        self._cm_zero_since = {}
        self._weapon_brief_pending = False
        self._last_health_reported = None
        self._prev_master_mode = None
        self._prev_qt_state = None
        self._qt_ready_announced_for = None
        self._qt_active_dest = ""
        self._qt_eta_announced = False
        self._qt_soon_announced = False
        self._qt_short_jump = False
        self._qt_jump_start = None
        self._ship_qt_burn = {}
        self._ship_max_weapons = {}
        self._prev_gear = None
        self._prev_lights_on = None
        self._prev_nv = None
        self._prev_vtol = None
        self._prev_engines = None
        self._prev_powerplants = None
        self._prev_landed = None
        self._takeoff_at = -math.inf
        self._prev_hull_health = None
        self._hull_stage_reported = 100
        self._prev_h2 = None
        self._prev_qt_fuel = None
        self._last_damage_at = -math.inf
        self._high_g_since = None
        self._gloc_strain = 0.0
        self._last_g_at = None
        self._sink_since = None
        self._decel_warned = False
        self._prev_heading = None
        self._heading_deltas = []
        self._g_osc_window = []
        self._h2_window = []
        self._hunger_window = []
        self._thirst_window = []
        self._shield_faces_prev = None
        self._shield_faces_at = None
        self._in_atmosphere = None
        self._atmo_exit_soon_announced = False
        self._qt_overtime_warned = False
        self._qt_nav_stalled_since = None
        self._qt_fault_warned = False
        self._gear_check_pending = True
        self._traffic_egg_pending = True
        self._online_announced = False
        self._online_first_seen = None
        self._prev_outdoor = None
        self._leave_seat_pending_at = None
        self._board_prev_pilot = None
        self._last_outdoor_temp = None
        self._contract_seen = False
        self._prev_contract_key = None
        self._prev_contract_obj = ""
        self._prev_contract_completed = None
        self._contract_warned_3m = False
        self._contract_warned_1m = False
        self._prev_uec = None
        self._prev_crime_stat = None
        self._prev_intox = 0
        self._prev_door_open = None
        self._prev_door_locked = None
        self._prev_boost_crit = None
        self._prev_transformed = None
        self._prev_life_support = None
        self._prev_gravity_gen = None
        self._prev_fset = {}
        self._suppress_until = {}
        self.warnings = []

    def update_config(self, thresholds=None) -> None:
        """Hot-update alert toggles and thresholds without resetting live flight state."""
        self.cfg = thresholds or {}
        self.cooldown = max(0, _float(self.cfg.get("cooldown_seconds"), 8))
        heights = self.cfg.get("landing_callouts_m", [100, 50, 40, 30, 20, 10, 5, 2])
        self.heights = sorted({_float(h, 0) for h in heights if _float(h, 0) > 0})

    def suppress_state_announcement(self, key: str, seconds: float = 3.5, *, now=None) -> None:
        """Avoid double-speaking when a voice command already announced the state change."""
        t = time.monotonic() if now is None else now
        self._suppress_until[key] = t + max(0.0, seconds)

    def evaluate(self, snapshot, *, now=None):
        """Return fresh spoken messages. Active indicators remain visible during cooldown."""
        now = time.monotonic() if now is None else now
        cfg = self.cfg
        self.warnings = list(dict.fromkeys(snapshot.get("warnings", [])))
        messages = []

        def _code_enabled(code: str) -> bool:
            if code == "APPROACH_DECEL":
                return bool(cfg.get("enable_braking_alerts", True))
            if code.startswith("QT_"):
                if code == "QT_CONTRACT_OVERTIME" and not cfg.get("enable_contract_alerts", True):
                    return False
                return bool(cfg.get("enable_quantum_alerts", True))
            if code in ("STATE_ENTER_SEAT", "STATE_LEAVE_SEAT", "ENV_OUTDOOR", "ENV_INDOOR", "CABIN_FIRE", "CABIN_COLD"):
                return bool(cfg.get("enable_cabin_env_alerts", True))
            if code in ("WEAPON_SELF_CHECK", "WEAPON_SELF_CHECK_START"):
                return bool(cfg.get("enable_weapon_self_check", True))
            if code.startswith(("CONTRACT_", "CRIMESTAT_")) or code == "UEC_RECEIVED":
                return bool(cfg.get("enable_contract_alerts", True))
            if code == "TRAFFIC_SAFETY_EGG":
                return bool(cfg.get("enable_traffic_easter_egg", True))
            if code == "PREFLIGHT_GEAR_CHECK":
                return bool(cfg.get("enable_gear_check", True))
            if code.startswith(("STATE_", "ATMO_", "MODE_", "SERVICE_", "LIFE_SUPPORT_", "GRAVITY_GEN_")) or code == "BOOST_CRITICAL":
                return bool(cfg.get("enable_ship_state_alerts", True))
            return True

        def emit(code, message, *, indicator=True):
            if not _code_enabled(code):
                return
            if indicator and code not in self.warnings:
                self.warnings.append(code)
            if now - self._last.get(code, -math.inf) >= self.cooldown:
                self._last[code] = now
                messages.append(message)

        def low(value, key, default):
            return value is not None and value <= _float(cfg.get(key), default)

        def _env_parts(snap: dict, *, include_ship: bool = False) -> list[str]:
            parts: list[str] = []
            loc = (snap.get("location_name") or "").strip()
            juris = (snap.get("jurisdiction") or "").strip()
            armistice = snap.get("armistice_zone")
            if loc:
                parts.append(f"当前位于{loc}")
            if juris and juris.lower() not in loc.lower():
                parts.append(f"属于{juris}")
            if armistice is True:
                parts.append("处于安全区")
            if include_ship and snap.get("pilot") is True:
                raw_ship = (snap.get("ship_name") or "").strip()
                # Game localized ship names often include "中文名\nEnglish Name"; speak only the first line.
                ship = raw_ship.splitlines()[0].strip() if raw_ship else ""
                if ship and ship not in ("未知", "Unknown", "N/A"):
                    parts.append(f"当前载具{ship}")
            env = snap.get("environment") or {}
            temp = env.get("temperature_c")
            grav = env.get("gravity_g")
            breathable = env.get("breathable")
            rad = env.get("radiation")
            pres = env.get("pressure_atm")
            in_cockpit = snap.get("pilot") is True
            if in_cockpit:
                env_prefix = "舱内"
            else:
                is_indoor = (
                    breathable is True
                    and (grav is None or 0.9 <= grav <= 1.1)
                    and (temp is None or 15.0 <= temp <= 28.0)
                    and (pres is None or 0.95 <= pres <= 1.05)
                    and (rad is None or rad <= 0.1)
                )
                env_prefix = "室内" if is_indoor else "室外"
            if temp is not None:
                t_int = int(round(temp))
                parts.append(f"{env_prefix}零下{abs(t_int)}度" if t_int < 0 else f"{env_prefix}{t_int}度")
            if grav is not None:
                parts.append(f"重力{grav:g}G")
            if breathable is True:
                parts.append("大气可呼吸")
            elif breathable is False:
                parts.append("不可直接呼吸，请保持头盔密闭")
            if rad is not None and rad > 0.1:
                parts.append("注意检测到环境辐射")
            return parts

        if snapshot.get("connected") is True and snapshot.get("mode") == "live":
            p_handle = (snapshot.get("player_name") or "").strip()
            if p_handle:
                try:
                    from .ship_specs import prefetch_citizen_rank_async
                    prefetch_citizen_rank_async(p_handle)
                except Exception:
                    pass

        # Online greeting & environment briefing on live connection (wait up to 1.5s for initial location/env)
        if snapshot.get("connected") is False:
            self._online_announced = False
            self._online_first_seen = None
        elif snapshot.get("connected") is True and snapshot.get("mode") == "live" and not self._online_announced:
            if self._online_first_seen is None:
                self._online_first_seen = now
            env_now = snapshot.get("environment") or {}
            # SC 5.0 often emits a ~0.5s default (21.0C, 1.0G, 1.0atm) frame right on connect/exit before real outdoor values arrive.
            looks_like_default_env = (
                snapshot.get("pilot") is not True
                and env_now.get("temperature_c") == 21.0
                and env_now.get("gravity_g") == 1.0
                and env_now.get("pressure_atm") == 1.0
            )
            env_parts = _env_parts(snapshot, include_ship=True)
            waited = now - self._online_first_seen
            if (env_parts and (not looks_like_default_env or waited >= 1.2)) or waited >= 1.5:
                self._online_announced = True
                if env_parts:
                    emit("SYSTEM_ONLINE", "副驾系统已上线，欢迎回来，指挥官，" + "，".join(env_parts) + "。", indicator=False)
                else:
                    emit("SYSTEM_ONLINE", "副驾系统已上线，欢迎回来，指挥官，系统连接正常，随时待命。", indicator=False)

        raw_warnings_all = snapshot.get("warnings", [])
        hull_hp = snapshot.get("hull_health_pct")
        hull_dropped = (
            hull_hp is not None and self._prev_hull_health is not None
            and hull_hp < self._prev_hull_health - 0.5
        )
        hull_repaired = (
            hull_hp is not None and self._prev_hull_health is not None
            and self._prev_hull_health < 98.0 and hull_hp >= 99.5
        )
        if hull_hp is not None:
            self._prev_hull_health = hull_hp
            if hull_hp >= 95.0:
                self._hull_stage_reported = 100
        if hull_repaired and snapshot.get("mode") == "live":
            self._hull_stage_reported = 100
            emit("SERVICE_REPAIR", "船体修复完成，结构完整度百分百。", indicator=False)
        if hull_dropped or any(w in ("HIT", "HIT_CRITICAL") for w in raw_warnings_all):
            self._last_damage_at = now
        in_combat_damage = (now - self._last_damage_at) <= 5.0
        actively_taking_damage = (
            hull_dropped
            or any(w in ("HIT", "HIT_CRITICAL") for w in raw_warnings_all)
            or (now - self._last_damage_at) <= 3.0
        )
        # Only treat power/engine loss as combat damage when actively damaged in flight (or soft-dead <=5% hull),
        # never when the pilot manually presses I/U after landing or while flying a previously damaged ship safely.
        ship_broken = (
            (hull_hp is not None and hull_hp <= 5.0)
            or (actively_taking_damage and snapshot.get("is_landed") is not True)
        )
        if hull_dropped and hull_hp is not None and snapshot.get("mode") == "live":
            hp_int = max(0, int(round(hull_hp)))
            if hull_hp <= 5.0 and self._hull_stage_reported > 5:
                self._hull_stage_reported = 5
                emit("HULL_DESTROYED", "警告，飞船严重损毁，动力已失效，请立即检查机体状态！")
            elif hull_hp <= 30.0 and self._hull_stage_reported > 30:
                self._hull_stage_reported = 30
                emit("HULL_CRITICAL", f"警告，船体严重受损，完整度剩余{hp_int}%，请立即检查飞船并尽快维修！")
            elif hull_hp <= 60.0 and self._hull_stage_reported > 60:
                self._hull_stage_reported = 60
                emit("HULL_DAMAGED", f"注意，船体受损，完整度剩余{hp_int}%。")
            elif hull_hp <= 85.0 and self._hull_stage_reported > 85:
                self._hull_stage_reported = 85
                emit("HULL_LIGHT_DAMAGE", f"船体轻微受损，完整度{hp_int}%。", indicator=False)

        alt, previous = snapshot.get("altitude_m"), self._altitude
        self._altitude = alt
        if (cfg.get("enable_landing_callouts", True) and alt is not None
                and previous is not None and previous > alt >= 0
                and snapshot.get("is_landed") is not True
                and (snapshot.get("landing_gear_down") or alt <= 100)):
            # If a slow frame crosses multiple gates, announce only the nearest one.
            for height in self.heights:
                if alt <= height < previous:
                    emit(f"ALT_{height:g}", f"高度{height:g}米。", indicator=False)
                    break

        # Aviation EGPWS (Mode 1 Sink Rate / Pull Up, Mode 3 Don't Sink, Mode 4 Too Low Gear)
        if cfg.get("enable_landing_callouts", True) and snapshot.get("is_landed") is not True:
            risk = snapshot.get("impact_risk")
            tti = snapshot.get("tti_seconds")
            vsi = snapshot.get("vertical_speed_mps")
            v_down = (-vsi) if vsi is not None and vsi < 0 else 0.0
            gear_down = snapshot.get("landing_gear_down") is True
            lead_s = _float(cfg.get("gpws_lead_seconds"), 4.0)

            min_pull_v = 22.0 if gear_down else 18.0
            min_caution_v = 32.0 if gear_down else 22.0
            is_pull_cond = (
                (risk == "pull_up" and (tti is None or tti <= lead_s + 0.5) and (vsi is None or v_down >= min_pull_v))
                or (tti is not None and tti <= lead_s and v_down >= min_pull_v)
            )
            is_caution_cond = (
                (not is_pull_cond)
                and (
                    (risk == "caution" and (tti is None or tti <= lead_s + 2.0) and (vsi is None or v_down >= min_caution_v))
                    or (tti is not None and tti <= lead_s + 1.5 and v_down >= min_caution_v)
                )
            )
            if is_pull_cond or is_caution_cond:
                if self._sink_since is None:
                    self._sink_since = now
                sustained_dive = (now - self._sink_since) >= 0.6 or (tti is not None and tti <= 2.5)
                if sustained_dive:
                    if is_pull_cond:
                        self._last["PULL_UP"] = min(self._last.get("PULL_UP", -math.inf), now - max(0, self.cooldown - 2.5))
                        if str(cfg.get("rwr_style") or "sc_copilot").strip().lower() == "fighter_vws":
                            emit("PULL_UP", "拉起！拉起！")
                        else:
                            tti_txt = f"预计{max(1, int(round(tti)))}秒撞地！" if tti is not None else ""
                            emit("PULL_UP", f"警告，下降过快，立即拉起！{tti_txt}")
                    elif is_caution_cond:
                        if str(cfg.get("rwr_style") or "sc_copilot").strip().lower() == "fighter_vws":
                            emit("SINK_RATE", "下沉率过大！")
                        else:
                            emit("SINK_RATE", "下降速率偏高，注意减速拉平。")
            else:
                self._sink_since = None

            # Proactive Top-of-Descent / Braking-Distance deceleration advisory (SCM + NAV cruise; only skip during active QT warp)
            spd_now = snapshot.get("speed_mps")
            brake_d = snapshot.get("braking_distance_m")
            in_qt_warp = snapshot.get("quantum_state") == "traveling"
            if spd_now is not None and (spd_now < 50.0 or v_down < 3.0):
                self._decel_warned = False
            if (
                not is_pull_cond
                and not is_caution_cond
                and not in_qt_warp
                and not self._decel_warned
                and alt is not None and alt > 120.0
                and spd_now is not None and spd_now >= 80.0
                and v_down >= 12.0
                and brake_d is not None and alt <= brake_d * 2.2
            ):
                self._decel_warned = True
                emit("APPROACH_DECEL", "当前空速偏高，已进入建议减速距离，请提前减速进近。", indicator=False)

            # Damaged-ship torque-imbalance spin detector:
            # Channel 1 (planetary): 2.2s sliding heading yaw-rate window
            # Channel 2 (deep space / roll tumble): 2.5s G-force oscillation swing & total variation
            hdg = snapshot.get("heading_deg")
            g_cur = (snapshot.get("vitals") or {}).get("g_force")
            thr_bad = any(w in ("THR", "THR_CRITICAL") for w in raw_warnings_all)
            ship_hurt = thr_bad or (hull_hp is not None and hull_hp < 85.0)
            if (
                snapshot.get("mode") == "live"
                and snapshot.get("pilot") is True
                and snapshot.get("is_landed") is not True
                and snapshot.get("quantum_state") != "traveling"
                and ship_hurt
            ):
                if hdg is not None:
                    if self._prev_heading is not None:
                        d_deg = ((hdg - self._prev_heading + 540.0) % 360.0) - 180.0
                        if abs(d_deg) > 0.01:
                            self._heading_deltas.append((now, d_deg))
                    self._prev_heading = hdg
                    self._heading_deltas = [(t0, d0) for t0, d0 in self._heading_deltas if now - t0 <= 2.2]
                    if len(self._heading_deltas) >= 3:
                        span = now - self._heading_deltas[0][0]
                        net_deg = sum(d0 for _, d0 in self._heading_deltas)
                        if span >= 1.0 and abs(net_deg) >= 55.0 and (abs(net_deg) / span) >= 25.0:
                            if net_deg > 0:
                                emit("TORQUE_SPIN", "警告，检测到机体向右持续异常自转，疑似右侧推进器受损导致力矩失衡，请注意稳住姿态并减速！")
                            else:
                                emit("TORQUE_SPIN", "警告，检测到机体向左持续异常自转，疑似左侧推进器受损导致力矩失衡，请注意稳住姿态并减速！")
                if g_cur is not None:
                    self._g_osc_window.append((now, float(g_cur)))
                    self._g_osc_window = [(t0, g0) for t0, g0 in self._g_osc_window if now - t0 <= 2.5]
                    if len(self._g_osc_window) >= 6 and (now - self._g_osc_window[0][0]) >= 0.8:
                        g_vals = [g0 for _, g0 in self._g_osc_window]
                        g_swing = max(g_vals) - min(g_vals)
                        g_tv = sum(abs(g_vals[i] - g_vals[i - 1]) for i in range(1, len(g_vals)))
                        if g_swing >= 1.2 and g_tv >= 3.5:
                            emit("TORQUE_SPIN", "警告，检测到机体姿态剧烈震荡自转，疑似推进器受损导致力矩失衡，请注意稳住姿态并减速！")
            else:
                self._prev_heading = hdg
                self._heading_deltas.clear()
                self._g_osc_window.clear()

            # EGPWS Mode 3: Don't Sink! (losing altitude shortly after takeoff)
            if (now - self._takeoff_at) <= 12.0 and alt is not None and 8.0 <= alt <= 200.0 and v_down >= 6.0:
                emit("EGPWS_DONT_SINK", "警告，不要下沉！", indicator=False)

            # EGPWS Mode 4: Too Low, Gear! (descending below 70m with landing gear still retracted)
            if (
                snapshot.get("mode") == "live"
                and snapshot.get("landing_gear_down") is False
                and alt is not None and 10.0 <= alt <= 70.0
                and v_down >= 3.0
                and not is_pull_cond
            ):
                emit("EGPWS_TOO_LOW_GEAR", "高度过低，请放下起落架！", indicator=False)
        else:
            self._sink_since = None
            self._decel_warned = False

        if cfg.get("enable_shield_alerts", True):
            values = [v for v in snapshot.get("shields", {}).values() if v is not None]
            weakest = min(values, default=None)
            shield_low_th = _float(cfg.get("shield_low_pct"), 35)
            master_mode = snapshot.get("master_mode")
            spooled = snapshot.get("master_mode_spooled")
            qt_state = snapshot.get("quantum_state")
            shields_powered = snapshot.get("shields_powered")
            pilot = snapshot.get("pilot")
            ship_name = snapshot.get("ship_name") or ""
            raw_warnings = snapshot.get("warnings", [])

            in_nav_or_quantum = (
                master_mode == "navigation"
                or spooled is False
                or qt_state in ("aligning", "traveling", "cooldown")
            )
            shields_offline = shields_powered is False
            just_boarded = (
                bool(snapshot.get("entered_seat"))
                or (pilot is True and self._prev_pilot is False)
                or (bool(ship_name) and ship_name != self._prev_ship_name
                    and weakest is not None and weakest <= shield_low_th)
                or (self._prev_weakest_shield is None and shields_powered is True
                    and weakest is not None and weakest <= 1.0)
            )
            self._prev_pilot = pilot
            if ship_name:
                self._prev_ship_name = ship_name

            if in_nav_or_quantum or shields_offline or just_boarded:
                self._shield_charging = True

            taking_hit = any(w in ("HIT", "HIT_CRITICAL") for w in raw_warnings)
            shield_dropping = (
                self._prev_weakest_shield is not None
                and weakest is not None
                and weakest < self._prev_weakest_shield - 1.0
            )
            if self._shield_charging and not in_nav_or_quantum and not shields_offline:
                if weakest is not None and weakest > shield_low_th:
                    self._shield_charging = False
                elif taking_hit or (shield_dropping and not just_boarded):
                    self._shield_charging = False

            self._prev_weakest_shield = weakest

            suppress_shield = in_nav_or_quantum or shields_offline or self._shield_charging
            if suppress_shield:
                self.warnings = [
                    w for w in self.warnings
                    if w.removesuffix("_CRITICAL") != "SHLD"
                    and not (in_nav_or_quantum and w == "QDRV")
                ]
            else:
                if low(weakest, "shield_critical_pct", 15):
                    emit("SHIELD_CRITICAL", "警告，护盾濒临失效。")
                elif low(weakest, "shield_low_pct", 35):
                    emit("SHIELD_LOW", "护盾偏低。")

                # Multi-face shield breach countdown & recommended safe side (only for multi-face ships)
                sh_dict = snapshot.get("shields") or {}
                valid_faces = {
                    k: sh_dict.get(k) for k in ("front", "back", "left", "right")
                    if sh_dict.get(k) is not None
                }
                is_multiface = len(valid_faces) >= 2 and (max(valid_faces.values()) - min(valid_faces.values()) >= 1.0)
                if is_multiface and self._shield_faces_prev and self._shield_faces_at is not None:
                    dt_s = now - self._shield_faces_at
                    if dt_s >= 0.4:
                        face_zh = {"front": "前盾", "back": "后盾", "left": "左舷护盾", "right": "右舷护盾"}
                        side_zh = {"front": "前向", "back": "尾部", "left": "左舷", "right": "右舷"}
                        worst_face, worst_ttl = None, 999.0
                        for fk, cur_v in valid_faces.items():
                            prev_v = self._shield_faces_prev.get(fk)
                            if prev_v is not None and prev_v > cur_v and cur_v < 65.0:
                                rate = (prev_v - cur_v) / dt_s
                                if rate >= 4.0:
                                    ttl_s = cur_v / rate
                                    if 0.8 <= ttl_s <= 6.0 and ttl_s < worst_ttl:
                                        worst_face, worst_ttl = fk, ttl_s
                        if worst_face is not None:
                            best_face = max(valid_faces, key=lambda k: valid_faces[k])
                            sec_i = max(1, int(round(worst_ttl)))
                            if best_face != worst_face and valid_faces[best_face] >= valid_faces[worst_face] + 25.0:
                                emit("SHIELD_BREACH_ETA", f"{face_zh[worst_face]}预计{sec_i}秒击穿，建议转向{side_zh[best_face]}承伤！")
                            else:
                                emit("SHIELD_BREACH_ETA", f"{face_zh[worst_face]}预计{sec_i}秒击穿！")
                        self._shield_faces_prev = dict(valid_faces)
                        self._shield_faces_at = now
                elif valid_faces and self._shield_faces_prev is None:
                    self._shield_faces_prev = dict(valid_faces)
                    self._shield_faces_at = now

        engines_off = snapshot.get("engines_powered") is False or snapshot.get("powerplants_on") is False
        manual_power_off = engines_off and not in_combat_damage
        is_landed_now = snapshot.get("is_landed") is True
        if cfg.get("enable_fuel_alerts", True) and not engines_off and not is_landed_now:
            fuel = snapshot.get("fuel", {})
            h2 = fuel.get("hydrogen_pct")
            qt_f = fuel.get("quantum_pct")
            if snapshot.get("mode") == "live":
                if h2 is not None and self._prev_h2 is not None and 1.0 < self._prev_h2 < 92.0 and h2 >= 99.0:
                    emit("SERVICE_H2", "氢燃料已加满。", indicator=False)
                if qt_f is not None and self._prev_qt_fuel is not None and 1.0 < self._prev_qt_fuel < 92.0 and qt_f >= 99.0:
                    emit("SERVICE_QT", "量子燃料已加满。", indicator=False)
            # Detect sudden 0% fuel valve cutoff right as engines shut down (avoid false low-fuel alarm)
            h2_valve_cut = h2 is not None and h2 <= 0.1 and self._prev_h2 is not None and self._prev_h2 > 3.0
            qt_valve_cut = qt_f is not None and qt_f <= 0.1 and self._prev_qt_fuel is not None and self._prev_qt_fuel > 3.0
            if h2 is not None and h2 > 1.0:
                self._prev_h2 = h2
            if qt_f is not None and qt_f > 1.0:
                self._prev_qt_fuel = qt_f
            if not h2_valve_cut and low(h2, "hydrogen_fuel_low_pct", 25):
                is_vws = str(cfg.get("rwr_style") or "sc_copilot").strip().lower() == "fighter_vws"
                emit("HYDROGEN_LOW", "油量低！" if is_vws else "氢燃料不足。")
            # Real-time hydrogen endurance prediction (dFuel/dt over a sliding 5-12s window)
            if h2 is not None and snapshot.get("engines_powered") is True and snapshot.get("is_landed") is not True:
                self._h2_window.append((now, h2))
                self._h2_window = [(t0, v0) for t0, v0 in self._h2_window if now - t0 <= 12.0]
                if len(self._h2_window) >= 2:
                    t_old, v_old = self._h2_window[0]
                    dt_h2 = now - t_old
                    burn = v_old - h2
                    if dt_h2 >= 5.0 and burn > 0.15:
                        eta_s = h2 / (burn / dt_h2)
                        fuel["h2_eta_s"] = round(eta_s, 1)
                        if 10.0 <= eta_s <= 180.0:
                            mins, secs = divmod(int(round(eta_s)), 60)
                            t_str = f"{mins}分{secs}秒" if mins else f"{secs}秒"
                            emit("HYDROGEN_ETA_LOW", f"按当前耗油速率，氢燃料预计还能飞行{t_str}。", indicator=False)
            else:
                self._h2_window.clear()
            if not qt_valve_cut and low(qt_f, "quantum_fuel_low_pct", 20):
                emit("QUANTUM_LOW", "量子燃料不足。")

        if cfg.get("enable_vitals_alerts", True):
            vitals = snapshot.get("vitals", {})
            hp = vitals.get("health_pct")
            hp_th = _float(cfg.get("health_low_pct"), 50)
            if hp is not None and hp <= hp_th:
                hp_int = max(0, int(round(hp)))
                # If health keeps dropping (>=10% drop) or enters critical <=25%, bypass cooldown immediately!
                urgent_drop = (
                    cfg.get("urgent_health_interrupt", True)
                    and self._last_health_reported is not None
                    and (hp <= self._last_health_reported - 10 or (hp <= 25 < self._last_health_reported))
                )
                if urgent_drop:
                    self._last["HEALTH_LOW"] = -math.inf
                before_len = len(messages)
                emit("HEALTH_LOW", f"警告，生命值剩余{hp_int}%！" if hp <= 25 else f"驾驶员生命值偏低，剩余{hp_int}%。")
                if len(messages) > before_len:
                    self._last_health_reported = hp
            elif hp is not None and hp > hp_th + 5:
                self._last_health_reported = None
            if low(vitals.get("oxygen_pct"), "oxygen_low_pct", 90):
                emit("OXYGEN_LOW", "驾驶员血氧偏低。")
            force = vitals.get("g_force")
            suit_mode = str(cfg.get("suit_mode") or "default").strip().lower()
            if suit_mode == "silent_g":
                self._high_g_since = None
                self._gloc_strain = 0.0
                self._last_g_at = now
            else:
                dt_g = max(0.0, min(1.0, now - self._last_g_at)) if self._last_g_at is not None else 0.0
                self._last_g_at = now
                is_neg = force is not None and force < 0
                if suit_mode == "flight_suit":
                    g_onset, g_rate, g_instant = (2.8, 0.36, 5.2) if is_neg else (5.0, 0.28, 8.5)
                elif suit_mode == "combat_armor":
                    g_onset, g_rate, g_instant = (2.4, 0.42, 4.5) if is_neg else (4.2, 0.34, 7.2)
                else:
                    g_onset, g_rate, g_instant = (2.6, 0.39, 4.8) if is_neg else (4.6, 0.31, 8.0)
                if force is not None and abs(force) >= g_onset:
                    excess = abs(force) - g_onset + 0.5
                    delta = excess * g_rate * dt_g
                    self._gloc_strain = max(-1.2, min(1.2, self._gloc_strain + (-delta if is_neg else delta)))
                    if abs(force) >= g_instant or abs(self._gloc_strain) >= 0.62:
                        is_vws = str(cfg.get("rwr_style") or "sc_copilot").strip().lower() == "fighter_vws"
                        if is_neg:
                            emit("G_FORCE_HIGH", "负过载！" if is_vws else "负过载警告，注意红视，立即松杆！")
                        else:
                            emit("G_FORCE_HIGH", "过载！" if is_vws else "高过载警告，注意黑视，立即松杆！")
                else:
                    rec = 0.38 * dt_g
                    if self._gloc_strain > 0:
                        self._gloc_strain = max(0.0, self._gloc_strain - rec)
                    elif self._gloc_strain < 0:
                        self._gloc_strain = min(0.0, self._gloc_strain + rec)
            hr = vitals.get("heart_rate")
            if cfg.get("enable_heart_rate_alerts", False) and hr is not None and (0 < hr < 40 or hr > 160):
                emit("HEART_RATE_ABNORMAL", "心率异常。")
            def _vital_eta(window: list, cur_val):
                if cur_val is None or cur_val <= 0:
                    window.clear()
                    return None
                if window and cur_val > window[-1][1] + 0.5:
                    # Ate or drank -> reset rate window
                    window.clear()
                window.append((now, cur_val))
                window[:] = [(t0, v0) for t0, v0 in window if now - t0 <= 600.0]
                if len(window) >= 2:
                    t_old, v_old = window[0]
                    dt_v = now - t_old
                    drop = v_old - cur_val
                    if dt_v >= 20.0 and drop >= 0.3:
                        return round(cur_val / (drop / dt_v), 1)
                return None

            def _fmt_mins(sec: float | None) -> str:
                if sec is None or sec <= 0:
                    return ""
                mins = max(1, int(round(sec / 60.0)))
                if mins >= 60:
                    h, m = divmod(mins, 60)
                    return f"约{h}小时{m}分钟" if m else f"约{h}小时"
                return f"约{mins}分钟"

            hunger = vitals.get("hunger_pct")
            h_eta = _vital_eta(self._hunger_window, hunger)
            if h_eta is not None:
                vitals["hunger_eta_s"] = h_eta
            if hunger is not None and hunger <= 25:
                eta_txt = f"，预计还能坚持{_fmt_mins(h_eta)}" if h_eta is not None else ""
                emit("HUNGER_LOW", f"驾驶员饥饿度偏低，剩余{int(round(hunger))}%{eta_txt}，请注意进食。", indicator=False)
            elif h_eta is not None and h_eta <= 900.0:
                emit("HUNGER_ETA_LOW", f"按当前消耗，饱食度预计还能坚持{_fmt_mins(h_eta)}，请注意补充食物。", indicator=False)

            thirst = vitals.get("thirst_pct")
            t_eta = _vital_eta(self._thirst_window, thirst)
            if t_eta is not None:
                vitals["thirst_eta_s"] = t_eta
            if thirst is not None and thirst <= 25:
                eta_txt = f"，预计还能坚持{_fmt_mins(t_eta)}" if t_eta is not None else ""
                emit("THIRST_LOW", f"驾驶员水分偏低，剩余{int(round(thirst))}%{eta_txt}，请注意补水。", indicator=False)
            elif t_eta is not None and t_eta <= 900.0:
                emit("THIRST_ETA_LOW", f"按当前消耗，水分预计还能坚持{_fmt_mins(t_eta)}，请注意补充饮水。", indicator=False)
            btemp = vitals.get("body_temp_c")
            if btemp is not None:
                if btemp >= 40.0:
                    emit("BODY_TEMP_HIGH", f"警告，核心体温过高，{btemp:.1f}度，注意降温。")
                elif 10.0 < btemp <= 35.0:
                    emit("BODY_TEMP_LOW", f"警告，核心体温过低，{btemp:.1f}度，注意保暖。")
            intox = vitals.get("intoxication_level")
            if intox is not None:
                if intox >= 2 and intox > self._prev_intox:
                    emit("INTOX_HIGH", f"注意，药物中毒等级达到{int(intox)}级。", indicator=False)
                self._prev_intox = int(intox)

        if cfg.get("enable_warning_lights", True):
            is_landed = snapshot.get("is_landed") is True
            vsi = snapshot.get("vertical_speed_mps")
            spd = snapshot.get("speed_mps")
            gear_down = snapshot.get("landing_gear_down") is True
            prox_spd_th = _float(cfg.get("landing_prox_speed_mps"), 25.0)
            prox_vsi_th = _float(cfg.get("landing_prox_vsi_mps"), 10.0)
            # SC exposes motion, not attitude. Only deduplicate ordinary PROX
            # speech during a measured descent. Never hide the alert indicator.
            measured = all(type(v) in (float, int) and math.isfinite(v) for v in (alt, spd, vsi))
            gentle_final = (
                gear_down and snapshot.get("is_landed") is False
                and measured and 0 < alt <= 20.0
                and 0 < spd < min(25.0, prox_spd_th)
                and -min(10.0, prox_vsi_th) < vsi < 0
                and snapshot.get("impact_risk", "safe") == "safe"
            )
            # Keep takeoff suppression separate. An altitude jump alone can
            # also be a terrain change, so require a measured climb.
            is_climbing = type(vsi) in (float, int) and math.isfinite(vsi) and vsi > 0.5
            raw_lights = set(snapshot.get("warnings", []))
            if is_landed:
                self.warnings = [
                    w for w in self.warnings
                    if w not in ("WPN", "PROX", "PROX_CRITICAL")
                ]
            elif is_climbing:
                self.warnings = [
                    w for w in self.warnings
                    if w not in ("PROX", "PROX_CRITICAL")
                ]
            in_qt_nav = (
                snapshot.get("quantum_state") in ("aligning", "traveling", "cooldown")
                or snapshot.get("master_mode") == "navigation"
            )
            if manual_power_off:
                # Engines or powerplant manually turned off (not combat damage) -> suppress THR/PWR/COOL/QDRV/RADR/SHLD false alarms.
                self.warnings = [
                    w for w in self.warnings
                    if w.removesuffix("_CRITICAL") not in ("THR", "PWR", "COOL", "QDRV", "RADR", "SHLD")
                ]
            elif in_qt_nav:
                # Quantum travel / NAV mode automatically suspends main thrusters -> suppress THR/THR_CRITICAL false alarms.
                self.warnings = [
                    w for w in self.warnings
                    if w.removesuffix("_CRITICAL") != "THR"
                ]
            # Minor WPN indicator (state=3/4) is common when weapons are stowed/locked/low-power; only alert on WPN_CRITICAL.
            self.warnings = [w for w in self.warnings if w != "WPN"]
            active_lights = {w for w in self.warnings if w in raw_lights}
            for code in list(self.warnings):
                if code not in raw_lights:
                    continue
                if code == "PROX":
                    if "PROX_CRITICAL" in raw_lights:
                        continue  # one message at the higher severity
                    if gentle_final and code in self._prev_lights:
                        continue
                base = code.removesuffix("_CRITICAL")
                is_urgent_repeat = base in ("HIT", "MISL") or (base == "PROX" and not is_landed)
                # Steady non-urgent annunciators announce once on appearance instead of looping every cooldown.
                if not is_urgent_repeat and code in self._prev_lights:
                    continue
                name = LIGHTS.get(base, "仪表")
                is_crit = code.endswith("_CRITICAL")
                severity = "严重" if is_crit else ""
                rwr_style = str(cfg.get("rwr_style") or "sc_copilot").strip().lower()
                if base == "PROX":
                    msg = "障碍物！拉起！" if rwr_style == "fighter_vws" else f"{severity}碰撞预警，注意规避！"
                elif base == "HIT":
                    if rwr_style == "fighter_vws":
                        msg = "机体严重受损！" if is_crit else "机体中弹！"
                    else:
                        msg = f"{name}{severity}告警。"
                elif base == "MISL":
                    if is_crit:
                        cm_now = snapshot.get("countermeasures") or {}
                        no_cm = cm_now.get("flares") == 0 and cm_now.get("noise") == 0
                        if rwr_style == "sc_copilot":
                            msg = "警报，敌方导弹来袭，干扰弹已耗尽，请立即机动规避！" if no_cm else "警报，敌方导弹来袭，请立即规避！"
                        else:
                            msg = "敌方导弹！干扰弹耗尽，注意机动规避！" if no_cm else "敌方导弹！注意规避！"
                    else:
                        msg = "警告，已被敌方导弹锁定！" if rwr_style == "sc_copilot" else "导弹锁定！"
                elif base == "RADR":
                    if rwr_style == "sc_copilot":
                        msg = "警报，雷达严重受扰或被敌方锁定！" if is_crit else "警告，雷达被锁定或受干扰！"
                    else:
                        msg = "遭火控雷达照射！" if is_crit else "雷达锁定！"
                else:
                    msg = f"{name}{severity}告警。"
                emit(code, msg)
            self._prev_lights = active_lights
        else:
            self._prev_lights = set()

        # Manual keybind state-change announcements (gear, lights, VTOL, engines)
        if snapshot.get("mode") == "live":
            def _announce_toggle(key: str, cur, prev, on_msg: str, off_msg: str):
                if cur is not None and prev is not None and cur != prev:
                    if now >= self._suppress_until.get(key, -math.inf):
                        emit(f"STATE_{key.upper()}", on_msg if cur else off_msg, indicator=False)

            cur_gear = snapshot.get("landing_gear_down")
            _announce_toggle("gear", cur_gear, self._prev_gear, "起落架已部署，着陆姿态确认。", "起落架已收起，飞行姿态恢复。")
            if cur_gear is not None:
                self._prev_gear = cur_gear

            cur_lights = snapshot.get("lights_enabled")
            _announce_toggle("lights", cur_lights, self._prev_lights_on, "外部照明阵列已点亮。", "外部照明已关闭。")
            if cur_lights is not None:
                self._prev_lights_on = cur_lights

            cur_nv = snapshot.get("night_vision_on")
            _announce_toggle("night_vision", cur_nv, self._prev_nv, "夜视仪已开启，微光增强上线。", "夜视仪已关闭。")
            if cur_nv is not None:
                self._prev_nv = cur_nv

            cur_vtol = snapshot.get("vtol_deployed")
            _announce_toggle("vtol", cur_vtol, self._prev_vtol, "垂直起降推进器已展开。", "垂直起降推进器已收起。")
            if cur_vtol is not None:
                self._prev_vtol = cur_vtol

            cur_eng = snapshot.get("engines_powered")
            in_qt_eng_pause = (
                snapshot.get("quantum_state") in ("aligning", "traveling", "cooldown")
                or snapshot.get("master_mode") == "navigation"
            )
            if not in_qt_eng_pause:
                if ship_broken:
                    if cur_eng is False and self._prev_engines is True:
                        is_vws = str(cfg.get("rwr_style") or "sc_copilot").strip().lower() == "fighter_vws"
                        emit("ENG_DAMAGED", "引擎故障！" if is_vws else "引擎受损失效！")
                else:
                    _announce_toggle("engines", cur_eng, self._prev_engines, "引擎已上线，推力系统待命。", "引擎已关闭。")
            if cur_eng is not None:
                self._prev_engines = cur_eng

            cur_pwr = snapshot.get("powerplants_on")
            if ship_broken:
                if cur_pwr is False and self._prev_powerplants is True:
                    is_vws = str(cfg.get("rwr_style") or "sc_copilot").strip().lower() == "fighter_vws"
                    emit("PWR_DAMAGED", "电源故障！" if is_vws else "主电源受损失效！")
            else:
                _announce_toggle("power", cur_pwr, self._prev_powerplants, "主电源已上线。", "主电源已关闭。")
            if cur_pwr is not None:
                self._prev_powerplants = cur_pwr

            cur_landed = snapshot.get("is_landed")
            if cur_landed is not None and self._prev_landed is not None and cur_landed != self._prev_landed:
                if cur_landed:
                    env = snapshot.get("environment") or {}
                    hazards = []
                    if env.get("breathable") is False:
                        hazards.append("不可呼吸")
                    t_c = env.get("temperature_c")
                    if t_c is not None and t_c <= -40:
                        hazards.append(f"极寒零下{abs(int(round(t_c)))}度")
                    elif t_c is not None and t_c >= 55:
                        hazards.append(f"高温{int(round(t_c))}度")
                    if env.get("radiation") is not None and env["radiation"] > 0.1:
                        hazards.append("存在环境辐射")
                    if hazards:
                        emit("STATE_LANDED", f"已安全着陆，注意室外{'且'.join(hazards)}，出舱前请检查头盔。", indicator=False)
                    else:
                        emit("STATE_LANDED", "已安全着陆。", indicator=False)
                else:
                    self._takeoff_at = now
                    takeoff_g = (snapshot.get("environment") or {}).get("gravity_g")
                    high_g_no_vtol = (
                        takeoff_g is not None and takeoff_g >= 1.0
                        and snapshot.get("vtol_deployed") is False
                    )
                    if (snapshot.get("doors") or {}).get("open") is True:
                        emit("STATE_TAKEOFF", "已离地升空，注意飞船舱门尚未关闭！", indicator=False)
                    elif high_g_no_vtol:
                        emit("STATE_TAKEOFF", "已离地升空，当前处于高重力环境，建议展开垂直起降推进器辅助爬升。", indicator=False)
                    else:
                        emit("STATE_TAKEOFF", "已离地升空。", indicator=False)
            if cur_landed is not None:
                self._prev_landed = cur_landed

            # Atmospheric entry / exit vs Space-Station Hangar artificial atmosphere airshield crossing
            env_now = snapshot.get("environment") or {}
            atmo = env_now.get("atmo_density")
            vsi_now = snapshot.get("vertical_speed_mps")
            prev_atmo = getattr(self, "_prev_atmo_val", None)
            loc_str = f"{snapshot.get('location_path') or ''} {snapshot.get('location_name') or ''}".lower()
            is_station_loc = bool(re.search(
                r"station|harbor|port\b|tressler|everus|baijini|seraphim|grim\s*hex|ruin|checkmate|orbituary|"
                r"hangar|lagrange|\bl[1-5]\b|空间站|港口|机库|拉格朗日",
                loc_str,
            ))
            # Crossing a hangar airshield causes an abrupt pressure/density jump (delta >= 0.45 in one step),
            # whereas real planetary atmosphere transitions smoothly.
            abrupt_airshield = prev_atmo is not None and atmo is not None and abs(atmo - prev_atmo) >= 0.45
            is_artificial_atmo = is_station_loc or abrupt_airshield
            if atmo is not None and cur_landed is not True:
                if self._in_atmosphere is None:
                    self._in_atmosphere = atmo >= 0.04
                elif not self._in_atmosphere and atmo >= 0.04:
                    self._in_atmosphere = True
                    self._atmo_exit_soon_announced = False
                    if is_artificial_atmo:
                        emit("ATMO_ENTER", "已进入人工加压环境，注意减速进库。", indicator=False)
                    else:
                        emit("ATMO_ENTER", "正在进入星球大气层，空速正在下降。", indicator=False)
                elif self._in_atmosphere and atmo <= 0.005:
                    self._in_atmosphere = False
                    self._atmo_exit_soon_announced = False
                    if is_artificial_atmo:
                        emit("ATMO_EXIT", "已脱离机库人工大气，进入真空太空。", indicator=False)
                    else:
                        emit("ATMO_EXIT", "已脱离大气层，进入太空环境。", indicator=False)
                elif (
                    self._in_atmosphere
                    and not is_artificial_atmo
                    and not self._atmo_exit_soon_announced
                    and 0.005 < atmo <= 0.08
                    and vsi_now is not None and vsi_now >= 8.0
                ):
                    self._atmo_exit_soon_announced = True
                    emit("ATMO_EXIT_SOON", "大气密度持续下降，即将脱离大气层，可准备切换导航模式校准跃迁。", indicator=False)
            if atmo is not None:
                self._prev_atmo_val = atmo

            # Doors, locks, transformation, boost critical, life support & gravity gen, flight settings
            doors = snapshot.get("doors") or {}
            cur_dopen = doors.get("open")
            _announce_toggle("doors", cur_dopen, self._prev_door_open, "飞船舱门已打开。", "飞船舱门已关闭。")
            if cur_dopen is not None:
                self._prev_door_open = cur_dopen

            cur_dlock = doors.get("locked")
            _announce_toggle("doorlocks", cur_dlock, self._prev_door_locked, "飞船舱门已锁定。", "飞船舱门已解锁。")
            if cur_dlock is not None:
                self._prev_door_locked = cur_dlock

            cur_xform = snapshot.get("transformed")
            _announce_toggle("transform", cur_xform, self._prev_transformed, "机体变形已展开。", "机体变形已收回。")
            if cur_xform is not None:
                self._prev_transformed = cur_xform

            boost = snapshot.get("boost") or {}
            cur_bcrit = boost.get("critical")
            if cur_bcrit is True and self._prev_boost_crit is False:
                emit("BOOST_CRITICAL", "加力推进槽耗尽，正在冷却充能。", indicator=False)
            if cur_bcrit is not None:
                self._prev_boost_crit = cur_bcrit

            cur_ls = snapshot.get("life_support_on")
            if cur_ls is False and self._prev_life_support is True and not manual_power_off:
                if ship_broken:
                    emit("LIFE_SUPPORT_DAMAGED", "船舱生命维持系统受损！")
                else:
                    emit("LIFE_SUPPORT_OFF", "注意，船舱生命维持系统已关闭。")
            if cur_ls is not None:
                self._prev_life_support = cur_ls

            cur_gg = snapshot.get("gravity_gen_on")
            if cur_gg is False and self._prev_gravity_gen is True and not manual_power_off:
                if ship_broken:
                    emit("GRAVITY_GEN_DAMAGED", "人工重力发生器受损！")
                else:
                    emit("GRAVITY_GEN_OFF", "注意，人工重力发生器已关闭。")
            if cur_gg is not None:
                self._prev_gravity_gen = cur_gg

            fset = snapshot.get("flight_settings") or {}
            in_qt_or_transition = (
                snapshot.get("quantum_state") in ("aligning", "traveling", "cooldown")
                or snapshot.get("master_mode") == "navigation"
                or snapshot.get("master_mode_spooled") is False
            )
            # Only voice-announce explicit pilot flight toggles (coupled/cruise) outside quantum/mode transitions;
            # ESP, prox_assist, g_safe, speed_limiter flip automatically during QT/NAV transitions and stay query-only.
            for fkey, on_txt, off_txt in (
                ("coupled", "耦合飞行模式已开启。", "已切换至解耦飞行模式。"),
                ("cruise", "巡航控制已开启。", "巡航控制已关闭。"),
            ):
                cur_val = fset.get(fkey)
                if not in_qt_or_transition:
                    _announce_toggle(fkey, cur_val, self._prev_fset.get(fkey), on_txt, off_txt)
                if cur_val is not None:
                    self._prev_fset[fkey] = cur_val

            if snapshot.get("actor_downed") is True:
                emit("ACTOR_DOWNED", "警告，驾驶员已倒地，请求医疗救援！")
            if snapshot.get("actor_dead") is True:
                self._gear_check_pending = True
                self._traffic_egg_pending = True
            if snapshot.get("actor_respawned") is True:
                self._gear_check_pending = True
                self._traffic_egg_pending = True
                emit("ACTOR_RESPAWNED", "生命体征已恢复，欢迎重新上线。", indicator=False)

            # First time sitting in pilot seat after login or death/respawn (excluding planetary surface outposts)
            entered_cockpit = snapshot.get("entered_seat") is True or (
                snapshot.get("pilot") is True and self._prev_pilot is False
            )
            egg_enabled = bool(cfg.get("enable_traffic_easter_egg", True))
            egg_every_seat = bool(cfg.get("easter_egg_every_seat", True))
            gear_check_enabled = bool(cfg.get("enable_gear_check", True))
            gear_every_seat = bool(cfg.get("gear_check_every_seat", False))
            p_handle = (snapshot.get("player_name") or "").strip()
            should_fire_egg = entered_cockpit and egg_enabled and bool(p_handle) and (
                egg_every_seat or self._traffic_egg_pending
            )
            should_fire_gear = entered_cockpit and gear_check_enabled and (
                gear_every_seat or self._gear_check_pending
            )
            if should_fire_egg:
                self._traffic_egg_pending = False
                if should_fire_gear:
                    self._gear_check_pending = False
                rank_zh = "星际公民"
                spoken_name = p_handle
                is_ground = False
                try:
                    from .ship_specs import get_cached_citizen_rank, handle_to_spoken_zh, is_ground_vehicle
                    rank_zh = get_cached_citizen_rank(p_handle)
                    spoken_name = handle_to_spoken_zh(p_handle) or p_handle
                    is_ground = is_ground_vehicle(snapshot.get("ship_name") or "", snapshot)
                except Exception:
                    pass
                juris = (snapshot.get("jurisdiction") or "").strip()
                raw_loc = (snapshot.get("location_name") or "").strip()
                loc_clean = re.sub(r"\s*\([^)]*\)\s*", "", raw_loc).strip()
                is_lawless = (
                    not juris
                    or any(k in f"{juris} {raw_loc}".lower() for k in ("pyro", "派罗", "unclaimed", "lawless", "无政府", "法外", "grim", "格里姆"))
                )
                authority = "联合地球帝国北京第三区交通委" if (is_lawless or not loc_clean) else f"{loc_clean}交通委"
                slogan = (
                    "道路千万条，安全第一条，行车不规范，亲人两行泪。"
                    if is_ground
                    else "航道千万条，安全第一条。飞行不规范。亲人两行泪。"
                )
                emit(
                    "TRAFFIC_SAFETY_EGG",
                    f"{rank_zh}，{spoken_name}，{authority}提醒您：{slogan}",
                    indicator=False,
                )
                if should_fire_gear:
                    emit(
                        "PREFLIGHT_GEAR_CHECK",
                        "请检查补给品，弹药、医疗枪、牵引枪和打捞装置已准备就绪。",
                        indicator=False,
                    )
            elif should_fire_gear:
                # Easter egg OFF (or not triggered this time): announce gear check
                loc_txt = f"{snapshot.get('location_path') or ''} {snapshot.get('location_name') or ''}".lower()
                is_surface_outpost = any(k in loc_txt for k in (
                    "outpost", "mining", "shubin", "shelter", "bunker", "facility",
                    "depot", "distribution", "cave", "wreck", "前哨", "矿场", "哨站",
                    "运营中心", "救援", "设施", "地下", "基地", "地表",
                ))
                if gear_every_seat or not is_surface_outpost:
                    self._gear_check_pending = False
                    emit(
                        "PREFLIGHT_GEAR_CHECK",
                        "请检查补给品，弹药、医疗枪、牵引枪和打捞装置已准备就绪。",
                        indicator=False,
                    )

            # Boarding cockpit (entering pilot seat): professional life-support & cabin welcome callout
            just_boarded_seat = snapshot.get("entered_seat") is True or (
                snapshot.get("pilot") is True and self._board_prev_pilot is False
            )
            if snapshot.get("pilot") is not None:
                self._board_prev_pilot = snapshot.get("pilot")
            if just_boarded_seat:
                self._leave_seat_pending_at = None
                self._prev_outdoor = False
                env_b = snapshot.get("environment") or {}
                t_b = env_b.get("temperature_c")
                ls_on = snapshot.get("life_support_on")
                if t_b is not None and t_b >= 45.0:
                    emit("STATE_ENTER_SEAT", f"警告，舱内温度异常升高至{int(round(t_b))}度，疑似起火，请立即检查！", indicator=False)
                elif ls_on is False:
                    emit("STATE_ENTER_SEAT", "指挥官，检测到已登舰，注意飞船维生系统当前处于关闭状态。", indicator=False)
                else:
                    b_parts = ["指挥官，检测到已登舰，飞船维生系统正在工作"]
                    if t_b is not None:
                        t_i = int(round(t_b))
                        b_parts.append(f"舱内零下{abs(t_i)}度" if t_i < 0 else f"舱内{t_i}度")
                    if self._last_outdoor_temp is not None:
                        to_i = int(round(self._last_outdoor_temp))
                        b_parts.append(f"室外零下{abs(to_i)}度" if to_i < 0 else f"室外{to_i}度")
                    emit("STATE_ENTER_SEAT", "，".join(b_parts) + "。", indicator=False)

            # Live cabin fire / thermal hazard monitoring while inside ship cockpit
            if snapshot.get("pilot") is True:
                t_cab = (snapshot.get("environment") or {}).get("temperature_c")
                if t_cab is not None:
                    if t_cab >= 45.0:
                        is_vws = str(cfg.get("rwr_style") or "sc_copilot").strip().lower() == "fighter_vws"
                        emit("CABIN_FIRE", "座舱起火！" if is_vws else f"警告，舱内温度异常升高至{int(round(t_cab))}度，疑似起火，请立即检查！")
                    elif t_cab <= -10.0 and snapshot.get("life_support_on") is not True:
                        emit("CABIN_COLD", f"注意，舱内温度骤降至零下{abs(int(round(t_cab)))}度，维生环境异常。")

            def _build_eva_brief(snap: dict) -> str:
                env_cur = snap.get("environment") or {}
                t_c = env_cur.get("temperature_c")
                g_v = env_cur.get("gravity_g")
                b_v = env_cur.get("breathable")
                p_v = env_cur.get("pressure_atm")
                r_v = env_cur.get("radiation")
                eva_parts = ["指挥官，检测到已离开加压空间"]
                loc_name = (snap.get("location_name") or "").strip()
                if loc_name:
                    eva_parts.append(f"当前位于{loc_name}")
                if t_c is not None:
                    t_i = int(round(t_c))
                    eva_parts.append(f"室外零下{abs(t_i)}度" if t_i < 0 else f"室外{t_i}度")
                if g_v is not None:
                    eva_parts.append(f"重力{g_v:g}G")
                if p_v is not None:
                    kpa = int(round(p_v * 101.325))
                    eva_parts.append("真空无气压环境" if kpa <= 2 else f"气压{kpa}千帕")
                if b_v is False:
                    eva_parts.append("大气不可呼吸或含有害气体，严禁摘下头盔")
                elif b_v is True:
                    if t_c is not None and t_c <= -20:
                        eva_parts.append("大气可呼吸，但极寒环境请注意保暖")
                    elif t_c is not None and t_c >= 45:
                        eva_parts.append("大气可呼吸，但高温环境请注意散热")
                    elif t_c is not None and t_c <= 8:
                        eva_parts.append("大气可呼吸，气温偏低注意保暖")
                    elif p_v is not None and (p_v < 0.5 or p_v > 1.5):
                        eva_parts.append("大气可呼吸，但气压偏离标准值，建议保持防护")
                    else:
                        eva_parts.append("大气可呼吸，符合人体常规作业环境")
                if r_v is not None and r_v > 0.1:
                    eva_parts.append("警告，检测到环境辐射，请做好防护并限制暴露时间")
                return "，".join(eva_parts) + "。"

            def _is_env_indoor(env_cur: dict) -> bool:
                t_c = env_cur.get("temperature_c")
                g_v = env_cur.get("gravity_g")
                b_v = env_cur.get("breathable")
                p_v = env_cur.get("pressure_atm")
                r_v = env_cur.get("radiation")
                return (
                    b_v is True
                    and (g_v is None or 0.9 <= g_v <= 1.1)
                    and (t_c is None or 15.0 <= t_c <= 28.0)
                    and (p_v is None or 0.95 <= p_v <= 1.05)
                    and (r_v is None or r_v <= 0.1)
                )

            # Exiting seat (hold Y): wait up to 1.0s if telemetry is still showing 21C/1G/1atm cabin residue
            if snapshot.get("left_seat") is True:
                env_cur = snapshot.get("environment") or {}
                has_env = any(env_cur.get(k) is not None for k in ("temperature_c", "gravity_g", "breathable"))
                if has_env and _is_env_indoor(env_cur) and env_cur.get("pressure_atm") == 1.0:
                    self._leave_seat_pending_at = now
                else:
                    self._leave_seat_pending_at = None
                    parts = ["已离开驾驶座", *_env_parts(snapshot, include_ship=False)]
                    emit("STATE_LEAVE_SEAT", "，".join(parts) + "。", indicator=False)
                    if has_env and not _is_env_indoor(env_cur):
                        self._prev_outdoor = True

            if self._leave_seat_pending_at is not None and snapshot.get("pilot") is not True:
                env_cur = snapshot.get("environment") or {}
                if not _is_env_indoor(env_cur):
                    self._leave_seat_pending_at = None
                    self._prev_outdoor = True
                    emit("ENV_OUTDOOR", _build_eva_brief(snapshot), indicator=False)
                elif (now - self._leave_seat_pending_at) >= 1.0:
                    self._leave_seat_pending_at = None
                    self._prev_outdoor = False
                    parts = ["已离开驾驶座", *_env_parts(snapshot, include_ship=False)]
                    emit("STATE_LEAVE_SEAT", "，".join(parts) + "。", indicator=False)

            # Stepping from cabin/indoor pressurized space out into planetary/lunar exterior (or back inside)
            if snapshot.get("pilot") is False and self._online_announced and self._leave_seat_pending_at is None:
                env_cur = snapshot.get("environment") or {}
                if any(env_cur.get(k) is not None for k in ("temperature_c", "gravity_g", "breathable")):
                    cur_outdoor = not _is_env_indoor(env_cur)
                    if cur_outdoor and env_cur.get("temperature_c") is not None:
                        self._last_outdoor_temp = env_cur.get("temperature_c")
                    if cur_outdoor and self._prev_outdoor is False and snapshot.get("left_seat") is not True:
                        emit("ENV_OUTDOOR", _build_eva_brief(snapshot), indicator=False)
                    elif not cur_outdoor and self._prev_outdoor is True and snapshot.get("left_seat") is not True:
                        t_in = env_cur.get("temperature_c")
                        in_parts = ["指挥官，检测到已进入封闭加压空间"]
                        if t_in is not None:
                            ti = int(round(t_in))
                            in_parts.append(f"室内零下{abs(ti)}度" if ti < 0 else f"室内{ti}度")
                        in_parts.append("大气可呼吸")
                        emit("ENV_INDOOR", "，".join(in_parts) + "。", indicator=False)
                    self._prev_outdoor = cur_outdoor
            elif snapshot.get("pilot") is True:
                self._prev_outdoor = False

            # Tracked contract announcements (new contract, objective progress, time-limit warnings)
            c = snapshot.get("contract")
            c_key = ((c.get("id") or c.get("title") or "").strip() if isinstance(c, dict) else "") or None
            c_title = (c.get("title") or "").strip() if isinstance(c, dict) else ""
            c_giver = (c.get("giver") or "").strip() if isinstance(c, dict) else ""
            c_obj = (c.get("objective") or "").strip() if isinstance(c, dict) else ""
            c_done = c.get("completed") if isinstance(c, dict) else None
            c_total = c.get("total") if isinstance(c, dict) else None
            c_rem = c.get("remaining_s") if isinstance(c, dict) else None

            if not self._contract_seen:
                self._contract_seen = True
                self._prev_contract_key = c_key
                self._prev_contract_obj = c_obj
                self._prev_contract_completed = c_done
            else:
                if c_key and c_key != self._prev_contract_key:
                    self._contract_warned_3m = False
                    self._contract_warned_1m = False
                    parts = [f"已追踪任务，{c_title or c_key}"]
                    if c_giver:
                        parts.append(f"发布方{c_giver}")
                    if c_obj:
                        parts.append(f"当前目标：{c_obj}")
                    emit("CONTRACT_NEW", "，".join(parts) + "。", indicator=False)
                elif c_key and c_key == self._prev_contract_key:
                    progressed = (
                        c_done is not None and self._prev_contract_completed is not None
                        and c_done > self._prev_contract_completed
                    )
                    obj_changed = bool(c_obj) and c_obj != self._prev_contract_obj
                    if progressed:
                        prog_txt = f"任务进度更新，已完成{c_done}项，共{c_total}项" if (c_total and c_total > 0) else f"任务进度更新，已完成{c_done}项"
                        if c_obj:
                            prog_txt += f"，下一步：{c_obj}"
                        emit("CONTRACT_PROGRESS", prog_txt + "。", indicator=False)
                    elif obj_changed:
                        emit("CONTRACT_OBJECTIVE", f"任务目标更新：{c_obj}。", indicator=False)
                elif not c_key and self._prev_contract_key:
                    self._contract_warned_3m = False
                    self._contract_warned_1m = False
                    emit("CONTRACT_END", "当前追踪任务已结束。", indicator=False)

                if c_key and c_rem is not None and c_rem > 0:
                    if c_rem <= 60 and not self._contract_warned_1m:
                        self._contract_warned_1m = True
                        self._contract_warned_3m = True
                        emit("CONTRACT_TIME_1M", "警告，当前任务剩余不到一分钟！", indicator=False)
                    elif c_rem <= 180 and not self._contract_warned_3m:
                        self._contract_warned_3m = True
                        emit("CONTRACT_TIME_3M", "注意，当前任务剩余不到三分钟。", indicator=False)

                self._prev_contract_key = c_key
                self._prev_contract_obj = c_obj
                self._prev_contract_completed = c_done

            # aUEC payout notification
            uec = snapshot.get("uec_balance")
            if uec is not None:
                if self._prev_uec is not None and uec > self._prev_uec:
                    delta = int(uec - self._prev_uec)
                    emit("UEC_RECEIVED", f"资金到账，入账{delta}信用点。", indicator=False)
                self._prev_uec = uec

            # CrimeStat change notification
            cs = snapshot.get("crime_stat")
            if cs is not None:
                if self._prev_crime_stat is not None and cs != self._prev_crime_stat:
                    if cs > self._prev_crime_stat:
                        emit("CRIMESTAT_UP", f"注意，当前犯罪等级提升至{int(cs)}级。", indicator=False)
                    elif cs == 0:
                        emit("CRIMESTAT_CLEAR", "犯罪记录已清除。", indicator=False)
                self._prev_crime_stat = cs

        # Mode & Quantum transition announcements (only active while in NAV/quantum; resets cleanly when leaving NAV)
        cur_mode = snapshot.get("master_mode")
        # Detect damaged / unpowered quantum drive when in NAV mode but spooling stays stuck at 0% for >=3.5s
        qt_fuel_check = (snapshot.get("fuel") or {}).get("quantum_pct")
        if (
            snapshot.get("mode") == "live"
            and snapshot.get("pilot") is True
            and cur_mode == "navigation"
            and snapshot.get("powerplants_on") is True
            and (qt_fuel_check is None or qt_fuel_check > 1.0)
            and snapshot.get("quantum_state") in (None, "", "off", "idle")
            and (snapshot.get("quantum_spool_pct") or 0) <= 0.1
        ):
            if self._qt_nav_stalled_since is None:
                self._qt_nav_stalled_since = now
            elif not self._qt_fault_warned and (now - self._qt_nav_stalled_since) >= 3.5:
                self._qt_fault_warned = True
                emit("QDRV_FAULT", "警告，导航模式下量子引擎无法预热，疑似量子驱动受损或未供电，请检查飞船状态！")
        else:
            self._qt_nav_stalled_since = None
            if (snapshot.get("quantum_spool_pct") or 0) > 1.0 or cur_mode != "navigation":
                self._qt_fault_warned = False
        if cur_mode and self._prev_master_mode and cur_mode != self._prev_master_mode:
            if cur_mode == "navigation":
                emit("MODE_NAV", "已切换至导航模式，量子驱动正在预热，等待航线锁定。", indicator=False)
            elif cur_mode == "scm" and self._prev_master_mode == "navigation":
                emit("MODE_SCM", "已切回战斗模式，护盾正在重新充能。", indicator=False)
        if cur_mode:
            self._prev_master_mode = cur_mode

        cur_qt = snapshot.get("quantum_state")
        in_qt_tracking = (
            cur_mode == "navigation"
            or cur_qt in ("aligning", "traveling", "cooldown")
        )
        if not in_qt_tracking:
            self._qt_ready_announced_for = None
            self._qt_active_dest = ""
            self._qt_eta_announced = False
            self._qt_soon_announced = False
            self._qt_short_jump = False
            if cur_qt:
                self._prev_qt_state = cur_qt
        else:
            def _fmt_eta(sec: float) -> str:
                total = max(1, int(round(sec)))
                mins, rem = divmod(total, 60)
                if mins and rem:
                    return f"{mins}分{rem}秒"
                if mins:
                    return f"{mins}分钟"
                return f"{rem}秒"

            def _fmt_dist(dist_m: float | None) -> str:
                if dist_m is None or dist_m <= 0:
                    return ""
                km = dist_m / 1000.0
                if km >= 1_000_000:
                    return f"{km / 1_000_000:.1f}百万公里"
                if km >= 10_000:
                    return f"{km / 10_000:.1f}万公里"
                if km >= 1:
                    return f"{int(round(km))}公里"
                return f"{int(round(dist_m))}米"

            ship_key = (snapshot.get("ship_name") or "__default__").strip()
            qt_fuel_now = (snapshot.get("fuel") or {}).get("quantum_pct")
            qt_drive_ov = str(cfg.get("quantum_drive") or "auto").strip().lower()

            def _estimate_qt_jump(dist_m: float | None, eta_s: float | None) -> tuple[float | None, str]:
                """Return (estimated_eta_s, fuel_estimation_phrase) using UI override -> learned burn -> Erkul DB."""
                from .quantum_db import estimate_jump

                db_est = estimate_jump(ship_key, dist_m, eta_s, override_drive=qt_drive_ov)
                eff_eta = eta_s if (eta_s is not None and eta_s > 0) else (db_est["est_eta_s"] if db_est else None)
                if qt_fuel_now is None:
                    return eff_eta, ""
                est_cost = None
                if qt_drive_ov != "auto" and db_est:
                    est_cost = db_est["cost_pct"]
                else:
                    burn_info = self._ship_qt_burn.get(ship_key)
                    if burn_info:
                        pct_per_m, pct_per_s = burn_info
                        if dist_m and dist_m > 0 and pct_per_m:
                            est_cost = dist_m * pct_per_m
                        elif eff_eta and eff_eta > 0 and pct_per_s:
                            est_cost = eff_eta * pct_per_s
                    if est_cost is None and db_est:
                        est_cost = db_est["cost_pct"]
                if est_cost is not None and est_cost >= 0.5:
                    cost_i = max(1, int(round(est_cost)))
                    rem_i = max(0, int(round(qt_fuel_now - est_cost)))
                    if qt_fuel_now < est_cost:
                        return eff_eta, f"，预计消耗约{cost_i}%量子燃料，警告当前燃料剩余{int(round(qt_fuel_now))}%可能不足"
                    if est_cost >= 5.0 and (qt_fuel_now - est_cost) < est_cost:
                        return eff_eta, f"，预计消耗约{cost_i}%量子燃料，抵达后剩余约{rem_i}%，指挥官，如果您要返程的话燃料不足，建议在目的地补油"
                    return eff_eta, f"，预计消耗约{cost_i}%量子燃料，抵达后剩余约{rem_i}%"
                return eff_eta, f"，当前量子燃料剩余{int(round(qt_fuel_now))}%"

            def _emit_qt(code: str, msg: str) -> None:
                if not cfg.get("enable_quantum_alerts", True):
                    return
                # Short hops can occur back-to-back within a few seconds; use a tight 1.2s debounce instead of 8s cooldown.
                if now - self._last.get(code, -math.inf) >= 1.2:
                    self._last[code] = now
                    messages.append(msg)

            qt_dest = (snapshot.get("quantum_destination") or "").strip()
            if qt_dest:
                self._qt_active_dest = qt_dest
            spool = snapshot.get("quantum_spool_pct")
            cal = snapshot.get("quantum_cal_pct")
            eta = snapshot.get("quantum_eta_s")
            dist = snapshot.get("quantum_dist_m")

            if cur_qt in ("aligning", "idle") and spool is not None and cal is not None and spool >= 99 and cal >= 99:
                target_key = qt_dest or "__unnamed__"
                if self._qt_ready_announced_for != target_key:
                    self._qt_ready_announced_for = target_key
                    est_dist = dist
                    approx = False
                    if (est_dist is None or est_dist <= 0) and qt_dest:
                        from .quantum_db import estimate_starmap_distance_m
                        origin_loc = (snapshot.get("location_path") or snapshot.get("location_name") or "").strip()
                        est_dist = estimate_starmap_distance_m(origin_loc, qt_dest)
                        approx = est_dist is not None
                    eff_eta, f_str = _estimate_qt_jump(est_dist, eta)
                    extra = []
                    d_str = _fmt_dist(est_dist)
                    if d_str:
                        extra.append(f"{'估算距离约' if approx else '距离'}{d_str}")
                    if eff_eta is not None and eff_eta > 0:
                        extra.append(f"预计{_fmt_eta(eff_eta)}")
                    if extra or f_str:
                        head = f"跃迁已锁定，目的地 {qt_dest}" if qt_dest else "跃迁已锁定"
                        mid = ("，" + "，".join(extra)) if extra else ""
                        _emit_qt("QT_READY", f"{head}{mid}{f_str}。")
                    elif qt_dest:
                        _emit_qt("QT_READY", f"已锁定 {qt_dest}，校准完成。")
                    else:
                        _emit_qt("QT_READY", "量子校准完成。")
            elif cur_qt not in ("aligning", "idle", "traveling") or (cal is not None and cal < 90):
                self._qt_ready_announced_for = None

            if cur_qt == "traveling":
                dest_label = qt_dest or self._qt_active_dest
                is_short = (
                    (eta is not None and 0 < eta <= 15)
                    or (dist is not None and 0 < dist <= 500_000)
                )
                if self._prev_qt_state != "traveling":
                    self._qt_short_jump = is_short
                    self._qt_eta_announced = bool(eta is not None and eta > 0)
                    self._qt_soon_announced = bool(is_short)
                    self._qt_overtime_warned = False
                    self._qt_jump_start = {
                        "t": now, "fuel": qt_fuel_now, "dist": dist, "ship": ship_key,
                    }
                    if is_short:
                        _emit_qt("QT_JUMP", f"跃迁至 {dest_label}。" if dest_label else "短距跃迁启动。")
                    else:
                        eff_eta, fuel_txt = _estimate_qt_jump(dist, eta)
                        dest_txt = f"，目的地 {dest_label}" if dest_label else ""
                        d_str = _fmt_dist(dist)
                        dist_txt = f"，距离{d_str}" if d_str else ""
                        eta_txt = f"，预计{_fmt_eta(eff_eta)}后抵达" if (eff_eta is not None and eff_eta > 0) else ""
                        _emit_qt("QT_JUMP", f"量子跃迁已启动{dest_txt}{dist_txt}{eta_txt}{fuel_txt}。")
                elif not self._qt_eta_announced and eta is not None and eta > 0:
                    self._qt_eta_announced = True
                    if self._qt_jump_start is not None and self._qt_jump_start.get("dist") is None and dist:
                        self._qt_jump_start["dist"] = dist
                    if eta <= 15:
                        self._qt_short_jump = True
                        self._qt_soon_announced = True
                    else:
                        eff_eta, fuel_txt = _estimate_qt_jump(dist, eta)
                        dest_txt = f" {dest_label}" if dest_label else "目标空域"
                        d_str = _fmt_dist(dist)
                        dist_txt = f"，距离{d_str}" if d_str else ""
                        _emit_qt("QT_ETA", f"预计{_fmt_eta(eff_eta or eta)}后抵达{dest_txt}{dist_txt}{fuel_txt}。")
                elif not self._qt_short_jump and not self._qt_soon_announced and eta is not None and 2 <= eta <= 10:
                    self._qt_soon_announced = True
                    dest_txt = f" {dest_label}" if dest_label else "目标空域"
                    _emit_qt("QT_SOON", f"即将脱离量子跃迁，预计{int(round(eta))}秒后抵达{dest_txt}。")
                # Contract time-limit vs Quantum ETA feasibility warning
                c_rem_qt = (snapshot.get("contract") or {}).get("remaining_s") if isinstance(snapshot.get("contract"), dict) else None
                if not self._qt_overtime_warned and eta is not None and c_rem_qt is not None and c_rem_qt > 0 and eta > c_rem_qt:
                    self._qt_overtime_warned = True
                    emit("QT_CONTRACT_OVERTIME", "注意，预计跃迁抵达时间将超出当前任务剩余时限！", indicator=False)
            elif self._prev_qt_state == "traveling" and cur_qt in ("cooldown", "idle", "off"):
                # Learn actual quantum fuel burn rate for this ship from the completed jump
                if self._qt_jump_start and qt_fuel_now is not None and self._qt_jump_start.get("fuel") is not None:
                    used = self._qt_jump_start["fuel"] - qt_fuel_now
                    dur = now - self._qt_jump_start["t"]
                    d0 = self._qt_jump_start.get("dist")
                    if used > 0.2 and dur >= 3.0:
                        pct_per_m = (used / d0) if (d0 and d0 > 100_000) else None
                        pct_per_s = used / dur
                        self._ship_qt_burn[self._qt_jump_start["ship"]] = (pct_per_m, pct_per_s)
                self._qt_jump_start = None
                arrived = self._qt_active_dest or (snapshot.get("location_name") or "").strip()
                if self._qt_short_jump:
                    _emit_qt("QT_ARRIVED", f"已抵达 {arrived}。" if arrived else "跃迁抵达。")
                else:
                    rem_f = f"，量子燃料剩余{int(round(qt_fuel_now))}%" if qt_fuel_now is not None else ""
                    if arrived:
                        _emit_qt("QT_ARRIVED", f"已脱离量子跃迁，抵达 {arrived}{rem_f}。")
                    else:
                        _emit_qt("QT_ARRIVED", f"已脱离量子跃迁，抵达目标空域{rem_f}。")
                self._qt_active_dest = ""
                self._qt_eta_announced = False
                self._qt_soon_announced = False
                self._qt_short_jump = False
            if cur_qt:
                self._prev_qt_state = cur_qt

        if cfg.get("enable_countermeasure_alerts", True):
            ship_name = snapshot.get("ship_name") or ""
            is_live = snapshot.get("mode") == "live"
            cur_pilot = snapshot.get("pilot")
            cur_power = snapshot.get("powerplants_on")
            if is_live:
                just_seated = snapshot.get("entered_seat") is True or (
                    cur_pilot is True and self._cm_prev_pilot is not True
                )
                just_powered = cur_power is True and self._cm_prev_power is False
                ship_changed = bool(ship_name) and ship_name != self._cm_prev_ship
                if just_seated or just_powered or ship_changed:
                    self._cm_settle_until = max(self._cm_settle_until, now + 2.5)
                    self._prev_cm.clear()
                    self._cm_zero_since.clear()
                    if cur_pilot is True or snapshot.get("entered_seat") is True:
                        self._weapon_brief_pending = True
                        emit("WEAPON_SELF_CHECK_START", "飞船系统正在自检中，请稍候。", indicator=False)
                        if ship_name:
                            try:
                                from .ship_specs import prefetch_ship_spec_async
                                prefetch_ship_spec_async(ship_name)
                            except Exception:
                                pass
                if cur_pilot is False:
                    self._weapon_brief_pending = False
                if cur_pilot is not None:
                    self._cm_prev_pilot = cur_pilot
                if cur_power is not None:
                    self._cm_prev_power = cur_power
                if ship_name:
                    self._cm_prev_ship = ship_name

            settling = is_live and now < self._cm_settle_until
            restocked = False
            for key, label in (("flares", "诱饵弹"), ("noise", "噪声干扰弹")):
                count = snapshot.get("countermeasures", {}).get(key)
                prev_count = self._prev_cm.get(key)
                if settling:
                    if count is not None and count > 0:
                        self._prev_cm[key] = count
                        self._cm_zero_since.pop(key, None)
                    continue
                if is_live and prev_count is None and count == 0:
                    # Wait 2.0s before reporting 0 on first sight in case telemetry is still initializing (0 -> 5).
                    first_zero = self._cm_zero_since.setdefault(key, now)
                    if (now - first_zero) < 2.0:
                        continue
                elif count is not None and count > 0:
                    self._cm_zero_since.pop(key, None)
                if is_live and count is not None and prev_count is not None and count > prev_count:
                    restocked = True
                if low(count, "countermeasure_low_count", 5):
                    # On a real/named ship with non-zero stock on first sight (e.g. L-22 full 5 noise),
                    # record baseline silently and only alert when stock actually drops.
                    initial_stock = prev_count is None and bool(ship_name) and count > 0
                    if not initial_stock:
                        code = key.upper() + "_LOW"
                        if code not in self.warnings:
                            self.warnings.append(code)
                        if prev_count is None or count < prev_count:
                            emit(code, f"{label}剩余{count}发。")
                if count is not None:
                    self._prev_cm[key] = count
            if restocked:
                emit("SERVICE_RESTOCK", "反制弹药补给完成。", indicator=False)
            # Professional ship damage, weapon-group & countermeasures self-check once power/seat telemetry settles.
            if is_live and self._weapon_brief_pending and not settling and cur_pilot is True:
                wp = snapshot.get("weapons") or {}
                total_w = int(wp.get("total") or 0)
                ready_w = int(wp.get("ready") or 0)
                preset_raw = (wp.get("preset") or "").strip()
                hull_now = snapshot.get("hull_health_pct")
                crit_lights = [w for w in self.warnings if w.endswith("_CRITICAL")]
                if total_w > 0 or preset_raw or (hull_now is not None and hull_now < 95.0) or crit_lights:
                    self._weapon_brief_pending = False
                    ship_id_key = (snapshot.get("ship_name") or "__default__").strip()
                    prev_max_w = self._ship_max_weapons.get(ship_id_key, 0)
                    if total_w > prev_max_w:
                        self._ship_max_weapons[ship_id_key] = total_w
                        prev_max_w = total_w
                    stock_w = 0
                    try:
                        from .ship_specs import get_cached_ship_spec
                        spec = get_cached_ship_spec(ship_id_key)
                        if spec and isinstance(spec.get("pilot_weapons"), int):
                            stock_w = int(spec["pilot_weapons"])
                    except Exception:
                        pass
                    expected_w = max(prev_max_w, stock_w)
                    weapons_missing = expected_w > total_w > 0
                    severely_damaged = (hull_now is not None and hull_now <= 30.0) or bool(crit_lights)
                    lightly_damaged = (hull_now is not None and hull_now < 95.0) or weapons_missing

                    preset_map = {
                        "all weapons": "全部武器",
                        "guns": "主炮组",
                        "missiles": "导弹组",
                        "mining": "采矿组",
                        "salvage": "打捞组",
                    }
                    preset_zh = preset_map.get(preset_raw.lower(), preset_raw) if preset_raw else ""
                    parts = []
                    if severely_damaged:
                        parts.append("自检完成，警告，飞船发现严重损伤")
                    elif lightly_damaged:
                        parts.append("自检完成，注意，飞船发现机体损伤")
                    else:
                        parts.append(f"自检完成，当前武器组{preset_zh or '默认武器组'}")

                    if hull_now is not None and hull_now < 95.0:
                        parts.append(f"船体完整度仅剩{max(0, int(round(hull_now)))}%")
                    if crit_lights:
                        crit_names = [LIGHTS.get(c.removesuffix("_CRITICAL"), c) + "危急" for c in crit_lights[:3]]
                        parts.append("、".join(crit_names))

                    if total_w > 0:
                        if weapons_missing:
                            parts.append(f"原厂标配{expected_w}门武器当前仅存{total_w}门，{ready_w}门可用")
                        elif severely_damaged or lightly_damaged:
                            parts.append(f"当前检测到{total_w}门武器可用，请核对武器是否缺失")
                        elif ready_w >= total_w:
                            parts.append(f"共{total_w}门武器全部就绪")
                        elif ready_w > 0:
                            parts.append(f"共{total_w}门武器，{ready_w}门就绪")
                        else:
                            parts.append(f"共{total_w}门武器，当前未就绪")

                    cm_now = snapshot.get("countermeasures") or {}
                    flares_n = cm_now.get("flares")
                    noise_n = cm_now.get("noise")
                    if flares_n is not None and noise_n is not None:
                        parts.append(f"诱饵弹{int(flares_n)}发，噪声干扰弹{int(noise_n)}发")
                    elif flares_n is not None:
                        parts.append(f"诱饵弹{int(flares_n)}发")
                    elif noise_n is not None:
                        parts.append(f"噪声干扰弹{int(noise_n)}发")

                    if severely_damaged:
                        parts.append("请立即检查飞船并返航维修")
                    elif lightly_damaged:
                        parts.append("建议检查飞船并及时维修")
                    emit("WEAPON_SELF_CHECK", "，".join(parts) + "。", indicator=False)
        return messages


def _sapi_voice(rate, volume):
    from comtypes.client import CreateObject

    voice = CreateObject("SAPI.SpVoice", dynamic=True)
    voices = voice.GetVoices()
    for i in range(voices.Count):
        item = voices.Item(i)
        languages = item.GetAttribute("Language").split(";")
        if any(int(lang, 16) & 0x3FF == 4 for lang in languages if lang.strip()):
            voice.Voice = item
            break
    else:
        raise RuntimeError("No Chinese SAPI voice")
    voice.Rate = max(-10, min(10, round((rate - 180) / 20)))
    voice.Volume = round(volume * 100)
    return voice


DEFAULT_EDGE_VOICE = "zh-CN-XiaoyiNeural"

_ROMAN_MAP = {
    "I": "1", "II": "2", "III": "3", "IV": "4", "V": "5",
    "VI": "6", "VII": "7", "VIII": "8", "IX": "9", "X": "10",
}
_ROMAN_SUFFIX_RE = re.compile(
    r"(?<=[A-Za-z0-9\u4e00-\u9fff])\s+(X|IX|VIII|VII|VI|IV|V|III|II|I)(?=[a-d]?(?:$|[\s，。！？、,.;:：()（）]))"
)


_CN_DIGIT_CHARS = "零一二三四五六七八九"
# Multi-digit numbers attached to letters (player handles & ship models like XIAOHEI1202LINCON, M80, L-22, 600i)
# excluding measurement units (m, km, s, g, hz, fps, kpa, ms, c)
_MODEL_DIGITS_AFTER_LETTER = re.compile(r"(?<=[A-Za-z])(-?)(\d{2,})(?![0-9.])")
_MODEL_DIGITS_BEFORE_LETTER = re.compile(r"(?<![0-9.])(\d{2,})(?=[A-Za-z](?!(?:m|km|s|g|hz|fps|kpa|ms|c)\b))", re.I)


def _digits_to_spoken(digits: str) -> str:
    return "".join(_CN_DIGIT_CHARS[int(c)] for c in digits if c.isdigit())


def _normalize_tts_text(text: str) -> str:
    """Convert trailing Roman numerals and read letter-bound ID/ship model digits digit-by-digit."""
    if not text:
        return text
    out = re.sub(
        r"\bMk\.?\s*(X|IX|VIII|VII|VI|IV|V|III|II|I)\b",
        lambda m: f"马克{_ROMAN_MAP[m.group(1)]}",
        text,
    )
    out = _ROMAN_SUFFIX_RE.sub(lambda m: f" {_ROMAN_MAP[m.group(1)]}", out)
    # Read player IDs & ship model codes digit-by-digit (e.g. XIAOHEI1202LINCON -> 一二零二, M80 -> 八零, L-22 -> 二二)
    out = _MODEL_DIGITS_AFTER_LETTER.sub(lambda m: (" " if m.group(1) else "") + _digits_to_spoken(m.group(2)), out)
    out = _MODEL_DIGITS_BEFORE_LETTER.sub(lambda m: _digits_to_spoken(m.group(1)), out)
    return out


def _mci_send(cmd: str) -> int:
    winmm = ctypes.windll.winmm
    buf = ctypes.create_unicode_buffer(256)
    return int(winmm.mciSendStringW(cmd, buf, len(buf), 0))


def _play_mp3_windows(path: Path, volume: float, closed: threading.Event, interrupt: threading.Event | None = None) -> None:
    alias = f"vc_{threading.get_ident()}_{int(time.monotonic() * 1000) % 100000}"
    quoted = str(path.resolve()).replace('"', "")
    if _mci_send(f'open "{quoted}" type mpegvideo alias {alias}') != 0:
        raise OSError("MCI open failed")
    try:
        vol_val = max(0, min(1000, int(round(volume * 1000))))
        _mci_send(f"setaudio {alias} volume to {vol_val}")
        if _mci_send(f"play {alias}") != 0:
            raise OSError("MCI play failed")
        buf = ctypes.create_unicode_buffer(64)
        winmm = ctypes.windll.winmm
        deadline = time.monotonic() + 30.0
        while not closed.is_set() and time.monotonic() < deadline:
            if interrupt is not None and interrupt.is_set():
                break
            if winmm.mciSendStringW(f"status {alias} mode", buf, len(buf), 0) != 0:
                break
            if buf.value.strip().lower() != "playing":
                break
            time.sleep(0.04)
    finally:
        _mci_send(f"stop {alias}")
        _mci_send(f"close {alias}")


def _edge_rate_str(rate: float) -> str:
    pct = max(-40, min(60, int(round((rate - 190.0) / 1.9))))
    return f"{pct:+d}%"


def _synthesize_edge_mp3(text: str, voice: str, rate: float, cache_dir: Path) -> Path:
    import edge_tts

    rate_str = _edge_rate_str(rate)
    key = hashlib.sha256(f"{voice}|{rate_str}|{text}".encode("utf-8")).hexdigest()[:20]
    cache_dir.mkdir(parents=True, exist_ok=True)
    out_path = cache_dir / f"{key}.mp3"
    if out_path.is_file() and out_path.stat().st_size > 256:
        return out_path
    tmp_path = cache_dir / f"{key}.tmp.mp3"

    async def _gen() -> None:
        comm = edge_tts.Communicate(text=text, voice=voice, rate=rate_str)
        await comm.save(str(tmp_path))

    asyncio.run(_gen())
    if not tmp_path.is_file() or tmp_path.stat().st_size <= 256:
        raise OSError("Edge TTS produced empty audio")
    tmp_path.replace(out_path)
    return out_path


def _apply_voice_fx(mp3_path: Path, fx_mode: str) -> Path:
    """Apply lightweight cinematic sci-fi AI / MOSS / Jarvis / Friday / radio DSP filter to cached MP3 -> WAV."""
    mode = (fx_mode or "none").strip().lower()
    if mode == "titan_v2":
        try:
            from .titan import apply_titan
            return apply_titan(mp3_path)
        except Exception:
            return mp3_path
    if mode not in ("holo_ai", "moss", "jarvis", "friday", "radio"):
        return mp3_path
    out_wav = mp3_path.with_name(f"{mp3_path.stem}.{mode}.wav")
    if out_wav.is_file() and out_wav.stat().st_size > 512:
        return out_wav
    try:
        import av
        import numpy as np

        container = av.open(str(mp3_path))
        try:
            stream = container.streams.audio[0]
            sr = int(stream.codec_context.rate or 24000)
            chunks = [frame.to_ndarray() for frame in container.decode(audio=0)]
        finally:
            container.close()
        if not chunks:
            return mp3_path
        arr = np.concatenate(chunks, axis=-1).astype(np.float32)
        mono = arr.mean(axis=0) if arr.ndim > 1 else arr
        if mono.size < 64:
            return mp3_path

        # Pad tail for spatial reverb decay
        pad = int(sr * (0.20 if mode in ("holo_ai", "moss", "jarvis") else 0.08))
        sig = np.concatenate([mono, np.zeros(pad, dtype=np.float32)])
        freqs = np.fft.rfftfreq(sig.size, d=1.0 / sr)
        spec = np.fft.rfft(sig)

        if mode == "moss":
            # Wandering Earth MOSS: cold, crisp station-PA EQ + subtle 7ms metallic comb + micro-electronic sheen
            eq = np.ones_like(freqs, dtype=np.float32)
            eq *= np.clip((freqs - 150.0) / 140.0, 0.12, 1.0)
            eq *= 1.0 + 0.42 * np.exp(-0.5 * ((freqs - 2900.0) / 1100.0) ** 2)
            eq *= np.where(freqs > 7200.0, np.exp(-((freqs - 7200.0) / 2200.0) ** 2), 1.0)
            y = np.fft.irfft(spec * eq, n=sig.size).astype(np.float32)
            # Subtle cold AI micro-modulation (6% depth at 42Hz — clear articulation, distinct supercomputer feel)
            t_sig = np.arange(y.size, dtype=np.float32) / sr
            y = y * (1.0 - 0.06 + 0.06 * np.sin(2 * np.pi * 42.0 * t_sig))
            out = y.copy()
            for ms, gain in ((7.0, 0.14), (16.0, 0.08), (29.0, 0.14), (59.0, 0.09), (96.0, 0.045)):
                d = int(sr * ms / 1000.0)
                if d < out.size:
                    out[d:] += y[:-d] * gain
            out = np.tanh(out * 1.18) / 1.18
            chime_n = int(sr * 0.048)
            t = np.arange(chime_n, dtype=np.float32) / sr
            env = np.exp(-t * 55.0) * np.minimum(1.0, t / 0.003)
            chime = (0.055 * np.sin(2 * np.pi * 880.0 * t) + 0.02 * np.sin(2 * np.pi * 1320.0 * t)) * env
            out = np.concatenate([chime, np.zeros(int(sr * 0.028), dtype=np.float32), out])
        elif mode == "friday":
            # F.R.I.D.A.Y. tactical helmet-comms AI: tight focused presence + crisp micro-reflection + sharp ping
            eq = np.ones_like(freqs, dtype=np.float32)
            eq *= np.clip((freqs - 210.0) / 130.0, 0.08, 1.0)
            eq *= 1.0 + 0.40 * np.exp(-0.5 * ((freqs - 3100.0) / 1200.0) ** 2)
            eq *= np.where(freqs > 6200.0, np.exp(-((freqs - 6200.0) / 1800.0) ** 2), 1.0)
            y = np.fft.irfft(spec * eq, n=sig.size).astype(np.float32)
            out = y.copy()
            for ms, gain in ((9.0, 0.12), (19.0, 0.07), (33.0, 0.035)):
                d = int(sr * ms / 1000.0)
                if d < out.size:
                    out[d:] += y[:-d] * gain
            out = np.tanh(out * 1.35) * 0.84
            chime_n = int(sr * 0.036)
            t = np.arange(chime_n, dtype=np.float32) / sr
            env = np.exp(-t * 75.0) * np.minimum(1.0, t / 0.003)
            chime = (0.05 * np.sin(2 * np.pi * 1560.0 * t) + 0.025 * np.sin(2 * np.pi * 2340.0 * t)) * env
            out = np.concatenate([chime, np.zeros(int(sr * 0.02), dtype=np.float32), out])
        elif mode in ("holo_ai", "jarvis"):
            # J.A.R.V.I.S. / Holo-AI: warm magnetic low-mid + silky presence + holographic suite reverb
            eq = np.ones_like(freqs, dtype=np.float32)
            eq *= np.clip((freqs - 95.0) / 105.0, 0.18, 1.0)
            eq *= 1.0 + 0.36 * np.exp(-0.5 * ((freqs - 3200.0) / 1350.0) ** 2)
            eq *= np.where(freqs > 8200.0, np.exp(-((freqs - 8200.0) / 2600.0) ** 2), 1.0)
            y = np.fft.irfft(spec * eq, n=sig.size).astype(np.float32)
            out = y.copy()
            for ms, gain in ((11.0, 0.10), (24.0, 0.15), (47.0, 0.09), (78.0, 0.05), (116.0, 0.025)):
                d = int(sr * ms / 1000.0)
                if d < out.size:
                    out[d:] += y[:-d] * gain
            out = np.tanh(out * 1.12) / 1.12
            chime_n = int(sr * 0.044)
            t = np.arange(chime_n, dtype=np.float32) / sr
            env = np.exp(-t * 62.0) * np.minimum(1.0, t / 0.004)
            chime = (0.048 * np.sin(2 * np.pi * 1180.0 * t) + 0.032 * np.sin(2 * np.pi * 1760.0 * t)) * env
            out = np.concatenate([chime, np.zeros(int(sr * 0.024), dtype=np.float32), out])
        else:
            # Tactical comms radio bandpass (340Hz - 3400Hz) + compression + subtle static
            eq = np.clip((freqs - 260.0) / 120.0, 0.0, 1.0) * np.clip((3700.0 - freqs) / 450.0, 0.0, 1.0)
            eq *= 1.0 + 0.45 * np.exp(-0.5 * ((freqs - 1800.0) / 700.0) ** 2)
            y = np.fft.irfft(spec * eq, n=sig.size).astype(np.float32)
            out = np.tanh(y * 2.1) * 0.68
            rng = np.random.default_rng(42)
            out += rng.normal(0.0, 0.0045, size=out.size).astype(np.float32)
            click_n = int(sr * 0.03)
            t = np.arange(click_n, dtype=np.float32) / sr
            click = 0.06 * np.sin(2 * np.pi * 950.0 * t) * np.exp(-t * 90.0)
            out = np.concatenate([click, out])

        peak = float(np.max(np.abs(out)))
        if peak > 0.94:
            out = out * (0.94 / peak)
        pcm = np.clip(out * 32767.0, -32768, 32767).astype(np.int16)
        tmp_wav = out_wav.with_suffix(".tmp.wav")
        with wave.open(str(tmp_wav), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(pcm.tobytes())
        tmp_wav.replace(out_wav)
        return out_wav
    except Exception:
        return mp3_path


class SpeechQueue:
    """Lazy, bounded, priority-aware speech queue.

    Priority levels (lower number speaks first):
    - 0: Urgent alerts (interrupt current lower-priority speech, never clear normal queue)
    - 1: Time-sensitive callouts (e.g. landing altitude, AI reply)
    - 2: Normal notifications (FIFO, long TTL, read sequentially until all finished)
    """

    def __init__(self, config=None, on_error=None):
        cfg = config or {}
        self.muted = bool(cfg.get("mute")) or sys.platform != "win32"
        self.rate = _float(cfg.get("voice_rate"), 190)
        self.volume = max(0, min(1, _float(cfg.get("voice_volume"), .9)))
        self.engine = str(cfg.get("engine") or cfg.get("offline_engine") or "edge_tts").strip().lower()
        self.voice_name = str(cfg.get("voice_name") or DEFAULT_EDGE_VOICE).strip() or DEFAULT_EDGE_VOICE
        self.voice_fx = str(cfg.get("voice_fx") or "titan_v2").strip().lower()
        app_root = (
            Path(sys.executable).resolve().parent
            if getattr(sys, "frozen", False)
            else Path(__file__).resolve().parent.parent
        )
        self._app_root = app_root
        self._cache_dir = app_root / "tts_cache"
        self._error = on_error
        self._maxsize = 12
        self._items: list[tuple[int, int, float, str]] = []
        self._seq = 0
        self._current_priority: int | None = None
        self._current_text: str = ""
        self._closed = threading.Event()
        self._interrupt = threading.Event()
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._thread = None
        self._softvoice = None
        self._beichen = None
        self._prewarm_thread = None
        if self.engine in ("soft_v2", "beichen_1978_v2") and not self.muted:
            def _is_speech_busy():
                with self._lock:
                    return bool(self._items) or self._current_priority is not None

            if self.engine == "soft_v2":
                from .softvoice import SoftVoiceWorker, prewarm_critical_phrases
                self._softvoice = SoftVoiceWorker()
                try:
                    self._softvoice.warmup(app_root)
                except OSError:
                    pass
                self._prewarm_thread = threading.Thread(
                    target=prewarm_critical_phrases,
                    args=(self._softvoice, self._cache_dir, self.rate, self._closed, _is_speech_busy),
                    daemon=True,
                    name="SoftVoicePrewarm",
                )
                self._prewarm_thread.start()
            else:
                from .beichen import BeichenWorker, prewarm_critical_phrases as prewarm_beichen
                self._beichen = BeichenWorker()
                try:
                    self._beichen.warmup(app_root)
                except OSError:
                    pass
                self._prewarm_thread = threading.Thread(
                    target=prewarm_beichen,
                    args=(self._beichen, self._cache_dir, self.rate, self._closed, _is_speech_busy),
                    daemon=True,
                    name="BeichenPrewarm",
                )
                self._prewarm_thread.start()

    def say(
        self,
        text,
        *,
        ttl=120.0,
        priority=2,
        replace_queued=False,
        replace_same_priority=False,
        drop_keywords=None,
        interrupt_if_matching=None,
        interrupt_current=False,
        interrupt_lower_only=False,
    ):
        with self._lock:
            if self.muted or self._closed.is_set() or not text:
                return False
            clean_text = str(text)[:300]
            if not self._thread:
                self._thread = threading.Thread(target=self._worker, daemon=True, name="VerseTTS")
                self._thread.start()
            now = time.monotonic()
            if replace_queued:
                self._items.clear()
            else:
                changed = False
                if replace_same_priority:
                    self._items = [item for item in self._items if item[0] != priority]
                    changed = True
                if drop_keywords:
                    self._items = [
                        item for item in self._items
                        if not any(kw in item[3] for kw in drop_keywords)
                    ]
                    changed = True
                if changed:
                    heapq.heapify(self._items)
            # Avoid queuing identical duplicate urgent alerts back-to-back
            if priority == 0 and any(item[3] == clean_text and item[2] >= now for item in self._items):
                return True
            # Prune any expired items before checking capacity
            if len(self._items) >= self._maxsize:
                self._items = [item for item in self._items if item[2] >= now]
                heapq.heapify(self._items)
            if len(self._items) >= self._maxsize and priority > 0:
                return False
            can_cut = (
                (self._current_priority is not None and self._current_priority > priority)
                if interrupt_lower_only
                else (self._current_priority is None or self._current_priority >= priority)
            )
            should_interrupt = (interrupt_current and can_cut) or (
                bool(interrupt_if_matching)
                and self._current_priority is not None
                and self._current_priority >= priority
                and any(kw in self._current_text for kw in interrupt_if_matching)
            )
            if should_interrupt:
                self._interrupt.set()
            self._seq += 1
            heapq.heappush(self._items, (int(priority), self._seq, now + max(0.1, float(ttl)), clean_text))
            self._cond.notify()
            return True

    def _pop_next(self):
        with self._lock:
            while not self._closed.is_set():
                now = time.monotonic()
                while self._items and self._items[0][2] < now:
                    heapq.heappop(self._items)
                if self._items:
                    prio, _seq, _deadline, text = heapq.heappop(self._items)
                    self._current_priority = prio
                    self._current_text = text
                    return prio, text
                self._current_priority = None
                self._current_text = ""
                self._cond.wait(timeout=.15)
            self._current_priority = None
            self._current_text = ""
            return None

    def _worker(self):
        try:
            self._speak()
        except Exception:
            self.muted = True
            if self._error and not self._closed.is_set():
                self._error("中文语音或音频设备不可用，已切换为文字提示。")

    def _speak_sapi_once(self, text: str, state: dict) -> None:
        if "voice" not in state:
            ctypes.oledll.ole32.CoInitialize(None)
            state["com"] = True
            state["voice"] = _sapi_voice(self.rate, self.volume)
        voice = state["voice"]
        # Async plain text. Never interpret user/model content as SAPI XML.
        voice.Speak(text, 1 | 16)
        until = time.monotonic() + 30
        while not voice.WaitUntilDone(40):
            if self._closed.is_set() or self._interrupt.is_set() or time.monotonic() > until:
                voice.Speak("", 3)
                break

    def _speak(self):
        sapi_state: dict = {}
        try:
            while not self._closed.is_set():
                item = self._pop_next()
                if item is None:
                    break
                _prio, text = item
                spoken = _normalize_tts_text(text)
                self._interrupt.clear()
                if self.engine == "custom_voice":
                    try:
                        from .custom_voices import synthesize_custom_voice
                        path = synthesize_custom_voice(
                            self._app_root, self.voice_name, self._cache_dir, spoken, int(self.rate),
                        )
                        if path is not None and not self._interrupt.is_set() and not self._closed.is_set():
                            _play_mp3_windows(path, self.volume, self._closed, self._interrupt)
                        continue
                    except Exception:
                        if self._error:
                            self._error("自定义音色合成失败，已切换为系统语音。")
                if self.engine == "beichen_1978_v2" and self._beichen is not None:
                    try:
                        # Beichen 1978 V2 already includes V2 de-oscillation; never apply secondary titan/radio/reverb FX.
                        path = self._beichen.synthesize(
                            self._cache_dir, spoken, self.rate, self._closed, self._interrupt)
                        if path is not None and not self._interrupt.is_set() and not self._closed.is_set():
                            _play_mp3_windows(path, self.volume, self._closed, self._interrupt)
                        continue
                    except Exception:
                        if self._error:
                            self._error("北辰 1978 V2 合成失败，已切换为系统语音。")
                if self.engine == "soft_v2":
                    try:
                        path = self._softvoice.synthesize(
                            self._cache_dir, spoken, self.rate, self._closed, self._interrupt)
                        if path is not None and not self._interrupt.is_set() and not self._closed.is_set():
                            _play_mp3_windows(path, self.volume, self._closed, self._interrupt)
                        continue
                    except Exception:
                        if self._error:
                            self._error("低电音 V2 合成失败，已切换为系统语音。")
                if self.engine == "edge_tts":
                    try:
                        mp3_path = _synthesize_edge_mp3(spoken, self.voice_name, self.rate, self._cache_dir)
                        audio_path = _apply_voice_fx(mp3_path, self.voice_fx)
                        _play_mp3_windows(audio_path, self.volume, self._closed, self._interrupt)
                        continue
                    except Exception:
                        # Automatic fallback to offline SAPI5 when network is unavailable.
                        pass
                self._speak_sapi_once(spoken, sapi_state)
        finally:
            with self._lock:
                self._current_priority = None
            if "com" in sapi_state:
                try:
                    ctypes.oledll.ole32.CoUninitialize()
                except Exception:
                    pass

    def clear_queue(self):
        with self._lock:
            self._items.clear()
            self._interrupt.set()
            self._cond.notify_all()

    def close(self):
        with self._lock:
            self._closed.set()
            self._cond.notify_all()
            thread = self._thread
        if self._softvoice is not None:
            self._softvoice.close()
        if self._beichen is not None:
            self._beichen.close()
        if thread and thread is not threading.current_thread():
            thread.join(timeout=.5)
