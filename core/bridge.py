"""Thread-safe PyWebView contract. Configuration is read-only in this package."""
from __future__ import annotations

from collections import deque
from copy import deepcopy
import ctypes
import json
import os
from pathlib import Path
import re
import threading
import time

from . import actions, ai_brain
from .actions import parse_hotkey
from .fast_alerts import FastAlerts, SpeechQueue
from .sfx import CockpitSfx
from .telemetry import STALE_SECONDS, TelemetryClient, empty_state

_EXTRA_PTT_VK = {
    "capslock": 0x14, "caps": 0x14, "tab": 0x09, "space": 0x20,
    "tilde": 0xC0, "`": 0xC0, "~": 0xC0, "insert": 0x2D, "home": 0x24,
    "mouse4": 0x05, "xbutton1": 0x05, "mouse5": 0x06, "xbutton2": 0x06,
    "middle": 0x04, "mbutton": 0x04,
}


def _parse_ptt_keys(value: str) -> tuple[int, ...]:
    if not isinstance(value, str) or not value.strip():
        return ()
    parsed = parse_hotkey(value)
    if parsed:
        return parsed
    parts = [p.strip().lower() for p in value.split("+") if p.strip()]
    mods = {"ctrl": 0x11, "shift": 0x10, "alt": 0x12}
    vks = []
    for i, part in enumerate(parts):
        if i < len(parts) - 1 and part in mods:
            vks.append(mods[part])
        elif part in _EXTRA_PTT_VK:
            vks.append(_EXTRA_PTT_VK[part])
        else:
            return ()
    return tuple(vks)


def _beep(freq: int, ms: int) -> None:
    if os.name != "nt":
        return
    try:
        import winsound
        threading.Thread(target=winsound.Beep, args=(freq, ms), daemon=True).start()
    except Exception:
        pass


ALL_ALERT_TOGGLES: tuple[str, ...] = (
    "enable_landing_callouts",
    "enable_braking_alerts",
    "enable_shield_alerts",
    "enable_fuel_alerts",
    "enable_quantum_alerts",
    "enable_vitals_alerts",
    "enable_warning_lights",
    "enable_countermeasure_alerts",
    "enable_cabin_env_alerts",
    "enable_weapon_self_check",
    "enable_contract_alerts",
    "enable_ship_state_alerts",
    "enable_traffic_easter_egg",
    "enable_gear_check",
)

_VOICE_TOGGLE_RULES: tuple[tuple[str, str, str], ...] = (
    (r"彩蛋|彩弹|交通委", "enable_traffic_easter_egg", "交通委安全彩蛋播报"),
    (r"物品提醒|装备检查|补给品|弹药提醒", "enable_gear_check", "补给与装备提醒"),
    (r"高度|防撞地|拉起|egpws|降落喊高", "enable_landing_callouts", "高度倒数与防撞地提醒"),
    (r"刹车|刹停|制动距离|减速提醒", "enable_braking_alerts", "刹车距离减速提醒"),
    (r"护盾", "enable_shield_alerts", "护盾告警"),
    (r"燃料|油量|续航", "enable_fuel_alerts", "燃料与续航告警"),
    (r"量子|跃迁", "enable_quantum_alerts", "量子跃迁播报"),
    (r"告警灯|仪表灯|过载|导弹|碰撞", "enable_warning_lights", "仪表告警灯与过载播报"),
    (r"体征|生命值|血氧|饥饿|口渴|体温", "enable_vitals_alerts", "驾驶员体征提醒"),
    (r"干扰弹|诱饵弹|反制", "enable_countermeasure_alerts", "反制弹药提醒"),
    (r"登舰|离舰|加压|室内|室外|起火", "enable_cabin_env_alerts", "登离舰与加压空间播报"),
    (r"武器自检|武器组", "enable_weapon_self_check", "上电武器组自检"),
    (r"任务|合约|赏金|进账|犯罪", "enable_contract_alerts", "任务与进账播报"),
    (r"起落架状态|飞船状态|大气层|模式切换|装备检查", "enable_ship_state_alerts", "飞船状态与大气层播报"),
)


def _read_config(path):
    if not path.is_file():
        return {}
    cfg = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(cfg, dict):
        raise ValueError("Invalid configuration")
    for section in ("controls", "tts", "alert_thresholds", "mobile_bridge", "auto_landing"):
        if not isinstance(cfg.get(section, {}), dict):
            raise ValueError("Invalid configuration section")
    if not isinstance(cfg.get("controls", {}).get("power_pips_hotkeys", {}), dict):
        raise ValueError("Invalid controls")
    if not isinstance(cfg.get("alert_thresholds", {}).get("landing_callouts_m", []), list):
        raise ValueError("Invalid callouts")
    for field in ("deepseek_api_key", "passphrase", "deepseek_base_url", "deepseek_model"):
        if field in cfg and not isinstance(cfg[field], str):
            raise ValueError("Invalid configuration field")
    return cfg


