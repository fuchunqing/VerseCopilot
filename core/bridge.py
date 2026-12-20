"""Thread-safe PyWebView contract. Configuration is read-only in this package."""
from __future__ import annotations

from collections import deque
from copy import deepcopy
import ctypes
import json
import os
from pathlib import Path
import threading
import time

from . import ai_brain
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


def _read_config(path):
    if not path.is_file():
        return {}
    cfg = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(cfg, dict):
        raise ValueError("Invalid configuration")
    for section in ("controls", "tts", "alert_thresholds"):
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
        self._debrief = {
            "started_at": time.time(),
            "max_speed_mps": 0.0,
            "peak_g": 0.0,
            "min_shield_pct": None,
            "earned_uec": 0,
            "base_uec": None,
        }
        self._log("info", "sys", "副驾已就绪，请选择实机或模拟模式。")

    def _new_ptt(self):
        ctrl = self._cfg.get("controls", {})
        models_dir = self.config_path.resolve().parent / "models"
        return ai_brain.PushToTalk(
            model_path=ctrl.get("whisper_model") or "base",
            download_root=models_dir,
            input_device=ctrl.get("mic_device"),
        )

    def _start_ptt_listener(self):
        if os.name != "nt":
            return
        ctrl = self._cfg.get("controls", {})
        if ctrl.get("ptt_enabled", True) is False:
            self._ptt_status = "disabled"
            return
        keys = _parse_ptt_keys(ctrl.get("ptt_hotkey") or "V")
        if not keys:
            return
        self._stop_ptt_listener()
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

    def _stop_ptt_listener(self):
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
                        self._speech.say(
                            message,
                            ttl=3.5,
                            priority=0,
                            replace_same_priority=True,
                            interrupt_current=True,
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
            return state

    def start(self, mock: bool = False) -> dict:
        with self._lifecycle:
            if self._client and self._client.mock == bool(mock):
                return {"ok": True, "mode": self.get_state()["mode"]}
            if self._client:
                self.stop()
            with self._lock:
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
                    self._alerts = FastAlerts(cfg.get("alert_thresholds"))
                speech = None
                if cfg.get("tts") != old.get("tts"):
                    speech, self._speech = self._speech, self._new_speech()
                    self._sfx.update_config(cfg.get("tts"))
                if cfg.get("controls") != old.get("controls"):
                    self._ptt = self._new_ptt()
            if speech:
                speech.close()
            if restart:
                self.stop()
                self.start(mock=mock)
            elif self._client:
                self._start_ptt_listener()
            return {"ok": True}

    def test_tts(self, text: str = "VerseCopilot 语音副驾系统自检正常。") -> dict:
        with self._lock:
            ok = self._speech.say(ai_brain.redact(str(text or ""), self._cfg), ttl=15, priority=0, interrupt_current=True)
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
