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
        heights = self.cfg.get("landing_callouts_m", [100, 50, 30, 20, 10, 5, 2])
        self.heights = sorted({_float(h, 0) for h in heights if _float(h, 0) > 0})
        self._last = {}
        self._altitude = None
        self._shield_charging = False
        self._prev_weakest_shield = None
        self._prev_pilot = None
        self._prev_ship_name = None
        self._prev_lights = set()
        self._prev_cm = {}
        self._last_health_reported = None
        self._prev_master_mode = None
        self._prev_qt_state = None
        self._qt_ready_announced_for = None
        self._qt_active_dest = ""
        self._qt_eta_announced = False
        self._qt_soon_announced = False
        self._qt_short_jump = False
        self._prev_gear = None
        self._prev_lights_on = None
        self._prev_nv = None
        self._prev_vtol = None
        self._prev_engines = None
        self._prev_powerplants = None
        self._prev_landed = None
        self._prev_hull_health = None
        self._hull_stage_reported = 100
        self._prev_h2 = None
        self._prev_qt_fuel = None
        self._last_damage_at = -math.inf
        self._high_g_since = None
        self._online_announced = False
        self._online_first_seen = None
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

        def emit(code, message, *, indicator=True):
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
                ship = (snap.get("ship_name") or "").strip()
                if ship and ship not in ("未知", "Unknown", "N/A"):
                    parts.append(f"当前载具{ship}")
            env = snap.get("environment") or {}
            temp = env.get("temperature_c")
            grav = env.get("gravity_g")
            breathable = env.get("breathable")
            rad = env.get("radiation")
            if temp is not None:
                t_int = int(round(temp))
                parts.append(f"室外零下{abs(t_int)}度" if t_int < 0 else f"室外{t_int}度")
            if grav is not None:
                parts.append(f"重力{grav:g}G")
            if breathable is True:
                parts.append("大气可呼吸")
            elif breathable is False:
                parts.append("不可直接呼吸，请保持头盔密闭")
            if rad is not None and rad > 0.1:
                parts.append("注意检测到环境辐射")
            return parts

        # Online greeting & environment briefing on live connection (wait up to 1.5s for initial location/env)
        if snapshot.get("connected") is False:
            self._online_announced = False
            self._online_first_seen = None
        elif snapshot.get("connected") is True and snapshot.get("mode") == "live" and not self._online_announced:
            if self._online_first_seen is None:
                self._online_first_seen = now
            env_parts = _env_parts(snapshot, include_ship=True)
            if env_parts or (now - self._online_first_seen) >= 1.5:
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
                emit("HULL_DESTROYED", "警告，飞船严重损毁，动力已失效！")
            elif hull_hp <= 30.0 and self._hull_stage_reported > 30:
                self._hull_stage_reported = 30
                emit("HULL_CRITICAL", f"警告，船体严重受损，完整度剩余{hp_int}%！")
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

        # GPWS Ground Proximity / Unstoppable Dive Warning (Pythagorean slant + stopping distance)
        if cfg.get("enable_landing_callouts", True) and snapshot.get("is_landed") is not True:
            risk = snapshot.get("impact_risk")
            tti = snapshot.get("tti_seconds")
            lead_s = _float(cfg.get("gpws_lead_seconds"), 4.0)
            if risk == "pull_up" or (tti is not None and tti <= lead_s and (snapshot.get("vertical_speed_mps") or 0) <= -15.0):
                self._last["PULL_UP"] = min(self._last.get("PULL_UP", -math.inf), now - max(0, self.cooldown - 2.5))
                tti_txt = f"预计{max(1, int(round(tti)))}秒撞地！" if tti is not None else ""
                emit("PULL_UP", f"警告，下降过快，立即拉起！{tti_txt}")
            elif risk == "caution" or (tti is not None and tti <= lead_s + 2.5 and (snapshot.get("vertical_speed_mps") or 0) <= -15.0):
                emit("SINK_RATE", "下降速率偏高，注意减速拉平。")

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

        engines_off = snapshot.get("engines_powered") is False or snapshot.get("powerplants_on") is False
        manual_power_off = engines_off and not in_combat_damage
        if cfg.get("enable_fuel_alerts", True) and not engines_off:
            fuel = snapshot.get("fuel", {})
            h2 = fuel.get("hydrogen_pct")
            qt_f = fuel.get("quantum_pct")
            if snapshot.get("mode") == "live":
                if h2 is not None and self._prev_h2 is not None and 1.0 < self._prev_h2 < 92.0 and h2 >= 99.0:
                    emit("SERVICE_H2", "氢燃料已加满。", indicator=False)
                if qt_f is not None and self._prev_qt_fuel is not None and 1.0 < self._prev_qt_fuel < 92.0 and qt_f >= 99.0:
                    emit("SERVICE_QT", "量子燃料已加满。", indicator=False)
            if h2 is not None and h2 > 1.0:
                self._prev_h2 = h2
            if qt_f is not None and qt_f > 1.0:
                self._prev_qt_fuel = qt_f
            if low(h2, "hydrogen_fuel_low_pct", 25):
                emit("HYDROGEN_LOW", "氢燃料不足。")
            if low(qt_f, "quantum_fuel_low_pct", 20):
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
            else:
                is_neg = force is not None and force < 0
                if suit_mode == "flight_suit":
                    g_pre, g_high, hold_s = (5.0, 6.5, 2.0) if is_neg else (8.0, 10.5, 2.8)
                elif suit_mode == "combat_armor":
                    g_pre, g_high, hold_s = (4.0, 5.5, 1.5) if is_neg else (6.5, 8.5, 2.0)
                else:
                    if is_neg:
                        g_pre, g_high, hold_s = 4.5, 6.0, 1.8
                    else:
                        g_pre = _float(cfg.get("g_force_prewarn"), 7.5)
                        g_high = _float(cfg.get("g_force_high"), 9.5)
                        hold_s = 2.4
                if force is not None and abs(force) >= g_pre:
                    if self._high_g_since is None:
                        self._high_g_since = now
                    sustained = (now - self._high_g_since) >= hold_s
                    if abs(force) >= g_high or sustained:
                        if is_neg:
                            emit("G_FORCE_HIGH", "负过载警告，注意红视，立即松杆！")
                        else:
                            emit("G_FORCE_HIGH", "高过载警告，注意黑视，立即松杆！")
                elif force is not None and abs(force) < g_pre - 0.5:
                    self._high_g_since = None
            hr = vitals.get("heart_rate")
            if hr is not None and (0 < hr < 40 or hr > 160):
                emit("HEART_RATE_ABNORMAL", "心率异常。")
            hunger = vitals.get("hunger_pct")
            if hunger is not None and hunger <= 20:
                emit("HUNGER_LOW", f"驾驶员饥饿度偏低，剩余{int(round(hunger))}%，请注意进食。", indicator=False)
            thirst = vitals.get("thirst_pct")
            if thirst is not None and thirst <= 20:
                emit("THIRST_LOW", f"驾驶员水分偏低，剩余{int(round(thirst))}%，请注意补水。", indicator=False)
            btemp = vitals.get("body_temp_c")
            if btemp is not None:
                if btemp >= 40.5:
                    emit("BODY_TEMP_HIGH", f"警告，核心体温过高，{btemp:.1f}度，注意降温。")
                elif 10.0 < btemp <= 34.5:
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
            safe_landing_approach = (
                gear_down
                and (spd is None or spd < prox_spd_th)
                and (vsi is None or vsi > -prox_vsi_th)
            )
            is_climbing = (
                (vsi > 0.5) if vsi is not None
                else (alt is not None and previous is not None and alt > previous + 0.3)
            )
            raw_lights = set(snapshot.get("warnings", []))
            if is_landed:
                self.warnings = [
                    w for w in self.warnings
                    if w not in ("WPN", "PROX", "PROX_CRITICAL")
                ]
            elif is_climbing or safe_landing_approach:
                # Climbing out of hangar OR slow controlled landing with gear down: suppress proximity false alarms.
                self.warnings = [
                    w for w in self.warnings
                    if w not in ("PROX", "PROX_CRITICAL")
                ]
            if manual_power_off:
                # Engines or powerplant manually turned off (not combat damage) -> suppress THR/PWR/COOL/QDRV/RADR/SHLD false alarms.
                self.warnings = [
                    w for w in self.warnings
                    if w.removesuffix("_CRITICAL") not in ("THR", "PWR", "COOL", "QDRV", "RADR", "SHLD")
                ]
            # Minor WPN indicator (state=3/4) is common when weapons are stowed/locked/low-power; only alert on WPN_CRITICAL.
            self.warnings = [w for w in self.warnings if w != "WPN"]
            active_lights = {w for w in self.warnings if w in raw_lights}
            for code in list(self.warnings):
                if code not in raw_lights:
                    continue
                base = code.removesuffix("_CRITICAL")
                is_urgent_repeat = base in ("HIT", "MISL") or (base == "PROX" and not is_landed)
                # Steady non-urgent annunciators announce once on appearance instead of looping every cooldown.
                if not is_urgent_repeat and code in self._prev_lights:
                    continue
                name = LIGHTS.get(base, "仪表")
                severity = "严重" if code.endswith("_CRITICAL") else ""
                msg = f"{severity}碰撞预警，注意规避！" if base == "PROX" else f"{name}{severity}告警。"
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
            if ship_broken:
                if cur_eng is False and self._prev_engines is True:
                    emit("ENG_DAMAGED", "引擎受损失效！")
            else:
                _announce_toggle("engines", cur_eng, self._prev_engines, "引擎已上线，推力系统待命。", "引擎已关闭。")
            if cur_eng is not None:
                self._prev_engines = cur_eng

            cur_pwr = snapshot.get("powerplants_on")
            if ship_broken:
                if cur_pwr is False and self._prev_powerplants is True:
                    emit("PWR_DAMAGED", "主电源受损失效！")
            else:
                _announce_toggle("power", cur_pwr, self._prev_powerplants, "主电源已上线。", "主电源已关闭。")
            if cur_pwr is not None:
                self._prev_powerplants = cur_pwr

            cur_landed = snapshot.get("is_landed")
            if cur_landed is not None and self._prev_landed is not None and cur_landed != self._prev_landed:
                if cur_landed:
                    emit("STATE_LANDED", "已安全着陆。", indicator=False)
                else:
                    if (snapshot.get("doors") or {}).get("open") is True:
                        emit("STATE_TAKEOFF", "已离地升空，注意飞船舱门尚未关闭！", indicator=False)
                    else:
                        emit("STATE_TAKEOFF", "已离地升空。", indicator=False)
            if cur_landed is not None:
                self._prev_landed = cur_landed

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
            if snapshot.get("actor_respawned") is True:
                emit("ACTOR_RESPAWNED", "生命体征已恢复，欢迎重新上线。", indicator=False)

            # Exiting seat (hold Y): announce outside location & planetary environment (never on boarding)
            if snapshot.get("left_seat") is True:
                parts = ["已离开驾驶座", *_env_parts(snapshot, include_ship=False)]
                emit("STATE_LEAVE_SEAT", "，".join(parts) + "。", indicator=False)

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

            def _emit_qt(code: str, msg: str) -> None:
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
                    if qt_dest:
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
                    if is_short:
                        _emit_qt("QT_JUMP", f"跃迁至 {dest_label}。" if dest_label else "短距跃迁启动。")
                    else:
                        dest_txt = f"，目的地 {dest_label}" if dest_label else ""
                        eta_txt = f"，预计{_fmt_eta(eta)}后抵达" if (eta is not None and eta > 0) else ""
                        _emit_qt("QT_JUMP", f"量子跃迁已启动{dest_txt}{eta_txt}。")
                elif not self._qt_eta_announced and eta is not None and eta > 0:
                    self._qt_eta_announced = True
                    if eta <= 15:
                        self._qt_short_jump = True
                        self._qt_soon_announced = True
                    else:
                        dest_txt = f" {dest_label}" if dest_label else "目标空域"
                        _emit_qt("QT_ETA", f"预计{_fmt_eta(eta)}后抵达{dest_txt}。")
                elif not self._qt_short_jump and not self._qt_soon_announced and eta is not None and 2 <= eta <= 10:
                    self._qt_soon_announced = True
                    dest_txt = f" {dest_label}" if dest_label else "目标空域"
                    _emit_qt("QT_SOON", f"即将脱离量子跃迁，预计{int(round(eta))}秒后抵达{dest_txt}。")
            elif self._prev_qt_state == "traveling" and cur_qt in ("cooldown", "idle", "off"):
                arrived = self._qt_active_dest or (snapshot.get("location_name") or "").strip()
                if self._qt_short_jump:
                    _emit_qt("QT_ARRIVED", f"已抵达 {arrived}。" if arrived else "跃迁抵达。")
                else:
                    if arrived:
                        _emit_qt("QT_ARRIVED", f"已脱离量子跃迁，抵达 {arrived}。")
                    else:
                        _emit_qt("QT_ARRIVED", "已脱离量子跃迁，抵达目标空域。")
                self._qt_active_dest = ""
                self._qt_eta_announced = False
                self._qt_soon_announced = False
                self._qt_short_jump = False
            if cur_qt:
                self._prev_qt_state = cur_qt

        if cfg.get("enable_countermeasure_alerts", True):
            ship_name = snapshot.get("ship_name") or ""
            restocked = False
            for key, label in (("flares", "诱饵弹"), ("noise", "噪声干扰弹")):
                count = snapshot.get("countermeasures", {}).get(key)
                prev_count = self._prev_cm.get(key)
                if snapshot.get("mode") == "live" and count is not None and prev_count is not None and count > prev_count:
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