class VerseBridge:
    def __init__(self, config_path="config.json"):
        self.config_path = Path(config_path)
        self._lifecycle = threading.RLock()
        self._lock = threading.RLock()
        self._logs = deque(maxlen=50)
        self._state = empty_state()
        self._client = self._actions = None
        self._last_frame = 0.0
        self._cfg = {}
        try:
            self._cfg = _read_config(self.config_path)
        except (ValueError, OSError):
            self._log("warn", "sys", "配置不可用，已禁用外部服务和按键。")
        self._alerts = FastAlerts(self._cfg.get("alert_thresholds"))
        self._speech = self._new_speech()
        self._sfx = CockpitSfx(self._cfg.get("tts"), app_root=self.config_path.resolve().parent)
        self._ptt = self._new_ptt()
        self._ptt_status = "ready"
        self._ptt_last_text = ""
        self._ptt_stop = threading.Event()
        self._ptt_thread = None
        self._wake_stop = threading.Event()
        self._wake_thread = None
        self._debrief = {
            "started_at": time.time(),
            "max_speed_mps": 0.0,
            "peak_g": 0.0,
            "min_shield_pct": None,
            "earned_uec": 0,
            "base_uec": None,
        }
        self._autoland = {
            "active": False,
            "stage": "idle",
            "decel_guided": False,
            "gear_triggered_at": -1e9,
            "landed_since": None,
            "engine_triggered": False,
        }
        self._mobile = None
        self._sync_mobile_bridge()
        self._log("info", "sys", "副驾已就绪，请选择实机或模拟模式。")

    def _sync_mobile_bridge(self) -> None:
        mb_cfg = self._cfg.get("mobile_bridge") or {}
        enabled = bool(mb_cfg.get("enabled", False))
        try:
            port = int(mb_cfg.get("port", 8787))
        except (TypeError, ValueError):
            port = 8787
        port = max(1024, min(65535, port))
        if not enabled:
            if self._mobile is not None:
                try:
                    self._mobile.stop()
                except Exception:
                    pass
                self._mobile = None
            return
        if self._mobile is not None and getattr(self._mobile, "port", None) == port:
            return
        if self._mobile is not None:
            try:
                self._mobile.stop()
            except Exception:
                pass
            self._mobile = None
        try:
            from .mobile_bridge import MobileBridgeServer

            srv = MobileBridgeServer(
                app_root=self.config_path.resolve().parent,
                get_state=self.get_state,
                get_config=self._get_sanitized_toggle_config,
                apply_toggle=self.apply_toggle,
                trigger_action=self.trigger_action_from_mobile,
                ask_copilot=self.ask_copilot,
                port=port,
                update_session=self.update_telemetry_session,
            )
            res = srv.start()
            self._mobile = srv
            if res.get("running"):
                self._log("info", "sys", f"手机遥控与星盒兼容桥接已启动（端口 {port}）。")
        except Exception:
            self._mobile = None

    def get_mobile_bridge_info(self) -> dict:
        if self._mobile is not None:
            try:
                return self._mobile.info()
            except Exception:
                pass
        mb_cfg = self._cfg.get("mobile_bridge") or {}
        return {
            "running": False,
            "port": int(mb_cfg.get("port", 8787) or 8787),
            "pairing_code": "",
            "urls": [],
            "clients": 0,
        }

    def _get_sanitized_toggle_config(self) -> dict:
        with self._lock:
            tts = self._cfg.get("tts") or {}
            th = self._cfg.get("alert_thresholds") or {}
            toggles = {k: bool(th.get(k, True)) for k in ALL_ALERT_TOGGLES}
            return {
                "mute": bool(tts.get("mute", False)),
                "sfx_enabled": bool(tts.get("sfx_enabled", True)),
                "toggles": toggles,
            }

    def _persist_config_unlocked(self) -> None:
        try:
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.config_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(self._cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            os.replace(tmp, self.config_path)
        except OSError:
            pass

    def apply_toggle(self, key: str, value: bool) -> dict:
        val = bool(value)
        speech_to_close = None
        with self._lock:
            tts = self._cfg.setdefault("tts", {})
            th = self._cfg.setdefault("alert_thresholds", {})
            if key == "mute":
                tts["mute"] = val
                speech_to_close, self._speech = self._speech, self._new_speech()
            elif key in ("sfx", "sfx_enabled"):
                tts["sfx_enabled"] = val
                self._sfx.update_config(tts)
            elif key == "all_alerts":
                for k in ALL_ALERT_TOGGLES:
                    th[k] = val
                self._alerts.update_config(th)
            elif key in ALL_ALERT_TOGGLES:
                th[key] = val
                self._alerts.update_config(th)
            else:
                return {"ok": False, "error": f"unknown toggle: {key}"}
            self._persist_config_unlocked()
            out = self._get_sanitized_toggle_config()
        if speech_to_close is not None:
            speech_to_close.close()
        return {"ok": True, **out}

    def _try_voice_toggle(self, user_text: str) -> dict | None:
        txt = (user_text or "").strip()
        if not txt:
            return None
        # Auto-Landing Assist voice initiation & cancellation (player-initiated, non-combat)
        if re.search(
            r"(取消|退出|终止|关闭|停止).{0,3}(自动降落|辅助降落|降落辅助|辅助着陆|着陆辅助|降落程序)|^复飞$|\b(abort\s*land(?:ing)?|cancel\s*(?:auto\s*)?land(?:ing)?|go\s*around)\b",
            txt,
            re.I,
        ):
            res = self.cancel_auto_landing()
            return {"ok": res["ok"], "reply": res["message"], "actions_executed": ["autoland:cancel"]}
        if re.search(
            r"(准备|开始|启动|进入|开启|打开).{0,3}(自动降落|辅助降落|降落辅助|辅助着陆|着陆辅助|降落程序|降落模式)|^(自动降落|辅助降落|降落辅助)$|\b(auto\s*land(?:ing)?|prepare\s*(?:to\s*)?land|assist(?:ed)?\s*land(?:ing)?|landing\s*assist)\b",
            txt,
            re.I,
        ):
            res = self.start_auto_landing()
            return {"ok": res["ok"], "reply": res["message"], "actions_executed": ["autoland:start"]}
        # Fun departure easter-egg instant test trigger
        if re.search(r"(彩蛋测试|测试彩蛋|彩弹测试|测试彩弹|交通委测试)", txt):
            with self._lock:
                st = dict(self._state)
            p_handle = (st.get("player_name") or "").strip()
            rank_zh = "星际公民"
            spoken_name = p_handle
            is_ground = False
            if p_handle:
                try:
                    from .ship_specs import get_cached_citizen_rank, handle_to_spoken_zh, is_ground_vehicle, prefetch_citizen_rank_async
                    prefetch_citizen_rank_async(p_handle)
                    rank_zh = get_cached_citizen_rank(p_handle)
                    spoken_name = handle_to_spoken_zh(p_handle) or p_handle
                    is_ground = is_ground_vehicle(st.get("ship_name") or "", st)
                except Exception:
                    pass
            juris = (st.get("jurisdiction") or "").strip()
            raw_loc = (st.get("location_name") or "").strip()
            loc_clean = re.sub(r"\s*\([^)]*\)\s*", "", raw_loc).strip()
            is_lawless = (
                not juris
                or any(k in f"{juris} {raw_loc}".lower() for k in ("pyro", "派罗", "unclaimed", "lawless", "无政府", "法外", "grim", "格里姆"))
            )
            authority = "联合地球帝国北京第三区交通委" if (is_lawless or not loc_clean) else f"{loc_clean}交通委"
            who = f"{rank_zh}，{spoken_name}" if spoken_name else "指挥官"
            slogan = (
                "道路千万条，安全第一条，行车不规范，亲人两行泪。"
                if is_ground
                else "航道千万条，安全第一条。飞行不规范。亲人两行泪。"
            )
            gear_on = bool((self._cfg.get("alert_thresholds") or {}).get("enable_gear_check", True))
            msg = f"{who}，{authority}提醒您：{slogan}"
            extra = ["请检查补给品，弹药、医疗枪、牵引枪和打捞装置已准备就绪。"] if gear_on else []
            return {"ok": True, "reply": msg, "extra_speeches": extra, "actions_executed": ["easter_egg:traffic"]}
        # Master mute / unmute (Chinese + English)
        if re.search(r"^(总静音|静音|全部静音)$|(关闭|闭嘴|别说|停掉).{0,3}(全部语音|所有语音|全部声音|所有声音|语音播报)|\b(?:mute(?:\s+all)?|silence\s+copilot|shut\s+up)\b", txt, re.I):
            self.apply_toggle("mute", True)
            return {"ok": True, "reply": "已开启全部语音总静音。", "actions_executed": ["toggle:mute:on"], "silent": True}
        if re.search(r"(取消静音|解除静音|恢复语音|打开声音|开启语音|恢复播报)|\b(?:unmute|resume\s+voice|voice\s+on)\b", txt, re.I):
            self.apply_toggle("mute", False)
            return {"ok": True, "reply": "已恢复副驾语音播报。", "actions_executed": ["toggle:mute:off"]}
        turn_off = bool(re.search(r"(关闭|关掉|取消|停止|别报|不要报|静音)", txt))
        turn_on = bool(re.search(r"(打开|开启|恢复|启用)", txt))
        if not (turn_off ^ turn_on):
            return None
        val = turn_on
        verb = "已开启" if val else "已关闭"
        if re.search(r"音效|警报音|提示音", txt):
            self.apply_toggle("sfx_enabled", val)
            return {"ok": True, "reply": f"{verb}警报与着陆音效。", "actions_executed": [f"toggle:sfx:{val}"]}
        if re.search(r"(全部|所有)(警告|告警|播报|提示)", txt):
            self.apply_toggle("all_alerts", val)
            return {"ok": True, "reply": f"{verb}全部自动告警播报。", "actions_executed": [f"toggle:all_alerts:{val}"]}
        for pattern, key, label in _VOICE_TOGGLE_RULES:
            if re.search(pattern, txt, re.I):
                self.apply_toggle(key, val)
                return {"ok": True, "reply": f"{verb}{label}。", "actions_executed": [f"toggle:{key}:{val}"]}
        return None

    def update_telemetry_session(self, passphrase: str | None = None, endpoint: str | None = None) -> dict:
        """Accept StarBox POST /api/session passphrase/endpoint override and reconnect live telemetry."""
        with self._lifecycle:
            with self._lock:
                if passphrase is not None:
                    self._cfg["passphrase"] = passphrase
                if endpoint is not None and endpoint:
                    host, sep, port_s = endpoint.rpartition(":")
                    if sep and host and port_s.isdigit():
                        self._cfg["telemetry_host"] = host
                        self._cfg["telemetry_port"] = int(port_s)
                    else:
                        self._cfg["telemetry_host"] = endpoint
                self._persist_config_unlocked()
                ep_str = f"{self._cfg.get('telemetry_host', '127.0.0.1')}:{self._cfg.get('telemetry_port', 2942)}"
                pp_src = "override" if (self._cfg.get("passphrase") or "").strip() else "profile"
            self.stop()
            self.start(mock=False)
            return {"ok": True, "passphraseSource": pp_src, "endpoint": ep_str}

    def start_auto_landing(self) -> dict:
        with self._lock:
            al_cfg = self._cfg.get("auto_landing") or {}
            if al_cfg.get("enabled", True) is False:
                return {"ok": False, "message": "辅助降落模块当前已关闭，请在 06 辅助功能 页面开启。"}
            gear_alt = int(max(30, min(200, float(al_cfg.get("gear_deploy_alt_m", 80) or 80))))
            self._autoland = {
                "active": True,
                "stage": "approach",
                "decel_guided": False,
                "gear_triggered_at": -1e9,
                "landed_since": None,
                "engine_triggered": False,
            }
            msg = f"收到，已切入辅助降落程序，请保持减速对准下滑道，离地{gear_alt}米将自动部署起落架。"
            self._log("info", "action", msg)
            return {"ok": True, "message": msg}

    def cancel_auto_landing(self) -> dict:
        with self._lock:
            was_active = bool(self._autoland.get("active"))
            self._autoland = {
                "active": False,
                "stage": "idle",
                "decel_guided": False,
                "gear_triggered_at": -1e9,
                "landed_since": None,
                "engine_triggered": False,
            }
        msg = "已取消辅助降落程序，控制权交还手动驾驶。" if was_active else "当前未处于辅助降落程序。"
        self._log("info", "action", msg)
        return {"ok": True, "message": msg}

    def _run_autoland_action_async(
        self,
        action_names: tuple[str, ...],
        controller,
        issued_at: float,
        suppress_key: str,
        *,
        field: str = "",
        desired: bool | None = None,
    ) -> None:
        def _worker() -> None:
            last_msg = ""
            for act in action_names:
                cmd = ai_brain.Command(act, field, desired) if field else ai_brain.Command(act)
                res = self._perform(cmd, controller, issued_at)
                last_msg = str(res.get("message") or "")
                if res.get("ok"):
                    with self._lock:
                        self._alerts.suppress_state_announcement(suppress_key, 4.0)
                    return
            if last_msg:
                self._log("warn", "action", f"辅助降落动作({action_names[0]})未成功：{last_msg}")

        threading.Thread(target=_worker, daemon=True, name="VerseAutoLandAct").start()

    def _tick_autoland_unlocked(self, snapshot: dict, controller) -> list[str]:
        al = self._autoland
        if not al.get("active") or not snapshot.get("connected") or snapshot.get("pilot") is not True:
            return []
        al_cfg = self._cfg.get("auto_landing") or {}
        if al_cfg.get("enabled", True) is False:
            al["active"] = False
            al["stage"] = "idle"
            return []
        now = time.monotonic()
        gear_alt = max(30.0, min(200.0, float(al_cfg.get("gear_deploy_alt_m", 80) or 80)))
        auto_eng_off = bool(al_cfg.get("auto_engine_off", True))
        alt = snapshot.get("altitude_m")
        spd = snapshot.get("speed_mps") or 0.0
        gear_down = snapshot.get("landing_gear_down")
        is_landed = snapshot.get("is_landed") is True
        eng_on = snapshot.get("engines_powered")
        speeches: list[str] = []

        # Stage 1 -> 2: Continuously monitor telemetry from initiation until landing_gear_down == True
        # Never give up mid-approach; only advance to gear_deployed once telemetry confirms gear is down.
        if al["stage"] in ("approach", "gear_requested") and not is_landed:
            if not al["decel_guided"] and spd >= 90.0:
                al["decel_guided"] = True
                speeches.append("当前空速偏高，已进入下滑道引导，请提前减速进近。")
            if snapshot.get("master_mode") == "navigation" and not al.get("nav_warned"):
                al["nav_warned"] = True
                speeches.append("当前处于导航模式，请切回战斗模式以便部署起落架。")
            # Strict user rule:
            # 1) Planet (altitude_m available): wait and ONLY deploy when altitude_m <= gear_alt (default 80m).
            # 2) Space / station (altitude_m is None): do NOT deploy immediately; wait and ONLY deploy once PROX warning lights up.
            in_planet_band = alt is not None and alt <= gear_alt
            raw_warns = snapshot.get("warnings") or ()
            in_space_prox_band = alt is None and any(w in ("PROX", "PROX_CRITICAL") for w in raw_warns)
            cur_mode = snapshot.get("master_mode")
            # Re-arm retry window whenever a new proximity/mode-switch trigger occurs while still waiting for gear
            new_prox_trigger = in_space_prox_band and not al.get("prev_prox_band")
            exited_nav = al.get("prev_master_mode") == "navigation" and cur_mode != "navigation"
            al["prev_prox_band"] = in_space_prox_band
            al["prev_master_mode"] = cur_mode
            if al["stage"] == "gear_requested" and (new_prox_trigger or exited_nav):
                al["gear_retries"] = 0
                al["gear_warned_timeout"] = False
            if gear_down is True:
                al["stage"] = "gear_deployed"
            elif (in_planet_band or in_space_prox_band) and gear_down is False and controller is not None:
                retries = int(al.get("gear_retries", 0))
                if al["stage"] == "approach" and (now - al["gear_triggered_at"]) >= 2.5:
                    al["gear_triggered_at"] = now
                    al["stage"] = "gear_requested"
                    al["gear_retries"] = 0
                    al["gear_warned_timeout"] = False
                    self._run_autoland_action_async(
                        ("landing_gear_deploy", "landing_gear_toggle"),
                        controller,
                        now,
                        "gear",
                        field="landing_gear_down",
                        desired=True,
                    )
                    if in_space_prox_band:
                        speeches.append("太空无高度读数，已检测到碰撞预警，正在为您自动部署起落架。")
                    else:
                        speeches.append("已进入进近高度，正在为您自动部署起落架，请保持低速平稳接地。")
                elif al["stage"] == "gear_requested" and retries < 4 and (now - al["gear_triggered_at"]) >= 2.2:
                    al["gear_triggered_at"] = now
                    hk_str = str((self._cfg.get("controls") or {}).get("autoland_hotkey") or "N").strip() or "N"

                    def _retry_gear(key_str=hk_str):
                        try:
                            with self._lock:
                                state = self._state
                                if (controller.dry_run or self._autoland is not al or not al["active"]
                                        or al["stage"] != "gear_requested" or not state.get("connected")
                                        or state.get("mode") != "live" or state.get("pilot") is not True
                                        or state.get("is_landed") or state.get("landing_gear_down") is not False
                                        or time.monotonic() - now > 0.5):
                                    return
                            keys = actions.parse_hotkey(key_str)
                            if keys and actions._send_chord(keys, hold_seconds=0.095):
                                with self._lock:
                                    al["gear_retries"] = int(al.get("gear_retries", 0)) + 1
                                self._log("info", "action", f"持续监测中：起落架仍未展开，已补发短按 {key_str} 键。")
                        except Exception:
                            self._log("warn", "action", "起落架补发失败，继续监测中。")

                    threading.Thread(target=_retry_gear, daemon=True, name="VerseAutoLandGearRetry").start()
                elif (
                    al["stage"] == "gear_requested"
                    and retries >= 4
                    and not al.get("gear_warned_timeout")
                    and (now - al["gear_triggered_at"]) >= 2.5
                ):
                    al["gear_warned_timeout"] = True
                    speeches.append("起落架未能自动展开，请手动按 N 键放下起落架！")

        # Stage 3: Touchdown confirmed (>=0.8s settled & speed <2.5 m/s) -> auto-shutdown engines only (keep power!)
        if is_landed and snapshot.get("speed_mps") is not None and spd < 2.5:
            if al["landed_since"] is None:
                al["landed_since"] = now
            elif (now - al["landed_since"]) >= 0.8 and not al["engine_triggered"]:
                al["engine_triggered"] = True
                al["active"] = False
                al["stage"] = "idle"
                if auto_eng_off and eng_on is True and controller is not None:
                    self._run_autoland_action_async(("engines_off", "engines_toggle"), controller, now, "engines")
                    speeches.append("已安全着陆，引擎已自动关闭，主电源保持在线，辅助降落程序完成。")
                else:
                    speeches.append("已安全着陆，辅助降落程序完成。")
        else:
            al["landed_since"] = None
        return speeches

    def trigger_action_from_mobile(self, action_name: str) -> dict:
        res = self.trigger_action(action_name)
        msg = res.get("message") or ""
        if msg:
            with self._lock:
                self._speech.say(msg, ttl=15, priority=1)
        return res

    def _new_ptt(self):
        ctrl = self._cfg.get("controls", {})
        models_dir = self.config_path.resolve().parent / "models"
        lang = str(ctrl.get("recognition_language") or "zh").strip().lower()
        model_name = str(ctrl.get("whisper_model") or "base").strip() or "base"
        if lang.startswith("en") and model_name == "base":
            en_dir = models_dir / "base.en"
            en_hf = models_dir / "models--Systran--faster-whisper-base.en"
            if en_dir.is_dir() or en_hf.is_dir():
                model_name = "base.en"
        local_dir = models_dir / model_name
        resolved = str(local_dir) if (local_dir / "model.bin").is_file() else model_name
        return ai_brain.PushToTalk(
            model_path=resolved,
            download_root=models_dir,
            input_device=ctrl.get("mic_device"),
            language=lang,
        )

    @staticmethod
    def extract_wake_command(text: str, wake_words: str) -> tuple[bool, str]:
        """Match configured wake-word prefix (case-insensitive) and return (matched, command)."""
        raw = (text or "").strip()
        if not raw:
            return False, ""
        words = [w.strip() for w in re.split(r"[,，、;\s]+", str(wake_words or "")) if w.strip()]
        if not words:
            return False, ""
        # Check prefix (allowing optional filler like '你好/嘿/Hey ' up to 4 chars)
        for w in sorted(words, key=len, reverse=True):
            pat = rf"^(?:你好|嗨|嘿|喂|hey\s+|hi\s+|ok\s+)?[\s,，。！!？?]*({re.escape(w)})[\s,，。！!？?:：]*(.*)$"
            m = re.match(pat, raw, re.I)
            if m:
                return True, (m.group(2) or "").strip()
        return False, ""

    def _start_wakeword_listener(self):
        self._stop_wakeword_listener()
        ctrl = self._cfg.get("controls", {})
        if str(ctrl.get("wake_mode") or "ptt").strip().lower() != "wakeword":
            return
        self._wake_stop = threading.Event()
        stop_ev = self._wake_stop
        mic_dev = ctrl.get("mic_device")

        def _loop():
            try:
                import numpy
                import sounddevice
            except Exception:
                return
            buf = []
            speaking = False
            silent_frames = 0
            rms_thresh = 0.015

            def _cb(indata, frames, timing, status):
                nonlocal speaking, silent_frames
                if stop_ev.is_set() or self._ptt_status in ("listening", "transcribing"):
                    buf.clear()
                    speaking = False
                    silent_frames = 0
                    return
                chunk = indata[:, 0].copy()
                rms = float(numpy.sqrt(numpy.mean(chunk * chunk)))
                if rms >= rms_thresh:
                    speaking = True
                    silent_frames = 0
                    if len(buf) < 45:  # up to 4.5s
                        buf.append(chunk)
                elif speaking:
                    silent_frames += 1
                    buf.append(chunk)
                    if silent_frames >= 7:  # ~0.7s silence -> flush
                        clip = list(buf)
                        buf.clear()
                        speaking = False
                        silent_frames = 0
                        if len(clip) >= 5:
                            audio = numpy.concatenate(clip)
                            threading.Thread(
                                target=self._handle_wake_clip,
                                args=(audio,),
                                daemon=True,
                                name="VerseWakeTranscribe",
                            ).start()

            kwargs = {"samplerate": 16000, "channels": 1, "dtype": "float32", "blocksize": 1600, "callback": _cb}
            if mic_dev is not None and mic_dev != "":
                kwargs["device"] = int(mic_dev)
            try:
                with sounddevice.InputStream(**kwargs):
                    while not stop_ev.wait(0.2):
                        pass
            except Exception:
                pass

        self._wake_thread = threading.Thread(target=_loop, daemon=True, name="VerseWakeWord")
        self._wake_thread.start()

    def _handle_wake_clip(self, audio):
        text = self._ptt.transcribe_audio(audio)
        if not text:
            return
        with self._lock:
            ctrl = self._cfg.get("controls", {})
            if str(ctrl.get("wake_mode") or "ptt").strip().lower() != "wakeword":
                return
            wake_words = ctrl.get("wake_words") or "北辰, 副驾, 领航员, Jarvis"
            lang = str(ctrl.get("recognition_language") or "zh").lower()
        matched, cmd = self.extract_wake_command(text, wake_words)
        if not matched:
            return
        _beep(960, 50)
        if cmd:
            self._log("info", "ai", f"唤醒词指令：{cmd}")
            self.ask_copilot(cmd)
        else:
            ack = "Listening, Commander." if lang.startswith("en") else "我在，请讲。"
            with self._lock:
                self._log("ai", "ai", ack)
                self._speech.say(ack, ttl=15, priority=1)

    def _stop_wakeword_listener(self):
        self._wake_stop.set()
        t, self._wake_thread = self._wake_thread, None
        if t and t is not threading.current_thread():
            t.join(timeout=0.6)

    def _start_ptt_listener(self):
        if os.name != "nt":
            return
        ctrl = self._cfg.get("controls", {})
        mode = str(ctrl.get("wake_mode") or ("ptt" if ctrl.get("ptt_enabled", True) else "off")).strip().lower()
        self._stop_ptt_listener()
        if mode == "off" or ctrl.get("ptt_enabled", True) is False and mode != "wakeword":
            self._ptt_status = "disabled"
            return
        self._ptt_status = "ready"
        keys = _parse_ptt_keys(ctrl.get("ptt_hotkey") or "V")
        if keys:
            self._ptt_stop = threading.Event()
            stop_ev = self._ptt_stop

            def _poll():
                user32 = ctypes.windll.user32
                held = False
                while not stop_ev.wait(0.025):
                    pressed = all(bool(user32.GetAsyncKeyState(vk) & 0x8000) for vk in keys)
                    if pressed and not held:
                        held = True
                        self.ptt_press()
                    elif not pressed and held:
                        held = False
                        threading.Thread(target=self.ptt_release, daemon=True, name="VersePTTTranscribe").start()

            self._ptt_thread = threading.Thread(target=_poll, daemon=True, name="VersePTTKey")
            self._ptt_thread.start()
        if mode == "wakeword":
            self._start_wakeword_listener()

    def _stop_ptt_listener(self):
        self._stop_wakeword_listener()
        self._ptt_stop.set()
        t, self._ptt_thread = self._ptt_thread, None
        if t and t is not threading.current_thread():
            t.join(timeout=0.5)
        try:
            self._ptt.close()
        except Exception:
            pass

    def ptt_press(self) -> dict:
        with self._lock:
            if self._ptt_status == "listening":
                return {"ok": True, "status": "listening"}
            ok = self._ptt.press()
            if ok:
                self._ptt_status = "listening"
                _beep(880, 55)
                return {"ok": True, "status": "listening"}
            self._ptt_status = "unavailable"
            self._log("warn", "ai", "麦克风或 Faster-Whisper 不可用，请检查设备与依赖。")
            return {"ok": False, "status": "unavailable"}

    def ptt_release(self) -> dict:
        with self._lock:
            if self._ptt_status != "listening":
                return {"ok": False, "text": "", "status": self._ptt_status}
            self._ptt_status = "transcribing"
        _beep(660, 45)
        text = self._ptt.release()
        with self._lock:
            self._ptt_status = "ready"
            self._ptt_last_text = text
        if not text:
            return {"ok": False, "text": "", "message": "未检测到有效语音。"}
        self._log("info", "ai", f"驾驶员(语音)：{text}")
        res = self.ask_copilot(text)
        return {"ok": res.get("ok", False), "text": text, "reply": res.get("reply", "")}

    def list_microphones(self) -> list[dict]:
        return ai_brain.list_input_devices()

    def _new_speech(self):
        return SpeechQueue(self._cfg.get("tts"), lambda msg: self._log("warn", "fast", msg))

    def _log(self, level, source, message):
        with self._lock:
            self._logs.append({"ts": time.strftime("%H:%M:%S"), "level": level,
                               "source": source, "message": ai_brain.redact(message, self._cfg)})

    def _on_frame(self, client, snapshot, controller):
        with self._lock:
            if client is not self._client:
                return
            if controller is not self._actions:
                self._actions = controller
                self._alerts = FastAlerts(self._cfg.get("alert_thresholds"))
                if controller.list_failed:
                    self._log("warn", "action", "未获取官方动作列表，已禁用 gRPC 动作。")
            if snapshot["status_text"] != self._state["status_text"]:
                self._log("info" if snapshot["connected"] else "warn", "sys", snapshot["status_text"])
            snapshot["ship_name"] = ai_brain.redact(snapshot["ship_name"], self._cfg)
            messages = self._alerts.evaluate(snapshot)
            autoland_msgs = self._tick_autoland_unlocked(snapshot, controller)
            if autoland_msgs:
                messages = list(messages) + autoland_msgs
            snapshot["warnings"] = list(self._alerts.warnings)
            # Update lightweight flight black-box debrief stats
            if snapshot.get("mode") == "live":
                db = self._debrief
                spd_v = snapshot.get("speed_mps")
                if spd_v is not None and spd_v > db["max_speed_mps"]:
                    db["max_speed_mps"] = round(float(spd_v), 1)
                g_v = (snapshot.get("vitals") or {}).get("g_force")
                if g_v is not None and abs(g_v) > db["peak_g"]:
                    db["peak_g"] = round(abs(float(g_v)), 2)
                sh_v = (snapshot.get("shields") or {}).get("avg")
                if sh_v is not None and snapshot.get("shields_powered") is True:
                    if db["min_shield_pct"] is None or sh_v < db["min_shield_pct"]:
                        db["min_shield_pct"] = round(float(sh_v), 1)
                uec_v = snapshot.get("uec_balance")
                if uec_v is not None:
                    if db["base_uec"] is None:
                        db["base_uec"] = int(uec_v)
                    else:
                        delta = int(uec_v) - db["base_uec"]
                        if delta > db["earned_uec"]:
                            db["earned_uec"] = delta
                snapshot["debrief"] = {
                    "duration_s": int(max(0, time.time() - db["started_at"])),
                    "max_speed_mps": db["max_speed_mps"],
                    "peak_g": db["peak_g"],
                    "min_shield_pct": db["min_shield_pct"],
                    "earned_uec": db["earned_uec"],
                }
            self._state = snapshot
            self._last_frame = time.monotonic()
            if self._mobile is not None:
                try:
                    self._mobile.publish_snapshot(snapshot, getattr(client, "starbox_frame", None), controller)
                except Exception:
                    pass
            # Silent automatic fallback: simulated warnings must not sound like live ones.
            if snapshot["connected"]:
                for message in messages:
                    self._log("warn", "fast", message)
                    is_alt = message.startswith("高度")
                    is_landed_msg = "已安全着陆" in message
                    is_mode_switch = ("已切换至导航模式" in message) or ("已切回战斗模式" in message)
                    qt_kws = ("已锁定 ", "校准完成", "跃迁", "后抵达", "已抵达 ")
                    is_qt_msg = (not is_mode_switch) and any(k in message for k in qt_kws)
                    is_urgent = any(k in message for k in (
                        "生命值", "血氧", "濒临失效", "导弹", "受击", "立即拉起", "撞地", "碰撞预警",
                        "黑视", "红视", "松杆", "损毁", "严重受损", "受损失效",
                        "异常自转", "震荡自转", "力矩失衡", "疑似起火",
                    ))
                    is_gpws_sfx = any(k in message for k in (
                        "立即拉起", "撞地", "碰撞预警", "下降速率偏高", "不要下沉", "请放下起落架",
                    ))
                    # Aviation EGPWS style: play Whoop-Whoop simultaneously with altitude callouts when descending fast
                    fast_descent_alt = (
                        is_alt
                        and (
                            snapshot.get("impact_risk") in ("pull_up", "caution")
                            or (snapshot.get("vertical_speed_mps") is not None and snapshot.get("vertical_speed_mps") <= -12.0)
                        )
                    )
                    if is_landed_msg:
                        self._sfx.play("touchdown")
                        self._speech.say(
                            message,
                            ttl=5.0,
                            priority=0,
                            replace_same_priority=True,
                            drop_keywords=("高度", "下降", "拉起", "撞地", "碰撞预警", "已离地升空"),
                            interrupt_current=True,
                        )
                    elif is_mode_switch:
                        self._speech.say(
                            message,
                            ttl=5.0,
                            priority=0,
                            replace_same_priority=True,
                            drop_keywords=("护盾", "武器", "已切换至导航模式", "已切回战斗模式"),
                            interrupt_current=True,
                        )
                    elif is_urgent:
                        if is_gpws_sfx:
                            self._sfx.play("gpws")
                        elif "敌方导弹" in message:
                            self._sfx.play("rwr_missile")
                        elif "导弹锁定" in message or "雷达锁定" in message or "雷达照射" in message:
                            self._sfx.play("rwr_lock")
                        # Stack urgent damage/RWR alerts sequentially so they never overwrite or cut off each other;
                        # still interrupts lower-priority background chatter immediately!
                        self._speech.say(
                            message,
                            ttl=9.0,
                            priority=0,
                            replace_same_priority=False,
                            interrupt_current=True,
                            interrupt_lower_only=True,
                        )
                    elif is_qt_msg:
                        self._speech.say(
                            message,
                            ttl=6.0,
                            priority=1,
                            drop_keywords=qt_kws,
                            interrupt_if_matching=qt_kws,
                            interrupt_current=False,
                        )
                    elif is_alt:
                        if fast_descent_alt:
                            self._sfx.play("gpws")
                        self._speech.say(
                            message,
                            ttl=1.8,
                            priority=1,
                            replace_same_priority=True,
                            interrupt_current=False,
                        )
                    else:
                        if is_gpws_sfx:
                            self._sfx.play("gpws")
                        elif "敌方导弹" in message:
                            self._sfx.play("rwr_missile")
                        elif "导弹锁定" in message or "雷达锁定" in message or "雷达照射" in message:
                            self._sfx.play("rwr_lock")
                        self._speech.say(
                            message,
                            ttl=120.0,
                            priority=2,
                            replace_same_priority=False,
                            interrupt_current=False,
                        )

    def _fresh(self):
        return (self._actions is not None
                and time.monotonic() - self._last_frame < STALE_SECONDS)

    def get_state(self) -> dict:
        with self._lock:
            state = deepcopy(self._state)
            state["recent_logs"] = deepcopy(list(self._logs))
            state["available_actions"] = (
                self._actions.available(pilot=state["pilot"]) if self._fresh() else [])
            state["ptt_status"] = self._ptt_status
            state["ptt_last_text"] = self._ptt_last_text
            state["mobile_bridge"] = self.get_mobile_bridge_info()
            stage_labels = {"idle": "待命", "approach": "下滑道进近中", "gear_deployed": "起落架已部署 · 等待接地"}
            state["auto_landing"] = {
                "active": bool(self._autoland.get("active")),
                "stage": self._autoland.get("stage", "idle"),
                "stage_text": stage_labels.get(self._autoland.get("stage", "idle"), "待命"),
            }
            return state

    def start(self, mock: bool = False) -> dict:
        with self._lifecycle:
            if self._client and self._client.mock == bool(mock):
                return {"ok": True, "mode": self.get_state()["mode"]}
            if self._client:
                self.stop()
            with self._lock:
                if not mock and not (self._cfg.get("passphrase") or "").strip() and self._cfg.get("auto_detect_passphrase"):
                    try:
                        from .mobile_bridge import find_sc_passphrase
                        auto_pp = find_sc_passphrase()
                        if auto_pp:
                            self._cfg["passphrase"] = auto_pp
                            self._log("info", "sys", "已自动从游戏配置读取遥测口令。")
                    except Exception:
                        pass
                client = TelemetryClient(
                    self._cfg, lambda state, actions: self._on_frame(client, state, actions),
                    mock=bool(mock))
                self._client = client
            client.start()
            self._start_ptt_listener()
            return {"ok": True, "mode": self.get_state()["mode"]}

    def stop(self) -> dict:
        with self._lifecycle:
            with self._lock:
                client, self._client = self._client, None
                if self._actions:
                    self._actions.close()
                self._actions = None
                self._state = empty_state()
                if self._mobile is not None:
                    self._mobile.publish_snapshot(self._state)
                speech, self._speech = self._speech, self._new_speech()
                if client:
                    self._log("info", "sys", "遥测监听已停止。")
            if client:
                client.stop()
            self._stop_ptt_listener()
            speech.close()
            return {"ok": True, "mode": "disconnected"}

    def reload_config(self) -> dict:
        with self._lifecycle:
            try:
                cfg = _read_config(self.config_path)
            except (ValueError, OSError):
                self._log("warn", "sys", "配置读取失败，已保留原设置。")
                return {"ok": False, "message": "配置读取失败。"}
            with self._lock:
                old, self._cfg = self._cfg, cfg
                restart = self._client and any(
                    cfg.get(k) != old.get(k) for k in
                    ("telemetry_host", "telemetry_port", "passphrase", "controls"))
                mock = self._client.mock if self._client else False
                if cfg.get("alert_thresholds") != old.get("alert_thresholds"):
                    self._alerts.update_config(cfg.get("alert_thresholds"))
                speech = None
                if cfg.get("tts") != old.get("tts"):
                    speech, self._speech = self._speech, self._new_speech()
                    self._sfx.update_config(cfg.get("tts"))
                if cfg.get("controls") != old.get("controls"):
                    self._ptt = self._new_ptt()
            self._sync_mobile_bridge()
            if speech:
                speech.close()
            if restart:
                self.stop()
                self.start(mock=mock)
            elif self._client:
                self._start_ptt_listener()
            return {"ok": True}

    def clear_speech(self) -> dict:
        with self._lock:
            self._speech.clear_queue()
        self._log("info", "fast", "已停止当前播报并清空待播队列。")
        return {"ok": True, "message": "已停止当前播报并清空待播队列。"}

    def test_tts(self, text: str = "VerseCopilot 语音副驾系统自检正常。") -> dict:
        with self._lock:
            ok = self._speech.say(ai_brain.redact(str(text or ""), self._cfg), ttl=35, priority=0, interrupt_current=True)
            message = "测试语音已排队。" if ok else "语音已静音、设备不可用或队列已满。"
            self._log("info" if ok else "warn", "fast", message)
            return {"ok": ok, "message": message}

    def test_sfx(self, cue: str = "gpws") -> dict:
        ok = self._sfx.play(cue, force=True)
        return {"ok": ok, "message": f"音效 {cue} 已播放。" if ok else f"未找到音效文件 {cue}。"}

    def test_deepseek(self, api_key=None, base_url=None, model=None) -> dict:
        with self._lock:
            cfg = self._cfg
        configured_url = cfg.get("deepseek_base_url") or ai_brain.DEFAULT_URL
        if api_key is None and base_url and base_url.rstrip("/") != configured_url.rstrip("/"):
            return {"ok": False, "message": "更换地址时请同时提供对应的 API 凭据。"}
        result = ai_brain.test_connection(
            cfg.get("deepseek_api_key", "") if api_key is None else api_key,
            base_url or configured_url, model or cfg.get("deepseek_model") or ai_brain.DEFAULT_MODEL)
        self._log("ai" if result["ok"] else "warn", "ai", result["message"])
        return result

    def _perform(self, command, controller, issued_at):
        if command.name == "start_auto_landing":
            return self.start_auto_landing()
        if command.name == "cancel_auto_landing":
            return self.cancel_auto_landing()
        with self._lock:
            if (not self._fresh() or controller is not self._actions
                    or time.monotonic() - issued_at > 10):
                return {"ok": False, "message": "指令已过期或遥测连接已切换。"}
            if command.field:
                value = self._state.get(command.field)
                if value is None:
                    return {"ok": False, "message": "当前状态未知或正在切换，未执行。"}
                if value == command.desired:
                    if command.field == "landing_gear_down":
                        msg = "起落架已处于部署状态，机长。" if command.desired else "起落架已收起，飞行姿态正常。"
                    elif command.field == "lights_enabled":
                        msg = "外部照明阵列已经开启。" if command.desired else "外部照明已经关闭。"
                    else:
                        msg = "当前已处于指定状态，无需重复切换。"
                    return {"ok": True, "noop": True, "message": msg}
            pilot = self._state["pilot"]
        # Never hold the frame lock over an RPC or native input call.
        res = controller.trigger(command.name, player_initiated=True, pilot=pilot)
        if res.get("ok") and not res.get("simulated"):
            suppress_map = {
                "landing_gear_toggle": "gear",
                "ship_lights_toggle": "lights",
                "night_vision_on": "night_vision",
                "night_vision_off": "night_vision",
                "night_vision_toggle": "night_vision",
                "vtol_toggle": "vtol",
                "flight_ready": "engines",
            }
            if command.name in suppress_map:
                with self._lock:
                    self._alerts.suppress_state_announcement(suppress_map[command.name], 3.5)
            if command.field == "landing_gear_down":
                res["message"] = "起落架已部署，着陆姿态确认。" if command.desired else "起落架已收起，飞行姿态恢复。"
            elif command.field == "lights_enabled":
                res["message"] = "外部照明阵列已点亮。" if command.desired else "外部照明已关闭。"
        return res

    def ask_copilot(self, user_text: str) -> dict:
        toggle_res = self._try_voice_toggle(user_text)
        if toggle_res is not None:
            with self._lock:
                self._log("ai", "ai", toggle_res["reply"])
                if not toggle_res.get("silent"):
                    self._speech.say(toggle_res["reply"], ttl=60, priority=1)
                    for extra_line in (toggle_res.get("extra_speeches") or ()):
                        self._speech.say(extra_line, ttl=60, priority=2)
            return toggle_res
        with self._lock:
            cfg, controller = self._cfg, self._actions
            state = self.get_state()
            issued_at = time.monotonic()
        result = ai_brain.AIBrain(cfg).ask(
            user_text, state, lambda cmd: self._perform(cmd, controller, issued_at))
        with self._lock:
            if cfg is self._cfg and controller is self._actions:
                self._log("ai" if result["ok"] else "warn", "ai", result["reply"])
                self._speech.say(result["reply"], ttl=60, priority=1)
        return result

    def trigger_action(self, action_name: str) -> dict:
        with self._lock:
            controller = self._actions
            issued_at = time.monotonic()
        result = self._perform(ai_brain.Command(action_name), controller, issued_at)
        self._log("info" if result["ok"] else "warn", "action", result["message"])
        return result
