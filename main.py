"""VerseCopilot — Star Citizen 5.0 Independent AI Voice Co-Pilot Desktop App.

Frontend & PyWebView host (no console window when packaged).
Automatically binds to `core.bridge.VerseBridge` once available, and falls back
to a built-in Mock bridge with the identical contract before the backend lands.
"""

from __future__ import annotations

import copy
import json
import math
import os
import sys

# Prevent OpenBLAS multi-thread arena allocation failures when Star Citizen uses most system RAM.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

APP_VERSION = "0.2.1"
APP_TITLE = "VerseCopilot // mobiGlas AI 副驾"


def resolve_app_root() -> Path:
    """Resolve runtime root for both source execution and PyInstaller frozen exe."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def resolve_ui_dir() -> Path:
    """Resolve bundled UI assets directory."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        meipass_ui = Path(getattr(sys, "_MEIPASS")) / "ui"
        if meipass_ui.is_dir():
            return meipass_ui
    return resolve_app_root() / "ui"


DEFAULT_CONFIG: dict[str, Any] = {
    "telemetry_host": "127.0.0.1",
    "telemetry_port": 2942,
    "passphrase": "",
    "deepseek_api_key": "",
    "deepseek_base_url": "https://api.deepseek.com",
    "deepseek_model": "deepseek-chat",
    "offline_fallback": True,
    "persona_prompt": (
        "你是星际公民 5.0 飞船的冷静专业 AI 副驾 VerseCopilot。"
        "用简短、清晰、有沉浸感的中文无线电口吻汇报飞船状态与异常，绝不废话；"
        "严禁执行或建议任何自动化战斗操作，所有控船动作仅在驾驶员语音明确下达指令后执行。"
    ),
    "tts": {
        "engine": "edge_tts",
        "voice_name": "zh-CN-XiaoyiNeural",
        "voice_fx": "titan_v2",
        "voice_rate": 190,
        "voice_volume": 0.9,
        "sfx_enabled": True,
        "sfx_volume": 0.7,
        "rwr_sfx_pack": "modern_digital",
        "offline_engine": "sapi5",
        "mute": False,
    },
    "alert_thresholds": {
        "landing_callouts_m": [100, 50, 40, 30, 20, 10, 5, 2],
        "shield_low_pct": 35,
        "shield_critical_pct": 15,
        "hydrogen_fuel_low_pct": 25,
        "quantum_fuel_low_pct": 20,
        "health_low_pct": 50,
        "countermeasure_low_count": 5,
        "cooldown_seconds": 5.0,
        "fast_refresh_ms": 100,
        "slow_refresh_ms": 1500,
        "urgent_health_interrupt": True,
        "suit_mode": "flight_suit",
        "rwr_style": "sc_copilot",
        "enable_landing_callouts": True,
        "enable_braking_alerts": True,
        "enable_shield_alerts": True,
        "enable_fuel_alerts": True,
        "enable_quantum_alerts": True,
        "enable_vitals_alerts": True,
        "enable_warning_lights": True,
        "enable_countermeasure_alerts": True,
        "enable_cabin_env_alerts": True,
        "enable_weapon_self_check": True,
        "enable_contract_alerts": True,
        "enable_ship_state_alerts": True,
        "enable_traffic_easter_egg": True,
        "easter_egg_every_seat": True,
        "enable_gear_check": True,
        "gear_check_every_seat": False,
    },
    "mobile_bridge": {
        "enabled": True,
        "port": 8787,
    },
    "auto_landing": {
        "enabled": True,
        "gear_deploy_alt_m": 80,
        "auto_engine_off": True,
    },
    "controls": {
        "ptt_enabled": True,
        "wake_mode": "ptt",
        "wake_words": "北辰, 副驾, 领航员, Jarvis",
        "ptt_hotkey": "V",
        "autoland_hotkey": "N",
        "ui_language": "zh",
        "recognition_language": "zh",
        "whisper_model": "base",
        "mic_device": None,
        "power_pips_hotkeys": {
            "weapons_inc": "F5",
            "thrusters_inc": "F6",
            "shields_inc": "F7",
            "reset_balance": "F8",
            "weapons_max": "Shift+F5",
            "thrusters_max": "Shift+F6",
            "shields_max": "Shift+F7",
        },
    },
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


class ConfigStore:
    """Thread-safe atomic reader/writer for VerseCopilot config.json."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()

    def load(self) -> dict[str, Any]:
        with self._lock:
            if not self.path.is_file():
                return copy.deepcopy(DEFAULT_CONFIG)
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8-sig"))
                if not isinstance(raw, dict):
                    return copy.deepcopy(DEFAULT_CONFIG)
                return _deep_merge(DEFAULT_CONFIG, raw)
            except (OSError, ValueError):
                return copy.deepcopy(DEFAULT_CONFIG)

    def save(self, data: dict[str, Any]) -> dict[str, Any]:
        merged = _deep_merge(DEFAULT_CONFIG, data if isinstance(data, dict) else {})
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps(merged, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            os.replace(tmp, self.path)
        return merged


class MockBridgeFallback:
    """Built-in Mock bridge implementing the exact core/bridge.py contract.

    Used automatically before Codex finishes `core/bridge.py`, so the UI is
    immediately interactive and testable with live animated telemetry.
    """

    def __init__(self, config_path: str | Path = "config.json") -> None:
        self.config_path = Path(config_path)
        self._store = ConfigStore(self.config_path)
        self._config = self._store.load()
        self._lock = threading.Lock()
        self._running = True
        self._mode = "mock"
        self._t0 = time.monotonic()
        self._logs: list[dict[str, str]] = [
            self._mk_log("info", "sys", "VerseCopilot mobiGlas 前端已就绪（UI Mock 演示模式）"),
            self._mk_log("info", "fast", "快通道零延迟规则引擎已待命，等待遥测流接入"),
        ]
        self._actions = [
            "landing_gear_toggle",
            "ship_lights_toggle",
            "flight_ready",
            "engines_toggle",
            "shields_toggle",
            "quantum_drive_toggle",
            "vtol_toggle",
            "doors_open_all",
            "doors_close_all",
        ]

    @staticmethod
    def _mk_log(level: str, source: str, message: str) -> dict[str, str]:
        return {
            "ts": time.strftime("%H:%M:%S"),
            "level": level,
            "source": source,
            "message": message,
        }

    def _append_log(self, level: str, source: str, message: str) -> None:
        with self._lock:
            self._logs.append(self._mk_log(level, source, message))
            if len(self._logs) > 50:
                self._logs = self._logs[-50:]

    def get_state(self) -> dict[str, Any]:
        with self._lock:
            running = self._running
            mode = self._mode
            cfg = self._config
            logs = list(self._logs)

        if not running:
            return {
                "connected": False,
                "mode": "disconnected",
                "status_text": "未连接",
                "altitude_m": 0.0,
                "speed_mps": 0.0,
                "shields": {"front": 100.0, "back": 100.0, "left": 100.0, "right": 100.0, "avg": 100.0},
                "fuel": {"hydrogen_pct": 100.0, "quantum_pct": 100.0},
                "vitals": {"health_pct": 100.0, "oxygen_pct": 100.0, "heart_rate": 72, "g_force": 1.0},
                "countermeasures": {"flares": 24, "noise": 8},
                "warnings": [],
                "ship_name": "Aegis Gladius (Standby)",
                "landing_gear_down": True,
                "recent_logs": logs,
                "available_actions": list(self._actions),
                "timestamp": time.time(),
            }

        dt = time.monotonic() - self._t0
        # Smooth realistic approach / flight oscillation
        alt = max(2.0, round(65.0 + 55.0 * math.sin(dt * 0.28), 1))
        speed = round(abs(118.0 + 62.0 * math.cos(dt * 0.35)), 1)
        s_front = round(max(12.0, min(100.0, 72.0 + 28.0 * math.sin(dt * 0.41))), 1)
        s_back = round(max(20.0, min(100.0, 88.0 + 10.0 * math.cos(dt * 0.25))), 1)
        s_left = round(max(18.0, min(100.0, 81.0 + 15.0 * math.sin(dt * 0.33 + 1.1))), 1)
        s_right = round(max(18.0, min(100.0, 79.0 + 16.0 * math.cos(dt * 0.29 + 0.7))), 1)
        s_avg = round((s_front + s_back + s_left + s_right) / 4.0, 1)

        h_fuel = round(max(12.0, 68.0 - (dt * 0.25) % 52.0), 1)
        q_fuel = round(max(15.0, 82.0 - (dt * 0.12) % 40.0), 1)
        health = 96.0
        oxygen = 98.5
        hr = int(76 + 14 * abs(math.sin(dt * 0.4)))
        g_force = round(1.0 + 2.1 * abs(math.sin(dt * 0.52)), 2)
        flares = max(2, 16 - int(dt / 9) % 14)
        noise = 6

        th = cfg.get("alert_thresholds", {})
        warnings: list[str] = []
        if s_avg <= float(th.get("shield_critical_pct", 15)):
            warnings.append("SHIELD_CRITICAL")
        elif s_avg <= float(th.get("shield_low_pct", 35)) or s_front <= float(th.get("shield_low_pct", 35)):
            warnings.append("SHIELD_LOW")
        if h_fuel <= float(th.get("hydrogen_fuel_low_pct", 25)):
            warnings.append("HYDROGEN_LOW")
        if q_fuel <= float(th.get("quantum_fuel_low_pct", 20)):
            warnings.append("QUANTUM_LOW")
        if flares <= int(th.get("countermeasure_low_count", 5)):
            warnings.append("FLARES_LOW")
        if alt <= 30.0:
            warnings.append("LOW_ALTITUDE")

        return {
            "connected": True,
            "mode": mode,
            "status_text": "模拟模式 (Mock)" if mode == "mock" else "已连接 (Live)",
            "altitude_m": alt,
            "speed_mps": speed,
            "shields": {
                "front": s_front,
                "back": s_back,
                "left": s_left,
                "right": s_right,
                "avg": s_avg,
            },
            "fuel": {"hydrogen_pct": h_fuel, "quantum_pct": q_fuel},
            "vitals": {
                "health_pct": health,
                "oxygen_pct": oxygen,
                "heart_rate": hr,
                "g_force": g_force,
            },
            "countermeasures": {"flares": flares, "noise": noise},
            "warnings": warnings,
            "ship_name": "Anvil F7C Hornet Mk II (Mock)",
            "landing_gear_down": alt < 40.0,
            "recent_logs": logs,
            "available_actions": list(self._actions),
            "timestamp": time.time(),
        }

    def start(self, mock: bool = False) -> dict[str, Any]:
        with self._lock:
            self._running = True
            self._mode = "mock" if mock else "mock"
        if not mock:
            self._append_log("warn", "sys", "core/bridge.py 尚未就绪，已自动保持 Mock 演示模式")
        else:
            self._append_log("info", "sys", "已启动 Mock 遥测模拟流（20Hz 虚拟数据）")
        return {"ok": True, "mode": self._mode}

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._running = False
            self._mode = "disconnected"
        self._append_log("info", "sys", "遥测监听已停止")
        return {"ok": True}

    def reload_config(self) -> dict[str, Any]:
        with self._lock:
            self._config = self._store.load()
        return {"ok": True}

    def test_tts(self, text: str = "VerseCopilot 语音副驾系统自检正常。") -> dict[str, Any]:
        self._append_log("info", "fast", f"[TTS 测试] {text}")
        return {"ok": True, "message": "已写入测试播报（Mock 模式）"}

    def test_deepseek(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        cfg = self._store.load()
        key = (api_key if api_key is not None else cfg.get("deepseek_api_key", "")).strip()
        url_base = (base_url or cfg.get("deepseek_base_url") or "https://api.deepseek.com").rstrip("/")
        mdl = (model or cfg.get("deepseek_model") or "deepseek-chat").strip()
        if not key:
            return {"ok": False, "message": "请先填写 DeepSeek API Key", "model": mdl}

        req = urllib.request.Request(
            f"{url_base}/models",
            headers={
                "Authorization": f"Bearer {key}",
                "Accept": "application/json",
                "User-Agent": f"VerseCopilot/{APP_VERSION}",
            },
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=12.0) as resp:
                status = getattr(resp, "status", 200)
                if 200 <= status < 300:
                    self._append_log("ai", "ai", f"DeepSeek API 连通测试成功（模型：{mdl}）")
                    return {"ok": True, "message": f"连通正常（HTTP {status}）", "model": mdl}
                return {"ok": False, "message": f"接口返回异常状态 HTTP {status}", "model": mdl}
        except urllib.error.HTTPError as exc:
            code = getattr(exc, "code", 0)
            msg = "API Key 鉴权失败（HTTP 401）" if code == 401 else f"接口请求失败（HTTP {code}）"
            self._append_log("warn", "ai", f"DeepSeek 连通测试失败：{msg}")
            return {"ok": False, "message": msg, "model": mdl}
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            msg = f"网络连接失败（{type(exc).__name__}）"
            self._append_log("warn", "ai", f"DeepSeek 连通测试失败：{msg}")
            return {"ok": False, "message": msg, "model": mdl}

    def ask_copilot(self, user_text: str) -> dict[str, Any]:
        q = str(user_text or "").strip()
        if not q:
            return {"ok": False, "reply": "", "actions_executed": []}
        self._append_log("info", "ai", f"驾驶员：{q}")
        reply = f"收到指令「{q}」。当前处于 UI Mock 模式，待 core/bridge.py 就绪后将接入完整 DeepSeek 慢通道。"
        self._append_log("ai", "ai", f"副驾：{reply}")
        return {"ok": True, "reply": reply, "actions_executed": []}

    def trigger_action(self, action_name: str) -> dict[str, Any]:
        name = str(action_name or "").strip()
        self._append_log("info", "action", f"[玩家主动触发] {name}（Mock 演练）")
        return {"ok": True, "message": f"已模拟执行非战斗动作：{name}"}


class VerseCopilotAPI:
    """JS-to-Python bridge exposed to PyWebView."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.config_path = root / "config.json"
        self.config_store = ConfigStore(self.config_path)
        self.bridge, self.backend_source = self._init_bridge()

    def _init_bridge(self) -> tuple[Any, str]:
        if str(self.root) not in sys.path:
            sys.path.insert(0, str(self.root))
        try:
            from core.bridge import VerseBridge  # type: ignore

            bridge = VerseBridge(config_path=self.config_path)
            return bridge, "core.bridge"
        except Exception:
            return MockBridgeFallback(config_path=self.config_path), "ui_mock_fallback"

    def get_meta(self) -> dict[str, Any]:
        custom_voices = []
        try:
            from core.custom_voices import list_custom_voices
            custom_voices = list_custom_voices(self.root)
        except Exception:
            custom_voices = []
        return {
            "version": APP_VERSION,
            "backend_source": self.backend_source,
            "config_path": str(self.config_path),
            "app_root": str(self.root),
            "soft_v2": (
                (self.root / "SoftVoice" / "SoftVoice.exe").is_file()
                or (self.root / "personal" / "SoftVoice" / "SoftVoice.exe").is_file()
            ),
            "beichen_1978_v2": (
                (self.root / "Beichen" / "Beichen.exe").is_file()
                or (self.root / "personal" / "Beichen" / "Beichen.exe").is_file()
                or Path(r"Beichen\Beichen.exe").is_file()
            ),
            "custom_voices": custom_voices,
        }

    def list_custom_voices(self) -> list[dict[str, Any]]:
        try:
            from core.custom_voices import list_custom_voices
            return list_custom_voices(self.root)
        except Exception:
            return []

    def import_custom_voice(self) -> dict[str, Any]:
        """Open file picker for compliant .vcvoice.zip / .zip / .exe voice packs and install to voices/."""
        selected = ""
        try:
            import webview  # type: ignore
            if webview.windows:
                files = webview.windows[0].create_file_dialog(
                    webview.OPEN_DIALOG,
                    allow_multiple=False,
                    file_types=("VerseCopilot Voice Pack (*.vcvoice.zip;*.zip;*.exe)", "All files (*.*)"),
                )
                if files:
                    selected = str(files[0])
        except Exception:
            selected = ""
        if not selected:
            try:
                import tkinter as tk
                from tkinter import filedialog
                root_tk = tk.Tk()
                root_tk.withdraw()
                selected = filedialog.askopenfilename(
                    title="选择自定义音色包 (.vcvoice.zip / .zip / .exe)",
                    filetypes=[("VerseCopilot Voice Pack", "*.vcvoice.zip *.zip *.exe")],
                ) or ""
                root_tk.destroy()
            except Exception:
                selected = ""
        if not selected:
            return {"ok": False, "cancelled": True, "error": "已取消选择。"}
        try:
            from core.custom_voices import import_custom_voice_package
            return import_custom_voice_package(self.root, selected)
        except Exception as exc:
            return {"ok": False, "error": f"导入异常：{exc}"}

    def get_config(self) -> dict[str, Any]:
        return self.config_store.load()

    def save_config(self, config_data: dict[str, Any]) -> dict[str, Any]:
        saved = self.config_store.save(config_data)
        try:
            self.bridge.reload_config()
        except Exception:
            pass
        return {"ok": True, "config": saved}

    def get_state(self) -> dict[str, Any]:
        state = self.bridge.get_state()
        if isinstance(state, dict):
            state.setdefault("backend_source", self.backend_source)
        return state

    def start_telemetry(self, mock: bool = False) -> dict[str, Any]:
        return self.bridge.start(mock=bool(mock))

    def stop_telemetry(self) -> dict[str, Any]:
        return self.bridge.stop()

    def clear_speech(self) -> dict[str, Any]:
        fn = getattr(self.bridge, "clear_speech", None)
        return fn() if callable(fn) else {"ok": True, "message": "已清空待播队列。"}

    def test_tts(self, text: str = "VerseCopilot 语音副驾系统自检正常。") -> dict[str, Any]:
        return self.bridge.test_tts(text=text)

    def test_sfx(self, cue: str = "gpws") -> dict[str, Any]:
        fn = getattr(self.bridge, "test_sfx", None)
        return fn(cue) if callable(fn) else {"ok": False, "message": "当前模拟模式不支持音效试听。"}

    def test_deepseek(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        return self.bridge.test_deepseek(api_key=api_key, base_url=base_url, model=model)

    def ask_copilot(self, user_text: str) -> dict[str, Any]:
        return self.bridge.ask_copilot(user_text)

    def trigger_action(self, action_name: str) -> dict[str, Any]:
        return self.bridge.trigger_action(action_name)

    def ptt_press(self) -> dict[str, Any]:
        fn = getattr(self.bridge, "ptt_press", None)
        return fn() if callable(fn) else {"ok": False, "status": "unavailable"}

    def ptt_release(self) -> dict[str, Any]:
        fn = getattr(self.bridge, "ptt_release", None)
        return fn() if callable(fn) else {"ok": False, "text": ""}

    def list_microphones(self) -> list[dict[str, Any]]:
        fn = getattr(self.bridge, "list_microphones", None)
        return fn() if callable(fn) else []

    def get_mobile_bridge_info(self) -> dict[str, Any]:
        fn = getattr(self.bridge, "get_mobile_bridge_info", None)
        return fn() if callable(fn) else {"running": False, "port": 8787, "pairing_code": "", "urls": [], "clients": 0}

    def apply_toggle(self, key: str, value: bool) -> dict[str, Any]:
        fn = getattr(self.bridge, "apply_toggle", None)
        return fn(key, value) if callable(fn) else {"ok": False}

    def start_auto_landing(self) -> dict[str, Any]:
        fn = getattr(self.bridge, "start_auto_landing", None)
        if callable(fn):
            res = fn()
            if res.get("ok") and res.get("message") and hasattr(self.bridge, "_speech"):
                try:
                    self.bridge._speech.say(res["message"], ttl=30, priority=1)
                except Exception:
                    pass
            return res
        return {"ok": False, "message": "当前模拟模式不支持辅助降落程序。"}

    def cancel_auto_landing(self) -> dict[str, Any]:
        fn = getattr(self.bridge, "cancel_auto_landing", None)
        if callable(fn):
            res = fn()
            if res.get("ok") and res.get("message") and hasattr(self.bridge, "_speech"):
                try:
                    self.bridge._speech.say(res["message"], ttl=20, priority=1)
                except Exception:
                    pass
            return res
        return {"ok": False, "message": "当前模拟模式不支持辅助降落程序。"}

    def get_starbox_plugin_status(self) -> dict[str, Any]:
        try:
            from core.mobile_bridge import get_starbox_plugin_status
            return get_starbox_plugin_status(self.root)
        except Exception as exc:
            return {"installed": False, "local_version": "", "apk_path": "", "apk_size_mb": 0.0, "error": str(exc)}

    def check_starbox_update(self) -> dict[str, Any]:
        try:
            from core.mobile_bridge import check_starbox_update
            return check_starbox_update(self.root)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def download_starbox_apk(self, url: str = "", version: str = "") -> dict[str, Any]:
        try:
            from core.mobile_bridge import download_starbox_apk
            return download_starbox_apk(self.root, url=url, version=version)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def stage_starbox_desktop(self):
        from core.integrations.starbox.desktop import stage
        try:
            return stage(self.root)
        except Exception as exc:
            return {"ok": False, "error": type(exc).__name__}

    def launch_original_starbox(self) -> dict[str, Any]:
        """Release built-in port 8787 and optionally launch user's local original StarBox bridge if installed."""
        import subprocess
        # First disable built-in mobile bridge so port 8787 is completely free for original StarBox.
        cfg = self.config_store.load()
        cfg.setdefault("mobile_bridge", {})["enabled"] = False
        self.save_config(cfg)
        candidates = (
            self.root / "plugins" / "StarBox" / "②-一键启动桥接-双击运行.bat",
            self.root / "plugins" / "StarBox" / "core" / "start-mfd.bat",
            Path(r"plugins\StarBox\②-一键启动桥接-双击运行.bat"),
            Path(r"plugins\StarBox\core\start-mfd.bat"),
        )
        for bat in candidates:
            if bat.is_file():
                try:
                    subprocess.Popen(["cmd", "/c", "start", "", str(bat)], cwd=str(bat.parent))
                    return {"ok": True, "launched": True, "message": f"已释放 8787 端口并启动原版星盒桥接：{bat.name}"}
                except OSError as exc:
                    return {"ok": False, "launched": False, "message": f"已释放 8787 端口，但启动原版桥接失败：{exc}"}
        return {
            "ok": True,
            "launched": False,
            "message": "已切换为原版星盒模式并释放 8787 端口，现在可直接运行你自己的原版星盒桥接脚本。",
        }

    def get_asr_models_status(self) -> dict[str, Any]:
        """Inspect locally downloaded open-source Faster-Whisper ASR models in models/."""
        models_dir = self.root / "models"
        catalog = {
            "base": {
                "repo": "Systran/faster-whisper",
                "hf_dir": "models--Systran--faster-whisper-base",
                "label": "中文 / 多语基础模型 (base)",
                "size_hint": "~145 MB",
            },
            "tiny.en": {
                "repo": "Systran/faster-whisper",
                "hf_dir": "models--Systran--faster-whisper-tiny.en",
                "label": "English 超轻量极速模型 (tiny.en)",
                "size_hint": "~75 MB",
            },
            "base.en": {
                "repo": "Systran/faster-whisper",
                "hf_dir": "models--Systran--faster-whisper-base.en",
                "label": "English 均衡推荐模型 (base.en)",
                "size_hint": "~145 MB",
            },
            "small.en": {
                "repo": "Systran/faster-whisper",
                "hf_dir": "models--Systran--faster-whisper-small.en",
                "label": "English 高精度口音模型 (small.en)",
                "size_hint": "~480 MB",
            },
        }
        out: dict[str, Any] = {}
        for key, meta in catalog.items():
            direct_dir = models_dir / key
            hf_dir = models_dir / meta["hf_dir"]
            installed = False
            size_mb = 0.0
            for cand in (direct_dir, hf_dir):
                if cand.is_dir():
                    bins = list(cand.rglob("model.bin"))
                    if bins:
                        installed = True
                        total = sum(p.stat().st_size for p in cand.rglob("*") if p.is_file())
                        size_mb = round(total / (1024 * 1024), 1)
                        break
            out[key] = {
                "installed": installed,
                "size_mb": size_mb,
                "size_hint": meta["size_hint"],
                "repo": meta["repo"],
                "label": meta["label"],
            }
        return {"ok": True, "models_dir": str(models_dir), "models": out}

    def download_asr_model(self, model_name: str = "base.en") -> dict[str, Any]:
        """On-demand download open-source Faster-Whisper model into local models/ directory."""
        name = str(model_name or "").strip()
        if name not in ("base", "base.en", "tiny", "tiny.en", "small", "small.en"):
            return {"ok": False, "error": f"不支持的模型名称：{name}"}
        models_dir = self.root / "models"
        models_dir.mkdir(parents=True, exist_ok=True)
        target_dir = models_dir / name
        try:
            from faster_whisper import download_model  # type: ignore
            download_model(name, output_dir=str(target_dir))
            total = sum(p.stat().st_size for p in target_dir.rglob("*") if p.is_file())
            size_mb = round(total / (1024 * 1024), 1)
            return {"ok": True, "model": name, "size_mb": size_mb, "path": str(target_dir)}
        except Exception as exc:
            return {"ok": False, "model": name, "error": f"下载失败：{exc}"}

    def try_rebind_backend(self) -> dict[str, Any]:
        """Attempt to bind to real core.bridge.VerseBridge without restarting UI."""
        if self.backend_source == "core.bridge":
            return {"ok": True, "backend_source": self.backend_source}
        new_bridge, source = self._init_bridge()
        if source == "core.bridge":
            try:
                self.bridge.stop()
            except Exception:
                pass
            self.bridge = new_bridge
            self.backend_source = source
            return {"ok": True, "backend_source": source}
        return {"ok": False, "backend_source": self.backend_source}


def main() -> int:
    root = resolve_app_root()
    ui_dir = resolve_ui_dir()
    index_html = ui_dir / "index.html"
    api = VerseCopilotAPI(root)

    try:
        import webview  # type: ignore
    except ImportError:
        sys.stderr.write(
            "PyWebView 未安装。请运行: py -3 -m pip install pywebview\n"
        )
        return 1

    window = webview.create_window(
        title=APP_TITLE,
        url=index_html.as_uri(),
        js_api=api,
        width=1240,
        height=820,
        min_size=(980, 680),
        background_color="#030707",
        text_select=False,
    )

    def _on_closed() -> None:
        try:
            api.stop_telemetry()
        except Exception:
            pass

    window.events.closed += _on_closed
    webview.start(debug=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