def _normalize_tts_text(text: str) -> str:
    """Convert trailing Roman numerals (e.g. Nyx I, Nyx II, Pyro IV, Mk II) so TTS speaks numbers naturally."""
    if not text:
        return text
    out = re.sub(
        r"\bMk\.?\s*(X|IX|VIII|VII|VI|IV|V|III|II|I)\b",
        lambda m: f"马克{_ROMAN_MAP[m.group(1)]}",
        text,
    )
    out = _ROMAN_SUFFIX_RE.sub(lambda m: f" {_ROMAN_MAP[m.group(1)]}", out)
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
        app_root = (
            Path(sys.executable).resolve().parent
            if getattr(sys, "frozen", False)
            else Path(__file__).resolve().parent.parent
        )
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
    ):
        with self._lock:
            if self.muted or self._closed.is_set() or not text:
                return False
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
            # Prune any expired items before checking capacity
            if len(self._items) >= self._maxsize:
                self._items = [item for item in self._items if item[2] >= now]
                heapq.heapify(self._items)
            if len(self._items) >= self._maxsize and priority > 0:
                return False
            should_interrupt = (
                interrupt_current and (self._current_priority is None or self._current_priority >= priority)
            ) or (
                bool(interrupt_if_matching)
                and self._current_priority is not None
                and self._current_priority >= priority
                and any(kw in self._current_text for kw in interrupt_if_matching)
            )
            if should_interrupt:
                self._interrupt.set()
            self._seq += 1
            heapq.heappush(self._items, (int(priority), self._seq, now + max(0.1, float(ttl)), str(text)[:300]))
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
                if self.engine == "edge_tts":
                    try:
                        mp3_path = _synthesize_edge_mp3(spoken, self.voice_name, self.rate, self._cache_dir)
                        _play_mp3_windows(mp3_path, self.volume, self._closed, self._interrupt)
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

    def close(self):
        with self._lock:
            self._closed.set()
            self._cond.notify_all()
            thread = self._thread
        if thread and thread is not threading.current_thread():
            thread.join(timeout=.5)
