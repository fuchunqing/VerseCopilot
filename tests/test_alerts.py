import threading
import unittest
from unittest.mock import patch

from core.fast_alerts import FastAlerts, SpeechQueue, _normalize_tts_text
from core.telemetry import empty_state


class AlertTests(unittest.TestCase):
    def test_landing_descent_and_go_around(self):
        alerts = FastAlerts({"cooldown_seconds": 10})
        def at(h, t):
            return alerts.evaluate({"landing_gear_down": True, "altitude_m": h}, now=t)
        self.assertFalse(at(110, 0))
        for i, height in enumerate([100, 50, 30, 20, 10, 5, 2]):
            self.assertEqual(at(height, i + 1), [f"高度{height}米。"])
        self.assertFalse(at(2, 8))
        self.assertFalse(at(12, 9))
        self.assertFalse(at(1, 10))
        self.assertFalse(at(55, 19))
        self.assertEqual(at(4, 20), ["高度5米。"])

    def test_without_gear_only_low_altitude(self):
        alerts = FastAlerts({"landing_callouts_m": [200, 50]})
        for alt in [220, 199, None, 60]:
            self.assertFalse(alerts.evaluate({"altitude_m": alt}))
        self.assertTrue(alerts.evaluate({"altitude_m": 49}))

    def test_separate_cooldown_and_escalation(self):
        alerts = FastAlerts({"cooldown_seconds": 8})
        state = {"shields": {"front": 34, "avg": 81}}
        self.assertEqual(len(alerts.evaluate(state, now=0)), 1)
        self.assertFalse(alerts.evaluate(state, now=7.99))
        self.assertIn("SHIELD_LOW", alerts.warnings)
        self.assertEqual(len(alerts.evaluate(state, now=8)), 1)
        state["shields"]["front"] = 15
        self.assertIn("失效", alerts.evaluate(state, now=8.1)[0])
        self.assertEqual(alerts.warnings, ["SHIELD_CRITICAL"])

    def test_all_indicators_no_actuation(self):
        state = {"fuel": {"hydrogen_pct": 25, "quantum_pct": 19},
                 "vitals": {"health_pct": 20, "oxygen_pct": 80, "heart_rate": 170, "g_force": -7},
                 "countermeasures": {"flares": 0, "noise": 5}, "warnings": ["MISL_CRITICAL"]}
        alerts = FastAlerts({"enable_heart_rate_alerts": True})
        with patch("core.actions.ActionController.trigger") as trigger:
            self.assertEqual(len(alerts.evaluate(state, now=100)), 9)
            self.assertFalse(alerts.evaluate(state, now=101))
            trigger.assert_not_called()
        self.assertCountEqual(alerts.warnings, [
            "HYDROGEN_LOW", "QUANTUM_LOW", "HEALTH_LOW", "OXYGEN_LOW", "HEART_RATE_ABNORMAL",
            "G_FORCE_HIGH", "FLARES_LOW", "NOISE_LOW", "MISL_CRITICAL"])
        self.assertEqual(state["warnings"], ["MISL_CRITICAL"])
        self.assertFalse(alerts.evaluate(empty_state()))

    def test_disabled_rules_and_custom_threshold(self):
        cfg = dict.fromkeys(("enable_landing_callouts", "enable_shield_alerts",
                            "enable_fuel_alerts", "enable_vitals_alerts",
                            "enable_warning_lights", "enable_countermeasure_alerts"), False)
        alerts = FastAlerts(cfg)
        alerts.evaluate({"altitude_m": 110})
        self.assertFalse(alerts.evaluate({"altitude_m": 50, "shields": {"avg": 2},
                                          "fuel": {"hydrogen_pct": 1}, "vitals": {"g_force": 11},
                                          "warnings": ["PWR"], "countermeasures": {"noise": 1}}))
        self.assertTrue(FastAlerts({"shield_low_pct": 75}).evaluate({"shields": {"avg": 70}}))

    def test_boarding_shield_ramp_up_suppressed_until_armed(self):
        alerts = FastAlerts({"cooldown_seconds": 8, "shield_low_pct": 35, "shield_critical_pct": 15})
        # Just boarded ship: shields ramp up from 0% -> 5% -> 20% -> 35% -> 50%
        self.assertEqual(alerts.evaluate({
            "entered_seat": True, "pilot": True, "ship_name": "RSI Zeus",
            "master_mode": "scm", "master_mode_spooled": True, "shields_powered": True,
            "shields": {"front": 0, "avg": 0}, "warnings": ["SHLD"],
        }, now=0), [])
        for idx, pct in enumerate((5, 20, 35), start=1):
            self.assertEqual(alerts.evaluate({
                "pilot": True, "ship_name": "RSI Zeus",
                "master_mode": "scm", "master_mode_spooled": True, "shields_powered": True,
                "shields": {"front": pct, "avg": pct}, "warnings": ["SHLD"],
            }, now=idx), [])
        # Charged above threshold -> armed
        self.assertEqual(alerts.evaluate({
            "pilot": True, "ship_name": "RSI Zeus",
            "master_mode": "scm", "master_mode_spooled": True, "shields_powered": True,
            "shields": {"front": 50, "avg": 50},
        }, now=4), [])
        # Now a real combat drop triggers alert
        msgs = alerts.evaluate({
            "pilot": True, "ship_name": "RSI Zeus",
            "master_mode": "scm", "master_mode_spooled": True, "shields_powered": True,
            "shields": {"front": 30, "avg": 30},
        }, now=5)
        self.assertEqual(msgs, ["护盾偏低。"])

    def test_nav_and_quantum_suppress_shield_and_rearm_after_scm_recharge(self):
        alerts = FastAlerts({"cooldown_seconds": 8, "shield_low_pct": 35, "shield_critical_pct": 15})
        # Armed in SCM
        self.assertEqual(alerts.evaluate({
            "pilot": True, "master_mode": "scm", "master_mode_spooled": True,
            "quantum_state": "off", "shields_powered": True, "shields": {"avg": 100},
        }, now=0), [])
        # Switch to NAV / Quantum -> shields drop to 0%, SHLD/QDRV suppressed; friendly NAV notice only
        self.assertEqual(alerts.evaluate({
            "pilot": True, "master_mode": "navigation", "master_mode_spooled": True,
            "quantum_state": "aligning", "shields_powered": False,
            "shields": {"front": 0, "avg": 0}, "warnings": ["SHLD", "QDRV"],
        }, now=1), ["已切换至导航模式，量子驱动正在预热，等待航线锁定。"])
        self.assertEqual(alerts.warnings, [])
        # Switch back to SCM (spooling then recharging 0 -> 20 -> 45) -> friendly SCM notice, no shield alerts
        self.assertEqual(alerts.evaluate({
            "pilot": True, "master_mode": "scm", "master_mode_spooled": False,
            "quantum_state": "off", "shields_powered": True, "shields": {"front": 0, "avg": 0},
        }, now=2), ["已切回战斗模式，护盾正在重新充能。"])
        self.assertEqual(alerts.evaluate({
            "pilot": True, "master_mode": "scm", "master_mode_spooled": True,
            "quantum_state": "off", "shields_powered": True, "shields": {"front": 20, "avg": 20},
        }, now=3), [])
        self.assertEqual(alerts.evaluate({
            "pilot": True, "master_mode": "scm", "master_mode_spooled": True,
            "quantum_state": "off", "shields_powered": True, "shields": {"front": 45, "avg": 45},
        }, now=4), [])
        # Real drop after recharge -> alerts
        msgs = alerts.evaluate({
            "pilot": True, "master_mode": "scm", "master_mode_spooled": True,
            "quantum_state": "off", "shields_powered": True, "shields": {"front": 10, "avg": 10},
        }, now=5)
        self.assertEqual(msgs, ["警告，护盾濒临失效。"])

    def test_hit_during_recharge_still_alerts(self):
        alerts = FastAlerts({"cooldown_seconds": 8, "shield_low_pct": 35, "shield_critical_pct": 15})
        alerts.evaluate({
            "entered_seat": True, "pilot": True, "master_mode": "scm",
            "master_mode_spooled": True, "shields_powered": True, "shields": {"front": 25},
        }, now=0)
        # Taking fire while charging (shield drops 25 -> 12) must alert immediately
        msgs = alerts.evaluate({
            "pilot": True, "master_mode": "scm", "master_mode_spooled": True,
            "shields_powered": True, "shields": {"front": 12}, "warnings": ["HIT"],
        }, now=1)
        self.assertIn("警告，护盾濒临失效。", msgs)

    def test_landed_wpn_and_constant_countermeasures_do_not_loop(self):
        alerts = FastAlerts({"cooldown_seconds": 8, "countermeasure_low_count": 5})
        # Landed ship with WPN light and constant 5 noise: WPN suppressed on pad, noise announces once (not every 8s)
        snap = {
            "is_landed": True, "pilot": True, "master_mode": "scm",
            "master_mode_spooled": True, "shields_powered": True,
            "shields": {"avg": 100}, "countermeasures": {"flares": 48, "noise": 5},
            "warnings": ["WPN"],
        }
        first = alerts.evaluate(snap, now=0)
        self.assertEqual(first, ["噪声干扰弹剩余5发。"])
        # Even after cooldown passes, constant count does NOT repeat
        self.assertEqual(alerts.evaluate(snap, now=20), [])
        # When player actually expends one noise (5 -> 4), it alerts once
        snap2 = dict(snap, countermeasures={"flares": 48, "noise": 4})
        self.assertEqual(alerts.evaluate(snap2, now=30), ["噪声干扰弹剩余4发。"])
        self.assertEqual(alerts.evaluate(snap2, now=50), [])

    def test_health_urgent_drop_bypasses_cooldown(self):
        alerts = FastAlerts({"cooldown_seconds": 8, "health_low_pct": 50, "urgent_health_interrupt": True})
        m1 = alerts.evaluate({"vitals": {"health_pct": 45}}, now=0)
        self.assertEqual(m1, ["驾驶员生命值偏低，剩余45%。"])
        # 1 second later (within 8s cooldown), health drops 45 -> 30 (>=10% drop) -> alerts immediately!
        m2 = alerts.evaluate({"vitals": {"health_pct": 30}}, now=1)
        self.assertEqual(m2, ["驾驶员生命值偏低，剩余30%。"])
        # 0.5 seconds later, drops into critical <=25% -> alerts immediately with warning!
        m3 = alerts.evaluate({"vitals": {"health_pct": 20}}, now=1.5)
        self.assertEqual(m3, ["警告，生命值剩余20%！"])

    def test_manual_b_nav_and_quantum_destination_announcements(self):
        alerts = FastAlerts({"cooldown_seconds": 8})
        self.assertEqual(alerts.evaluate({"master_mode": "scm", "quantum_state": "off"}, now=0), [])
        # Player manually presses B -> enters NAV mode
        m_nav = alerts.evaluate({"master_mode": "navigation", "quantum_state": "idle"}, now=1)
        self.assertEqual(m_nav, ["已切换至导航模式，量子驱动正在预热，等待航线锁定。"])
        # Aligning & spool/cal reach 100% on Port Tressler
        m_ready = alerts.evaluate({
            "master_mode": "navigation", "quantum_state": "aligning",
            "quantum_destination": "Port Tressler", "quantum_spool_pct": 100, "quantum_cal_pct": 100,
        }, now=3)
        self.assertEqual(m_ready, ["已锁定 Port Tressler，校准完成。"])
        # Start traveling with ETA (long jump: also triggers 10s arrival notice)
        m_jump = alerts.evaluate({
            "master_mode": "navigation", "quantum_state": "traveling",
            "quantum_destination": "Port Tressler", "quantum_eta_s": 85.0,
        }, now=5)
        self.assertEqual(m_jump, ["量子跃迁已启动，目的地 Port Tressler，预计1分25秒后抵达。"])
        m_soon = alerts.evaluate({
            "master_mode": "navigation", "quantum_state": "traveling",
            "quantum_destination": "Port Tressler", "quantum_eta_s": 9.0,
        }, now=81)
        self.assertEqual(m_soon, ["即将脱离量子跃迁，预计9秒后抵达 Port Tressler。"])
        # Exit jump -> remembers destination name even after game clears destination field
        m_arr = alerts.evaluate({"master_mode": "navigation", "quantum_state": "cooldown"}, now=90)
        self.assertEqual(m_arr, ["已脱离量子跃迁，抵达 Port Tressler。"])

    def test_short_quantum_hops_use_concise_callouts_and_back_to_back(self):
        alerts = FastAlerts({"cooldown_seconds": 8})
        alerts.evaluate({"master_mode": "navigation", "quantum_state": "idle"}, now=0)
        # First short hop (OM-1, 6s)
        m_j1 = alerts.evaluate({
            "master_mode": "navigation", "quantum_state": "traveling",
            "quantum_destination": "OM-1", "quantum_eta_s": 6.0, "quantum_dist_m": 120000,
        }, now=1)
        self.assertEqual(m_j1, ["跃迁至 OM-1。"])
        # No 10s countdown spam during short hop
        self.assertEqual(alerts.evaluate({
            "master_mode": "navigation", "quantum_state": "traveling",
            "quantum_destination": "OM-1", "quantum_eta_s": 3.0, "quantum_dist_m": 50000,
        }, now=4), [])
        # Arrived at OM-1 (concise)
        m_a1 = alerts.evaluate({
            "master_mode": "navigation", "quantum_state": "cooldown", "location_name": "OM-1",
        }, now=7)
        self.assertEqual(m_a1, ["已抵达 OM-1。"])
        # Immediately jump to OM-2 just 2 seconds later (not swallowed by 8s cooldown)
        m_j2 = alerts.evaluate({
            "master_mode": "navigation", "quantum_state": "traveling",
            "quantum_destination": "OM-2", "quantum_eta_s": 5.0, "quantum_dist_m": 90000,
        }, now=9)
        self.assertEqual(m_j2, ["跃迁至 OM-2。"])
        # Switch back to SCM -> resets quantum tracking
        m_scm = alerts.evaluate({"master_mode": "scm", "quantum_state": "off"}, now=92)
        self.assertEqual(m_scm, ["已切回战斗模式，护盾正在重新充能。"])

    def test_gpws_pull_up_and_caution_alerts(self):
        alerts = FastAlerts({"cooldown_seconds": 8, "gpws_lead_seconds": 4.0})
        # Gentle landing -> safe, no pull up
        self.assertEqual(alerts.evaluate({
            "is_landed": False, "altitude_m": 25, "vertical_speed_mps": -3.0,
            "impact_risk": "safe", "tti_seconds": 8.3,
        }, now=0), [])
        # Gear down at capped -29 m/s descend rate with plenty of altitude -> no false SINK_RATE!
        self.assertEqual(alerts.evaluate({
            "is_landed": False, "landing_gear_down": True, "altitude_m": 150,
            "vertical_speed_mps": -29.0, "impact_risk": "caution", "tti_seconds": 5.2,
        }, now=0.0), [])
        self.assertEqual(alerts.evaluate({
            "is_landed": False, "landing_gear_down": True, "altitude_m": 135,
            "vertical_speed_mps": -29.0, "impact_risk": "caution", "tti_seconds": 4.7,
        }, now=0.8), [])
        # Brief 0.2s tap descent -> ignored by 0.6s debounce
        self.assertEqual(alerts.evaluate({
            "is_landed": False, "landing_gear_down": False, "altitude_m": 140,
            "vertical_speed_mps": -30.0, "impact_risk": "caution", "tti_seconds": 4.6,
        }, now=2.0), [])
        # Steep high-speed dive -> immediate PULL_UP warning
        msgs = alerts.evaluate({
            "is_landed": False, "altitude_m": 120, "vertical_speed_mps": -50.0,
            "impact_risk": "pull_up", "tti_seconds": 2.4,
        }, now=3.0)
        self.assertEqual(msgs, ["警告，下降过快，立即拉起！预计2秒撞地！"])
        self.assertIn("PULL_UP", alerts.warnings)
        # EGPWS Mode 4: Too Low, Gear! (descending below 70m with gear retracted)
        m_gear = alerts.evaluate({
            "mode": "live", "is_landed": False, "landing_gear_down": False,
            "altitude_m": 45, "vertical_speed_mps": -5.0, "impact_risk": "safe",
        }, now=12.0)
        self.assertIn("高度过低，请放下起落架！", m_gear)
        # EGPWS Mode 3: Don't Sink! (sinking shortly after takeoff)
        alerts2 = FastAlerts({"cooldown_seconds": 1})
        alerts2.evaluate({"mode": "live", "is_landed": True, "altitude_m": 1.0}, now=0.0)
        alerts2.evaluate({"mode": "live", "is_landed": False, "altitude_m": 25.0, "vertical_speed_mps": 8.0}, now=2.0)
        m_sink = alerts2.evaluate({"mode": "live", "is_landed": False, "altitude_m": 20.0, "vertical_speed_mps": -8.0}, now=5.0)
        self.assertIn("警告，不要下沉！", m_sink)

    def test_manual_keybind_gear_and_lights_announcements(self):
        alerts = FastAlerts({"cooldown_seconds": 1})
        # Initial live state: gear up, lights off -> silent
        self.assertEqual(alerts.evaluate({
            "mode": "live", "landing_gear_down": False, "lights_enabled": False,
            "vtol_deployed": False, "engines_powered": True,
        }, now=0), [])
        # Player manually presses N -> gear deployed -> announces!
        self.assertEqual(alerts.evaluate({
            "mode": "live", "landing_gear_down": True, "lights_enabled": False,
        }, now=2), ["起落架已部署，着陆姿态确认。"])
        # Player manually presses L -> lights on -> announces!
        self.assertEqual(alerts.evaluate({
            "mode": "live", "landing_gear_down": True, "lights_enabled": True,
        }, now=4), ["外部照明阵列已点亮。"])
        # Voice command already spoke -> suppressed for 3.5s, no double-speak
        alerts.suppress_state_announcement("gear", 3.5, now=5)
        self.assertEqual(alerts.evaluate({
            "mode": "live", "landing_gear_down": False, "lights_enabled": True,
        }, now=6), [])

    def test_climbing_takeoff_suppresses_prox_collision_warning(self):
        alerts = FastAlerts({"cooldown_seconds": 8})
        # Taking off / climbing upward out of hangar -> PROX_CRITICAL suppressed!
        self.assertEqual(alerts.evaluate({
            "is_landed": False, "altitude_m": 12, "vertical_speed_mps": 6.5,
            "warnings": ["PROX_CRITICAL"],
        }, now=0), [])
        # Descending toward obstacle (gear up) -> PROX_CRITICAL alerts!
        msgs = alerts.evaluate({
            "is_landed": False, "landing_gear_down": False, "altitude_m": 10,
            "speed_mps": 18.0, "vertical_speed_mps": -4.0,
            "warnings": ["PROX_CRITICAL"],
        }, now=2)
        self.assertIn("严重碰撞预警，注意规避！", msgs)
        # In a gentle descent, an actual critical warning still takes priority.
        self.assertEqual(alerts.evaluate({
            "is_landed": False, "landing_gear_down": True, "altitude_m": 8,
            "speed_mps": 8.0, "vertical_speed_mps": -3.5,
            "warnings": ["PROX", "PROX_CRITICAL"],
        }, now=12), ["严重碰撞预警，注意规避！"])
        # Gear down but dangerously fast descent (-13 m/s) -> PROX_CRITICAL still warns!
        msgs_fast = alerts.evaluate({
            "is_landed": False, "landing_gear_down": True, "altitude_m": 15,
            "speed_mps": 15.0, "vertical_speed_mps": -13.0,
            "warnings": ["PROX_CRITICAL"],
        }, now=22)
        self.assertIn("严重碰撞预警，注意规避！", msgs_fast)

    def test_final_approach_prox_keeps_indicator_and_escalates(self):
        alerts = FastAlerts({"cooldown_seconds": 8})
        st = dict(is_landed=False, landing_gear_down=True, altitude_m=20,
                  speed_mps=8, vertical_speed_mps=-3.5, warnings=["PROX"])
        self.assertIn("碰撞预警，注意规避！", alerts.evaluate(st, now=0))
        self.assertEqual(alerts.evaluate(st, now=9), [])
        self.assertIn("PROX", alerts.warnings)
        critical = dict(st, warnings=["PROX", "PROX_CRITICAL"])
        for t in (10, 19):
            self.assertEqual(alerts.evaluate(critical, now=t), ["严重碰撞预警，注意规避！"])
        alerts.evaluate(dict(st, warnings=[]), now=20)
        self.assertIn("碰撞预警，注意规避！", alerts.evaluate(st, now=21))

    def test_prox_resumes_outside_measured_final(self):
        st = dict(is_landed=False, landing_gear_down=True, altitude_m=15,
                  speed_mps=8, vertical_speed_mps=-3.5, warnings=["PROX"])
        for change in (dict(altitude_m=20.01), dict(altitude_m=150), dict(altitude_m=0),
                       dict(altitude_m=None), dict(speed_mps=None), dict(vertical_speed_mps=None),
                       dict(altitude_m=17, vertical_speed_mps=None), dict(speed_mps=float("nan")),
                       dict(vertical_speed_mps=0), dict(vertical_speed_mps=-10),
                       dict(speed_mps=25), dict(landing_gear_down=False),
                       dict(is_landed=None), dict(impact_risk="caution"), dict(impact_risk="pull_up")):
            with self.subTest(change=change):
                alerts = FastAlerts({"cooldown_seconds": 8})
                alerts.evaluate(st, now=0)
                self.assertEqual(alerts.evaluate(st, now=9), [])
                self.assertIn("碰撞预警，注意规避！", alerts.evaluate(dict(st, **change), now=10))

    def test_low_gear_down_dive_keeps_gpws_and_critical_prox(self):
        alerts = FastAlerts({"cooldown_seconds": 8})
        msgs = alerts.evaluate(dict(is_landed=False, landing_gear_down=True, altitude_m=15,
            speed_mps=30, vertical_speed_mps=-25, impact_risk="pull_up", tti_seconds=0.6,
            warnings=["PROX_CRITICAL"]), now=0)
        self.assertTrue(any("立即拉起" in m for m in msgs))
        self.assertIn("严重碰撞预警，注意规避！", msgs)

    def test_touchdown_and_liftoff_announcements(self):
        alerts = FastAlerts({"cooldown_seconds": 1})
        self.assertEqual(alerts.evaluate({"mode": "live", "is_landed": False, "altitude_m": 4}, now=0), [])
        # Touchdown -> announces 已安全着陆
        m_land = alerts.evaluate({"mode": "live", "is_landed": True, "altitude_m": 1.8}, now=2)
        self.assertEqual(m_land, ["已安全着陆。"])
        # Liftoff -> announces 已离地升空
        m_lift = alerts.evaluate({"mode": "live", "is_landed": False, "altitude_m": 3.5, "location_name": "Seraphim Station"}, now=10)
        self.assertEqual(m_lift, ["已离地升空。"])
        # First time sitting in cockpit at a station -> triggers preflight gear check once + welcome
        m_seat1 = alerts.evaluate({"mode": "live", "entered_seat": True, "location_name": "Seraphim Station"}, now=12)
        self.assertIn("请检查补给品，弹药、医疗枪、牵引枪和打捞装置已准备就绪。", m_seat1)
        self.assertIn("指挥官，检测到已登舰，飞船维生系统正在工作。", m_seat1)
        # Second time sitting in cockpit without dying -> gear check stays silent
        m_seat2 = alerts.evaluate({"mode": "live", "entered_seat": True, "location_name": "Seraphim Station"}, now=15)
        self.assertNotIn("请检查补给品，弹药、医疗枪、牵引枪和打捞装置已准备就绪。", m_seat2)
        # After death/respawn -> skips gear check at surface outpost, triggers once back at a station
        alerts.evaluate({"mode": "live", "actor_respawned": True, "location_name": "Shubin Mining Facility"}, now=17)
        m_outpost = alerts.evaluate({"mode": "live", "entered_seat": True, "location_name": "Shubin Mining Facility"}, now=18)
        self.assertNotIn("请检查补给品，弹药、医疗枪、牵引枪和打捞装置已准备就绪。", m_outpost)
        m_after_die = alerts.evaluate({"mode": "live", "entered_seat": True, "location_name": "Everus Harbor"}, now=22)
        self.assertIn("请检查补给品，弹药、医疗枪、牵引枪和打捞装置已准备就绪。", m_after_die)
        # Leaving seat (hold Y) announces location & outside environment; entering seat welcomes with cabin temp
        m_env = alerts.evaluate({
            "mode": "live", "left_seat": True, "location_name": "列夫斯基",
            "environment": {"temperature_c": -22.3, "gravity_g": 0.35, "breathable": False, "radiation": 0.0},
        }, now=20)
        self.assertEqual(m_env, ["已离开驾驶座，当前位于列夫斯基，室外零下22度，重力0.35G，不可直接呼吸，请保持头盔密闭。"])
        m_reboard = alerts.evaluate({
            "mode": "live", "entered_seat": True, "location_name": "列夫斯基",
            "environment": {"temperature_c": 21.0, "breathable": True},
        }, now=32)
        self.assertIn("指挥官，检测到已登舰，飞船维生系统正在工作，舱内21度。", m_reboard)

    def test_engines_off_suppresses_fuel_and_thruster_false_alerts(self):
        alerts = FastAlerts({"cooldown_seconds": 8})
        # Engines on -> normal
        self.assertEqual(alerts.evaluate({
            "mode": "live", "engines_powered": True, "powerplants_on": True,
            "fuel": {"hydrogen_pct": 95, "quantum_pct": 100},
        }, now=0), [])
        # Player turns off engines -> fuel reads 0% & THR_CRITICAL lights up -> only announces 引擎已关闭
        msgs = alerts.evaluate({
            "mode": "live", "engines_powered": False, "powerplants_on": True,
            "fuel": {"hydrogen_pct": 0, "quantum_pct": 0},
            "warnings": ["THR_CRITICAL", "PWR"],
        }, now=2)
        self.assertEqual(msgs, ["引擎已关闭。"])
        self.assertEqual(alerts.warnings, [])

    def test_combat_damage_power_loss_still_alerts(self):
        alerts = FastAlerts({"cooldown_seconds": 8})
        # Flying with full hull
        self.assertEqual(alerts.evaluate({
            "mode": "live", "engines_powered": True, "powerplants_on": True,
            "hull_health_pct": 100.0, "shields_powered": True, "shields": {"avg": 100},
        }, now=0), [])
        # Hit in combat -> hull drops & thruster/power fail -> MUST alert real damage!
        msgs = alerts.evaluate({
            "mode": "live", "engines_powered": False, "powerplants_on": False,
            "hull_health_pct": 72.0, "shields_powered": False, "shields": {"avg": 0},
            "warnings": ["HIT", "THR_CRITICAL", "PWR_CRITICAL"],
        }, now=2)
        self.assertTrue(any("推进器严重告警" in m for m in msgs))
        self.assertTrue(any("电源严重告警" in m for m in msgs))

    def test_sustained_high_g_blackout_and_redout_prewarning(self):
        alerts = FastAlerts({"cooldown_seconds": 5})
        # Brief 5.5G spike (<0.5s) -> silent; sustained 7.9G for 1.5s -> blackout warning!
        self.assertEqual(alerts.evaluate({"vitals": {"g_force": 5.5}}, now=0.0), [])
        self.assertEqual(alerts.evaluate({"vitals": {"g_force": 5.5}}, now=0.4), [])
        self.assertEqual(alerts.evaluate({"vitals": {"g_force": 7.9}}, now=1.5), ["高过载警告，注意黑视，立即松杆！"])
        # Release stick -> resets; instant negative -6.5G -> redout warning!
        self.assertEqual(alerts.evaluate({"vitals": {"g_force": 1.0}}, now=4.0), [])
        self.assertEqual(alerts.evaluate({"vitals": {"g_force": -6.5}}, now=10.0), ["负过载警告，注意红视，立即松杆！"])

    def test_suit_mode_g_thresholds_and_silent(self):
        # Flight suit tolerates 6.0G maneuvering without building G-LOC strain; accumulates at 8.5G
        fs = FastAlerts({"suit_mode": "flight_suit", "cooldown_seconds": 5})
        self.assertEqual(fs.evaluate({"vitals": {"g_force": 5.8}}, now=0.0), [])
        self.assertEqual(fs.evaluate({"vitals": {"g_force": 5.8}}, now=0.5), [])
        self.assertEqual(fs.evaluate({"vitals": {"g_force": 8.5}}, now=1.5), ["高过载警告，注意黑视，立即松杆！"])
        # Combat armor accumulates faster at 6.8G
        ca = FastAlerts({"suit_mode": "combat_armor", "cooldown_seconds": 5})
        self.assertEqual(ca.evaluate({"vitals": {"g_force": 6.8}}, now=0.0), [])
        self.assertEqual(ca.evaluate({"vitals": {"g_force": 6.8}}, now=0.3), [])
        self.assertEqual(ca.evaluate({"vitals": {"g_force": 6.8}}, now=1.2), ["高过载警告，注意黑视，立即松杆！"])
        # Silent G mode never nags
        sg = FastAlerts({"suit_mode": "silent_g", "cooldown_seconds": 5})
        self.assertEqual(sg.evaluate({"vitals": {"g_force": 12.0}}, now=0.0), [])

    def test_predictive_features_atmo_h2_eta_shield_breach_and_overtime(self):
        alerts = FastAlerts({"cooldown_seconds": 1})
        # 1. Atmospheric entry & exit
        self.assertEqual(alerts.evaluate({"mode": "live", "is_landed": False, "environment": {"atmo_density": 0.0}}, now=0), [])
        self.assertIn("正在进入星球大气层，空速正在下降。", alerts.evaluate({"mode": "live", "is_landed": False, "environment": {"atmo_density": 0.12}}, now=2))
        self.assertIn("已脱离大气层，进入太空环境。", alerts.evaluate({"mode": "live", "is_landed": False, "environment": {"atmo_density": 0.001}}, now=5))
        # Space station hangar airshield crossing (abrupt 1.0 <-> 0.0 or station location) uses artificial atmosphere phrasing
        st_alerts = FastAlerts({"cooldown_seconds": 1})
        st_alerts.evaluate({"mode": "live", "is_landed": False, "location_name": "Port Tressler", "environment": {"atmo_density": 1.0}}, now=0)
        self.assertIn("已脱离机库人工大气，进入真空太空。", st_alerts.evaluate({"mode": "live", "is_landed": False, "location_name": "Port Tressler", "environment": {"atmo_density": 0.0}}, now=2))
        self.assertIn("已进入人工加压环境，注意减速进库。", st_alerts.evaluate({"mode": "live", "is_landed": False, "location_name": "Port Tressler", "environment": {"atmo_density": 1.0}}, now=5))
        # 2. Hydrogen endurance ETA prediction (<3 min remaining)
        alerts.evaluate({"mode": "live", "is_landed": False, "engines_powered": True, "fuel": {"hydrogen_pct": 40.0}}, now=10)
        m_h2 = alerts.evaluate({"mode": "live", "is_landed": False, "engines_powered": True, "fuel": {"hydrogen_pct": 35.0}}, now=16)
        self.assertTrue(any("氢燃料预计还能飞行" in m for m in m_h2))
        # 3. Multi-face shield breach countdown & safe side recommendation
        alerts.evaluate({"mode": "live", "shields_powered": True, "shields": {"front": 40.0, "back": 100.0, "left": 100.0, "right": 100.0, "avg": 85.0}}, now=20)
        m_sh = alerts.evaluate({"mode": "live", "shields_powered": True, "shields": {"front": 25.0, "back": 100.0, "left": 100.0, "right": 100.0, "avg": 81.2}}, now=21.5)
        self.assertTrue(any("前盾预计" in m and "击穿" in m for m in m_sh))
        # 4. Quantum ETA vs contract overtime warning
        alerts.evaluate({"mode": "live", "master_mode": "navigation", "quantum_state": "idle"}, now=30)
        m_qt = alerts.evaluate({
            "mode": "live", "master_mode": "navigation", "quantum_state": "traveling",
            "quantum_destination": "MicroTech", "quantum_eta_s": 120.0,
            "contract": {"id": "c1", "title": "Urgent", "remaining_s": 90.0},
        }, now=31)
        self.assertIn("注意，预计跃迁抵达时间将超出当前任务剩余时限！", m_qt)
        # 5. Touchdown hazard pre-warning in unbreathable freezing environment
        alerts.evaluate({"mode": "live", "is_landed": False}, now=40)
        m_td = alerts.evaluate({
            "mode": "live", "is_landed": True,
            "environment": {"breathable": False, "temperature_c": -85.0, "radiation": 0.0},
        }, now=42)
        self.assertTrue(any("已安全着陆" in m and "出舱前请检查头盔" in m for m in m_td))
        # 6. Hunger & thirst endurance ETA calculation
        v_start = {"hunger_pct": 24.0, "thirst_pct": 22.0}
        alerts.evaluate({"mode": "live", "vitals": v_start}, now=100)
        v_later = {"hunger_pct": 22.0, "thirst_pct": 20.0}
        m_vit = alerts.evaluate({"mode": "live", "vitals": v_later}, now=160)
        self.assertIn("hunger_eta_s", v_later)
        self.assertIn("thirst_eta_s", v_later)
        self.assertTrue(any("预计还能坚持约11分钟" in m for m in m_vit))
        # 7. Quantum fuel burn learning & pre-jump lock estimation
        alerts.evaluate({"mode": "live", "ship_name": "L-22", "master_mode": "navigation", "quantum_state": "idle", "fuel": {"quantum_pct": 80.0}}, now=200)
        alerts.evaluate({
            "mode": "live", "ship_name": "L-22", "master_mode": "navigation", "quantum_state": "traveling",
            "quantum_destination": "Hurston", "quantum_eta_s": 60.0, "quantum_dist_m": 20_000_000_000,
            "fuel": {"quantum_pct": 80.0},
        }, now=202)
        alerts.evaluate({
            "mode": "live", "ship_name": "L-22", "master_mode": "navigation", "quantum_state": "cooldown",
            "location_name": "Hurston", "fuel": {"quantum_pct": 60.0},
        }, now=262)
        m_lock = alerts.evaluate({
            "mode": "live", "ship_name": "L-22", "master_mode": "navigation", "quantum_state": "aligning",
            "quantum_destination": "MicroTech", "quantum_spool_pct": 100, "quantum_cal_pct": 100,
            "quantum_eta_s": 60.0, "quantum_dist_m": 20_000_000_000, "fuel": {"quantum_pct": 60.0},
        }, now=270)
        self.assertTrue(any("跃迁已锁定，目的地 MicroTech" in m and "预计消耗约20%量子燃料" in m and "抵达后剩余约40%" in m for m in m_lock))
        # 8. Pre-jump star-map distance estimation when game hasn't emitted dist_m/eta_s yet
        alerts2 = FastAlerts({"cooldown_seconds": 1})
        m_pre = alerts2.evaluate({
            "mode": "live", "ship_name": "Kruger L-22 Alpha Wolf",
            "location_path": "Stanton · Crusader · Seraphim Station",
            "master_mode": "navigation", "quantum_state": "idle",
            "quantum_destination": "Hurston", "quantum_spool_pct": 100, "quantum_cal_pct": 100,
            "quantum_eta_s": None, "quantum_dist_m": None,
            "fuel": {"quantum_pct": 85.0},
        }, now=10)
        self.assertTrue(any("估算距离约" in m and "预计" in m and "预计消耗约" in m and "抵达后剩余约" in m for m in m_pre))
        # Cross-system jump exceeding tank -> warns insufficient fuel!
        m_insuff = alerts2.evaluate({
            "mode": "live", "ship_name": "Kruger L-22 Alpha Wolf",
            "location_path": "Stanton · Crusader · Seraphim Station",
            "master_mode": "navigation", "quantum_state": "idle",
            "quantum_destination": "MicroTech", "quantum_spool_pct": 100, "quantum_cal_pct": 100,
            "quantum_eta_s": None, "quantum_dist_m": None,
            "fuel": {"quantum_pct": 85.0},
        }, now=15)
        self.assertTrue(any("估算距离约" in m and "可能不足" in m for m in m_insuff))

    def test_repair_refuel_and_restock_announcements(self):
        alerts = FastAlerts({"cooldown_seconds": 5, "countermeasure_low_count": 2})
        # Damaged, low fuel, low countermeasures on pad
        alerts.evaluate({
            "mode": "live", "ship_name": "L-22", "engines_powered": True, "powerplants_on": True,
            "hull_health_pct": 75.0, "fuel": {"hydrogen_pct": 60.0, "quantum_pct": 50.0},
            "countermeasures": {"flares": 20, "noise": 2},
        }, now=0)
        # Pad service completes: repaired, refueled, restocked
        msgs = alerts.evaluate({
            "mode": "live", "ship_name": "L-22", "engines_powered": True, "powerplants_on": True,
            "hull_health_pct": 100.0, "fuel": {"hydrogen_pct": 100.0, "quantum_pct": 100.0},
            "countermeasures": {"flares": 48, "noise": 5},
        }, now=10)
        self.assertIn("船体修复完成，结构完整度百分百。", msgs)
        self.assertIn("氢燃料已加满。", msgs)
        self.assertIn("量子燃料已加满。", msgs)
        self.assertIn("反制弹药补给完成。", msgs)

    def test_online_greeting_with_station_and_environment(self):
        alerts = FastAlerts({"cooldown_seconds": 5})
        # First empty live frame waits briefly for location/env to populate
        self.assertEqual(alerts.evaluate({"connected": True, "mode": "live"}, now=0.0), [])
        # Location & environment arrive -> speaks full online briefing once
        msgs = alerts.evaluate({
            "connected": True, "mode": "live", "pilot": True, "ship_name": "L-22",
            "location_name": "Seraphim Station", "jurisdiction": "Crusader", "armistice_zone": True,
            "environment": {"temperature_c": 21.4, "gravity_g": 1.0, "breathable": True, "radiation": 0.0},
        }, now=0.3)
        self.assertIn(
            "副驾系统已上线，欢迎回来，指挥官，当前位于Seraphim Station，属于Crusader，处于安全区，当前载具L-22，舱内21度，重力1G，大气可呼吸。",
            msgs,
        )
        # Subsequent frames do not repeat
        self.assertEqual(alerts.evaluate({
            "connected": True, "mode": "live", "location_name": "Seraphim Station",
        }, now=10.0), [])
        # Disconnect then reconnect -> announces again (even in deep space after 1.5s wait)
        alerts.evaluate({"connected": False, "mode": "disconnected"}, now=15.0)
        self.assertEqual(alerts.evaluate({"connected": True, "mode": "live"}, now=20.0), [])
        msgs2 = alerts.evaluate({"connected": True, "mode": "live"}, now=21.6)
        self.assertEqual(msgs2, ["副驾系统已上线，欢迎回来，指挥官，系统连接正常，随时待命。"])

    def test_contract_uec_and_crimestat_announcements(self):
        alerts = FastAlerts({"cooldown_seconds": 1})
        # Initial baseline frame (no contract yet, 100000 aUEC, CS0)
        self.assertEqual(alerts.evaluate({
            "mode": "live", "contract": None, "uec_balance": 100000, "crime_stat": 0,
        }, now=0.0), [])
        # Accept/track a new contract
        m1 = alerts.evaluate({
            "mode": "live",
            "contract": {
                "id": "bounty_1", "title": "VLRT 赏金猎杀", "giver": "Crusader Security",
                "objective": "前往 Yela 击毁目标", "completed": 0, "total": 2, "remaining_s": 600,
            },
            "uec_balance": 100000, "crime_stat": 0,
        }, now=5.0)
        self.assertEqual(m1, ["已追踪任务，VLRT 赏金猎杀，发布方Crusader Security，当前目标：前往 Yela 击毁目标。"])
        # Objective progresses & remaining time drops under 3 minutes
        m2 = alerts.evaluate({
            "mode": "live",
            "contract": {
                "id": "bounty_1", "title": "VLRT 赏金猎杀", "giver": "Crusader Security",
                "objective": "消灭护航战机", "completed": 1, "total": 2, "remaining_s": 150,
            },
            "uec_balance": 100000, "crime_stat": 0,
        }, now=10.0)
        self.assertIn("任务进度更新，已完成1项，共2项，下一步：消灭护航战机。", m2)
        self.assertIn("注意，当前任务剩余不到三分钟。", m2)
        # Contract finishes, payout arrives, CrimeStat bumps
        m3 = alerts.evaluate({
            "mode": "live", "contract": None, "uec_balance": 115000, "crime_stat": 2,
        }, now=20.0)
        self.assertIn("当前追踪任务已结束。", m3)
        self.assertIn("资金到账，入账15000信用点。", m3)
        self.assertIn("注意，当前犯罪等级提升至2级。", m3)

    def test_survival_doors_boost_flight_settings_and_downed(self):
        alerts = FastAlerts({"cooldown_seconds": 1})
        alerts.evaluate({
            "mode": "live", "is_landed": True, "engines_powered": True, "powerplants_on": True,
            "doors": {"open": True, "locked": False},
            "boost": {"critical": False},
            "life_support_on": True, "gravity_gen_on": True,
            "flight_settings": {"coupled": True, "cruise": False},
            "vitals": {"hunger_pct": 80, "thirst_pct": 80, "body_temp_c": 37.0, "intoxication_level": 0},
        }, now=0.0)
        # Liftoff with open doors + boost critical + decoupled + hungry/thirsty + downed
        msgs = alerts.evaluate({
            "mode": "live", "is_landed": False, "engines_powered": True, "powerplants_on": True,
            "doors": {"open": True, "locked": True},
            "boost": {"critical": True},
            "life_support_on": False, "gravity_gen_on": False,
            "flight_settings": {"coupled": False, "cruise": True},
            "vitals": {"hunger_pct": 15, "thirst_pct": 12, "body_temp_c": 41.2, "intoxication_level": 2},
            "actor_downed": True,
        }, now=5.0)
        self.assertIn("已离地升空，注意飞船舱门尚未关闭！", msgs)
        self.assertIn("飞船舱门已锁定。", msgs)
        self.assertIn("加力推进槽耗尽，正在冷却充能。", msgs)
        self.assertIn("已切换至解耦飞行模式。", msgs)
        self.assertIn("巡航控制已开启。", msgs)
        self.assertIn("注意，船舱生命维持系统已关闭。", msgs)
        self.assertIn("注意，人工重力发生器已关闭。", msgs)
        self.assertTrue(any("饥饿度偏低" in m for m in msgs))
        self.assertTrue(any("水分偏低" in m for m in msgs))
        self.assertTrue(any("核心体温过高" in m for m in msgs))
        self.assertIn("注意，药物中毒等级达到2级。", msgs)
        self.assertIn("警告，驾驶员已倒地，请求医疗救援！", msgs)

    def test_roman_numeral_tts_normalization(self):
        self.assertEqual(_normalize_tts_text("已锁定目标 Nyx I，量子校准完成。"), "已锁定目标 Nyx 1，量子校准完成。")
        self.assertEqual(_normalize_tts_text("已抵达 Nyx II，室外零下40度。"), "已抵达 Nyx 2，室外零下40度。")
        self.assertEqual(_normalize_tts_text("当前位于 Pyro IV，当前载具 F7C Hornet Mk II。"), "当前位于 Pyro 4，当前载具 F7C Hornet 马克2。")
        self.assertEqual(_normalize_tts_text("前往 Nyx IIa 轨道。"), "前往 Nyx 2a 轨道。")
        from core.softvoice import normalize_for_softvoice
        self.assertEqual(normalize_for_softvoice("高度100米，护盾剩余85%，重力0.35G。"), "高度一百米，护盾剩余百分之八十五，重力零点三五倍。")
        self.assertEqual(normalize_for_softvoice("Kruger L-22 Alpha Wolf"), "克鲁格 艾尔 二二 阿尔法狼")
        self.assertIn("一二零二", normalize_for_softvoice("XIAOHEI1202LINCON"))
        self.assertIn("八零", normalize_for_softvoice("Origin M80"))
        self.assertEqual(normalize_for_softvoice("室外-22.5度，预计14秒。"), "室外负二十二点五度，预计十四秒。")
        self.assertEqual(normalize_for_softvoice("抵达 Port Tressler，跃迁至 OM-1。"), "抵达 特雷斯勒港，跃迁至 轨道信标一。")

    def test_ship_damage_reports_damaged_not_offline(self):
        alerts = FastAlerts({"cooldown_seconds": 1})
        alerts.evaluate({
            "mode": "live", "hull_health_pct": 100.0,
            "engines_powered": True, "powerplants_on": True,
            "life_support_on": True, "gravity_gen_on": True,
        }, now=0.0)
        # Ship takes heavy damage and loses power/engines -> report damaged, never "已关闭/下线"
        msgs = alerts.evaluate({
            "mode": "live", "is_landed": False, "hull_health_pct": 20.0,
            "engines_powered": False, "powerplants_on": False,
            "life_support_on": False, "gravity_gen_on": False,
        }, now=2.0)
        self.assertTrue(any("船体严重受损" in m for m in msgs))
        self.assertIn("引擎受损失效！", msgs)
        self.assertIn("主电源受损失效！", msgs)
        self.assertFalse(any("已关闭" in m for m in msgs))
        # Later, pilot lands the damaged ship (20% hull) and presses I to turn engines off -> normal shutdown!
        alerts.evaluate({
            "mode": "live", "is_landed": True, "hull_health_pct": 20.0,
            "engines_powered": True, "powerplants_on": True,
        }, now=10.0)
        msgs_manual = alerts.evaluate({
            "mode": "live", "is_landed": True, "hull_health_pct": 20.0,
            "engines_powered": False, "powerplants_on": True,
        }, now=12.0)
        self.assertIn("引擎已关闭。", msgs_manual)
        self.assertFalse(any("受损失效" in m for m in msgs_manual))

    def test_muting_and_device_failure(self):
        mute = SpeechQueue({"mute": True})
        self.assertFalse(mute.say("静音"))
        self.assertIsNone(mute._thread)
        failure = threading.Event()
        speech = SpeechQueue({}, lambda msg: failure.set())
        speech.muted = False
        with patch.object(speech, "_speak", side_effect=OSError):
            self.assertTrue(speech.say("测试"))
            self.assertTrue(failure.wait(2))
            self.assertFalse(speech.say("静音"))
            speech.close()

    def test_bounded_queue(self):
        gate = threading.Event()
        speech = SpeechQueue()
        speech.muted = False
        with patch.object(speech, "_worker", side_effect=lambda: gate.wait(3)):
            try:
                self.assertTrue(all(speech.say("消息") for _ in range(12)))
                self.assertFalse(speech.say("队列已满"))
            finally:
                gate.set()
                speech.close()
        self.assertFalse(speech.say("停止"))

    def test_priority_urgent_preempts_but_preserves_normal_queue(self):
        gate = threading.Event()
        speech = SpeechQueue()
        speech.muted = False
        with patch.object(speech, "_worker", side_effect=lambda: gate.wait(3)):
            try:
                # Queue several normal notifications
                self.assertTrue(speech.say("船体修复完成。", priority=2, ttl=120))
                self.assertTrue(speech.say("氢燃料已加满。", priority=2, ttl=120))
                self.assertTrue(speech.say("量子燃料已加满。", priority=2, ttl=120))
                # Urgent warning preempts the queue without dropping normal notifications
                self.assertTrue(speech.say("导弹来袭告警。", priority=0, ttl=3.5, replace_same_priority=True, interrupt_current=True))
                self.assertTrue(speech._interrupt.is_set())
                order = []
                while True:
                    with speech._lock:
                        if not speech._items:
                            break
                    item = speech._pop_next()
                    if item is None:
                        break
                    order.append(item[1])
                self.assertEqual(order, ["导弹来袭告警。", "船体修复完成。", "氢燃料已加满。", "量子燃料已加满。"])
                # Mode switch preempts and drops stale shield/weapon notices while keeping unrelated normal notices
                self.assertTrue(speech.say("武器系统严重告警。", priority=2, ttl=120))
                self.assertTrue(speech.say("护盾偏低。", priority=2, ttl=120))
                self.assertTrue(speech.say("起落架已收起。", priority=2, ttl=120))
                self.assertTrue(speech.say(
                    "已切换至导航模式，量子驱动正在预热，等待航线锁定。",
                    priority=0, ttl=5.0, replace_same_priority=True,
                    drop_keywords=("护盾", "武器", "已切换至导航模式", "已切回战斗模式"),
                    interrupt_current=True,
                ))
                order2 = []
                while True:
                    with speech._lock:
                        if not speech._items:
                            break
                    item = speech._pop_next()
                    if item is None:
                        break
                    order2.append(item[1])
                self.assertEqual(order2, ["已切换至导航模式，量子驱动正在预热，等待航线锁定。", "起落架已收起。"])
                # Touchdown preempts and drops stale descent/altitude callouts
                self.assertTrue(speech.say("高度5米。", priority=1, ttl=1.8))
                self.assertTrue(speech.say("下降速率偏高，注意减速拉平。", priority=2, ttl=120))
                self.assertTrue(speech.say(
                    "已安全着陆。",
                    priority=0, ttl=5.0, replace_same_priority=True,
                    drop_keywords=("高度", "下降", "拉起", "撞地", "碰撞预警", "已离地升空"),
                    interrupt_current=True,
                ))
                order3 = []
                while True:
                    with speech._lock:
                        if not speech._items:
                            break
                    item = speech._pop_next()
                    if item is None:
                        break
                    order3.append(item[1])
                self.assertEqual(order3, ["已安全着陆。"])
            finally:
                gate.set()
                speech.close()
