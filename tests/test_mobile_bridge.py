"""Unit tests for VerseCopilot StarBox-compatible mobile bridge."""
from __future__ import annotations

import hashlib
import hmac
import http.client
import io
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest import mock
from urllib.parse import urlencode

from core.mobile_bridge import (
    DEFAULT_ALERT_TOGGLES,
    MobileBridgeServer,
    check_starbox_update,
    download_starbox_apk,
    find_sc_passphrase,
    get_starbox_plugin_status,
)


def _request(
    port: int,
    method: str,
    path: str,
    body: dict | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict | str]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=4.0)
    try:
        hdrs = dict(headers or {})
        raw = None
        if body is not None:
            raw = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        conn.request(method, path, body=raw, headers=hdrs)
        resp = conn.getresponse()
        data = resp.read().decode("utf-8", errors="replace")
        ctype = resp.getheader("Content-Type") or ""
        if "application/json" in ctype:
            return resp.status, json.loads(data)
        return resp.status, data
    finally:
        conn.close()


class TestMobileBridge(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.triggered: list[str] = []
        self.commands: list[str] = []
        self.config: dict = {
            "passphrase": "SUPER_SECRET_SC_PASSPHRASE",
            "deepseek_api_key": "sk-secret-deepseek-key-12345",
            "tts": {"mute": False, "sfx_enabled": True, "voice_name": "zh-CN-XiaoyiNeural"},
            "alert_thresholds": dict(DEFAULT_ALERT_TOGGLES),
        }
        self.state: dict = {
            "connected": True,
            "mode": "live",
            "status_text": "已连接 (Live)",
            "ship_name": "Anvil F7C Hornet Mk II",
            "altitude_m": 120.5,
            "sea_altitude_m": 450.0,
            "speed_mps": 88.2,
            "vertical_speed_mps": -3.4,
            "hull_health_pct": 94.0,
            "shields": {"front": 90.0, "back": 85.0, "left": 88.0, "right": 92.0, "avg": 88.8},
            "fuel": {"hydrogen_pct": 76.0, "quantum_pct": 64.0},
            "boost": {"engaged": False, "reserves_pct": 95.0, "critical": False},
            "vitals": {"health_pct": 100.0, "oxygen_pct": 99.0, "heart_rate": 78.0, "g_force": 1.1},
            "countermeasures": {"flares": 12, "noise": 6},
            "weapons": {"preset": "Default", "total": 2, "ready": 2, "names": ["CF-337", "CF-337"]},
            "warnings": [],
            "landing_gear_down": False,
            "vtol_deployed": False,
            "powerplants_on": True,
            "engines_powered": True,
            "shields_powered": True,
            "lights_enabled": False,
            "master_mode": "scm",
            "master_mode_spooled": True,
            "flight_settings": {"coupled": True, "cruise": False},
            "location_name": "Orison",
            "jurisdiction": "Crusader",
        }

        def apply_toggle(key: str, value: bool) -> None:
            if key == "mute":
                self.config["tts"]["mute"] = value
            elif key == "sfx":
                self.config["tts"]["sfx_enabled"] = value
            elif key == "all_alerts":
                for k in list(self.config["alert_thresholds"].keys()):
                    if k.startswith("enable_"):
                        self.config["alert_thresholds"][k] = value
            elif key.startswith("enable_"):
                self.config["alert_thresholds"][key] = value

        def trigger_action(action_name: str) -> dict:
            self.triggered.append(action_name)
            return {"ok": True, "message": f"语音确认：{action_name} 已执行。"}

        def ask_copilot(text: str) -> dict:
            self.commands.append(text)
            return {"ok": True, "reply": f"收到：{text}"}

        self.bridge = MobileBridgeServer(
            app_root=self.root,
            get_state=lambda: dict(self.state),
            get_config=lambda: self.config,
            apply_toggle=apply_toggle,
            trigger_action=trigger_action,
            ask_copilot=ask_copilot,
            port=0,
        )
        info = self.bridge.start()
        self.assertTrue(info["running"])
        self.port = info["port"]

    def tearDown(self) -> None:
        self.bridge.stop()
        self._tmp.cleanup()

    def test_persistent_secrets_and_info(self) -> None:
        info = self.bridge.info()
        self.assertRegex(info["pairing_code"], r"^\d{6}$")
        self.assertRegex(self.bridge.device_token, r"^[0-9a-f]{32}$")
        self.assertTrue((self.root / ".pairing").is_file())
        self.assertTrue((self.root / ".device-token").is_file())

        # New instance at same app_root reloads identical secrets
        second = MobileBridgeServer(
            app_root=self.root,
            get_state=lambda: {},
            get_config=lambda: {},
            apply_toggle=lambda k, v: None,
            trigger_action=lambda a: {"ok": True},
            ask_copilot=lambda t: {"ok": True, "reply": ""},
            port=0,
        )
        self.assertEqual(second.pairing_code, self.bridge.pairing_code)
        self.assertEqual(second.device_token, self.bridge.device_token)

    def test_hello_hmac_and_bad_nonce(self) -> None:
        nonce = "abcDEF_123456-xyz"
        status, data = _request(self.port, "GET", f"/api/hello?nonce={nonce}")
        self.assertEqual(status, 200)
        self.assertEqual(data["mfd"], "starbox")
        self.assertEqual(data["version"], "0.2.0-vc")
        expected = hmac.new(
            self.bridge.device_token.encode("utf-8"),
            nonce.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        self.assertEqual(data["proof"], expected)

        status_bad, _ = _request(self.port, "GET", "/api/hello?nonce=short")
        self.assertEqual(status_bad, 400)

    def test_pair_and_rate_limiting(self) -> None:
        # 8 wrong attempts -> 401, 9th -> 429
        for _ in range(8):
            st, data = _request(self.port, "POST", "/api/pair", {"code": "000000"})
            self.assertEqual(st, 401)
            self.assertFalse(data["ok"])

        st_blocked, data_blocked = _request(
            self.port, "POST", "/api/pair", {"code": self.bridge.pairing_code}
        )
        self.assertEqual(st_blocked, 429)
        self.assertEqual(data_blocked["error"], "too many attempts")

        # Clear throttle and verify valid pairing returns device token
        self.bridge._clear_pair_failures("127.0.0.1")
        st_ok, data_ok = _request(
            self.port, "POST", "/api/pair", {"code": self.bridge.pairing_code}
        )
        self.assertEqual(st_ok, 200)
        self.assertTrue(data_ok["ok"])
        self.assertEqual(data_ok["token"], self.bridge.device_token)

    def test_unauthorized_rejection_and_status_discovery(self) -> None:
        # Unauthed /api/status returns discovery stub
        st, stub = _request(self.port, "GET", "/api/status")
        self.assertEqual(st, 200)
        self.assertTrue(stub["authRequired"])
        self.assertNotIn("actionKeys", stub)

        # Authed /api/status returns full status
        hdr = {"X-MFD-Token": self.bridge.device_token}
        st_a, full = _request(self.port, "GET", "/api/status", headers=hdr)
        self.assertEqual(st_a, 200)
        self.assertIn("actionKeys", full)
        self.assertTrue(full["connected"])

        # Protected endpoints reject unauthenticated requests with 401
        for method, path, body in (
            ("GET", "/api/actions", None),
            ("GET", "/api/vc/config", None),
            ("GET", "/events", None),
            ("POST", "/api/trigger", {"action": "landing_gear_toggle"}),
            ("POST", "/api/vc/toggle", {"key": "mute", "value": True}),
            ("POST", "/api/vc/command", {"text": "汇报状态"}),
        ):
            code, payload = _request(self.port, method, path, body)
            self.assertEqual(code, 401, f"{method} {path} should return 401")
            self.assertTrue(payload.get("authRequired"))

    def test_vc_config_redacts_secrets(self) -> None:
        hdr = {"X-MFD-Token": self.bridge.device_token}
        st, data = _request(self.port, "GET", "/api/vc/config", headers=hdr)
        self.assertEqual(st, 200)
        self.assertTrue(data["ok"])
        raw_str = json.dumps(data)
        self.assertNotIn("SUPER_SECRET_SC_PASSPHRASE", raw_str)
        self.assertNotIn("sk-secret-deepseek-key", raw_str)
        self.assertNotIn("passphrase", data)
        self.assertNotIn("deepseek_api_key", data)
        self.assertEqual(data["tts"], {"mute": False, "sfx_enabled": True})
        self.assertGreaterEqual(len(data["alert_thresholds"]), 12)
        for k in DEFAULT_ALERT_TOGGLES:
            self.assertIn(k, data["alert_thresholds"])

    def test_vc_toggle_updates_and_validates(self) -> None:
        hdr = {"X-MFD-Token": self.bridge.pairing_code}  # Pairing code also works as token
        st, d1 = _request(self.port, "POST", "/api/vc/toggle", {"key": "mute", "value": True}, hdr)
        self.assertEqual(st, 200)
        self.assertTrue(d1["tts"]["mute"])

        st, d2 = _request(self.port, "POST", "/api/vc/toggle", {"key": "sfx", "value": False}, hdr)
        self.assertEqual(st, 200)
        self.assertFalse(d2["tts"]["sfx_enabled"])

        st, d3 = _request(
            self.port, "POST", "/api/vc/toggle", {"key": "all_alerts", "value": False}, hdr
        )
        self.assertEqual(st, 200)
        self.assertTrue(all(v is False for v in d3["alert_thresholds"].values()))

        st, d4 = _request(
            self.port,
            "POST",
            "/api/vc/toggle",
            {"key": "enable_shield_alerts", "value": True},
            hdr,
        )
        self.assertEqual(st, 200)
        self.assertTrue(d4["alert_thresholds"]["enable_shield_alerts"])

        # Invalid key / non-bool value rejected
        st_bad1, _ = _request(
            self.port, "POST", "/api/vc/toggle", {"key": "passphrase", "value": True}, hdr
        )
        self.assertEqual(st_bad1, 400)
        st_bad2, _ = _request(
            self.port, "POST", "/api/vc/toggle", {"key": "mute", "value": "yes"}, hdr
        )
        self.assertEqual(st_bad2, 400)

    def test_trigger_blocks_combat_and_allows_safe(self) -> None:
        hdr = {"X-MFD-Token": self.bridge.device_token}

        # Combat, countermeasure, self-destruct, eject, and unknown actions MUST be blocked
        blocked_inputs = [
            {"action": "v_weapon_fire"},
            {"action": "fire_missiles"},
            {"action": "launch_decoy"},
            {"action": "countermeasure_noise"},
            {"key": "decoy"},
            {"key": "noise"},
            {"action": "v_self_destruct"},
            {"action": "eject"},
            {"action": "weapons_max"},
            {"action": "unknown_hack_action"},
        ]
        for payload in blocked_inputs:
            st, res = _request(self.port, "POST", "/api/trigger", payload, hdr)
            self.assertEqual(st, 403, f"Expected 403 for {payload}")
            self.assertFalse(res["ok"])
        self.assertEqual(self.triggered, [])

        # Safe non-combat actions allowed (canonical, StarBox key, official engine alias)
        for payload, expected in (
            ({"action": "landing_gear_toggle"}, "landing_gear_toggle"),
            ({"key": "gear"}, "landing_gear_toggle"),
            ({"action": "v_vtol_toggle"}, "vtol_toggle"),
            ({"key": "power_master"}, "power_toggle"),
        ):
            st, res = _request(self.port, "POST", "/api/trigger", payload, hdr)
            self.assertEqual(st, 200, f"Expected 200 for {payload}")
            self.assertTrue(res["ok"])
            self.assertEqual(res["action"], expected)
            self.assertEqual(res["status"], "TRIGGER_GAME_ACTION_STATUS_OK")
            self.assertIn("语音确认", res["message"])

        self.assertEqual(
            self.triggered,
            ["landing_gear_toggle", "landing_gear_toggle", "vtol_toggle", "power_toggle"],
        )

    def test_vc_command_and_static_pwa(self) -> None:
        hdr = {"X-MFD-Token": self.bridge.device_token}
        st, res = _request(self.port, "POST", "/api/vc/command", {"text": "放下起落架"}, hdr)
        self.assertEqual(st, 200)
        self.assertTrue(res["ok"])
        self.assertEqual(res["reply"], "收到：放下起落架")
        self.assertEqual(self.commands, ["放下起落架"])

        st_html, html = _request(self.port, "GET", "/")
        self.assertEqual(st_html, 200)
        self.assertIn("VERSECOPILOT", html)
        self.assertIn("仪表盘", html)
        self.assertIn("语音开关", html)
        self.assertIn("控船面板", html)

    def test_starbox_actor_roles(self):
        from proto.sc.game.telemetry.v1 import api_pb2
        from core.mobile_bridge import _wire_frame
        for loc, role in ((1,0), (3,1), (3,2), (2,0), (1,0)):
            x = api_pb2.TelemetryStreamResponse()
            x.actor.state.locomotion = loc
            x.actor.state.crew_role = role
            if role:
                x.vehicle.state.flight.SetInParent()
            frame = _wire_frame(x, {})
            self.assertEqual(frame["actor"]["state"]["locomotion"].split("STATE_")[1],
                             ["", "ON_FOOT", "EVA", "SEATED"][loc])
            self.assertEqual(frame["actor"]["state"]["crewRole"].split("ROLE_")[1],
                             ["UNSPECIFIED","PILOT","GUNNER"][role])
            if role:
                self.assertEqual(frame["vehicle"]["state"]["_flight"], "flight")
            else:
                self.assertIsNone(frame["vehicle"])

    def test_starbox_ship_routes(self):
        from core.mobile_bridge import _ships
        hdr = {"X-MFD-Token": self.bridge.device_token}
        for k,v in _ships().items():
            if v.get("image"):
                break
        st, info = _request(self.port,"GET","/api/ship-info?cls="+k,headers=hdr)
        self.assertEqual((st, info["id"]), (200,k))
        with mock.patch("core.integrations.starbox.server._ship_image",side_effect=OSError()):
            self.assertEqual(_request(self.port,"GET","/api/ship-image?cls="+k,headers=hdr)[0],502)
        self.assertEqual(_request(self.port,"GET","/api/ship-image",headers=hdr)[0],404)

    def test_no_internal_state_on_initial_frame(self):
        self.state["internal_data"] = "private"
        self.assertNotIn("internal_data", self.bridge._current_snapshot())

    def test_sse_events_and_publish_snapshot(self) -> None:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=4.0)
        try:
            q = urlencode({"token": self.bridge.device_token})
            conn.request("GET", f"/events?{q}")
            resp = conn.getresponse()
            self.assertEqual(resp.status, 200)
            self.assertIn("text/event-stream", resp.getheader("Content-Type") or "")

            # Read initial retry + status + frame events
            chunks = []
            for _ in range(12):
                line = resp.readline().decode("utf-8", errors="replace")
                chunks.append(line)
                joined = "".join(chunks)
                if "event: status\n" in joined and "event: frame\n" in joined and joined.endswith("\n\n"):
                    break
            text = "".join(chunks)
            self.assertIn("event: status", text)
            self.assertIn("event: frame", text)

            # Parse frame payload
            for block in text.split("\n\n"):
                if block.startswith("event: frame\n"):
                    data_line = block.split("data: ", 1)[1]
                    ev = json.loads(data_line)
                    self.assertIn("vc", ev)
                    self.assertIn("frame", ev)
                    for k in ("vehicle", "actor", "weapons", "connected", "mode"):
                        self.assertIn(k, ev["frame"])
                    break
            else:
                self.fail("Did not receive initial frame event")

            # Push a new snapshot after throttle window
            time.sleep(0.12)
            updated = dict(self.state, altitude_m=42.0)
            threading.Thread(target=self.bridge.publish_snapshot, args=(updated,), daemon=True).start()

            pushed = []
            for _ in range(6):
                line = resp.readline().decode("utf-8", errors="replace")
                pushed.append(line)
                if "".join(pushed).endswith("\n\n"):
                    break
            pushed_text = "".join(pushed)
            self.assertIn("42.0", pushed_text)
        finally:
            conn.close()

    def test_find_sc_passphrase(self) -> None:
        xml_file = self.root / "attributes.xml"
        xml_file.write_text(
            '<Attributes Version="31">'
            '<Attr name="GameTelemetryPassphrase" value="TEST-PASS-9988"/>'
            "</Attributes>",
            encoding="utf-8",
        )
        found = find_sc_passphrase(extra_paths=[xml_file])
        self.assertEqual(found, "TEST-PASS-9988")

    def test_starbox_plugin_status_and_apk_serving(self) -> None:
        # Initially not installed in temp app_root
        st0 = get_starbox_plugin_status(self.root)
        self.assertFalse(st0["installed"])
        self.assertEqual(st0["local_version"], "")

        # Install a synthetic APK + version.json under plugins/StarBox
        pdir = self.root / "plugins" / "StarBox"
        pdir.mkdir(parents=True, exist_ok=True)
        apk_bytes = b"PK\x03\x04fake-starbox-apk-payload"
        (pdir / "StarBox.apk").write_bytes(apk_bytes)
        (pdir / "version.json").write_text(
            json.dumps({"version": "1.6.1", "tag": "v1.6.1", "downloaded_at": 1700000000}),
            encoding="utf-8",
        )

        st1 = get_starbox_plugin_status(self.root)
        self.assertTrue(st1["installed"])
        self.assertEqual(st1["local_version"], "1.6.1")
        self.assertTrue(st1["apk_path"].endswith("StarBox.apk"))

        # Public GET /StarBox.apk and /app.apk serve APK without auth
        for endpoint in ("/StarBox.apk", "/app.apk"):
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=4.0)
            try:
                conn.request("GET", endpoint)
                resp = conn.getresponse()
                body = resp.read()
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.getheader("Content-Type"), "application/vnd.android.package-archive")
                self.assertIn('filename="StarBox.apk"', resp.getheader("Content-Disposition") or "")
                self.assertEqual(body, apk_bytes)
            finally:
                conn.close()

    def test_starbox_update_check_and_download_validation(self) -> None:
        release_payload = json.dumps({
            "tag_name": "v1.6.2",
            "html_url": "https://github.com/Fuyoo-SC/StarBox/releases/tag/v1.6.2",
            "body": "Release notes for v1.6.2",
            "assets": [
                {
                    "name": "StarBox.apk",
                    "browser_download_url": "https://github.com/Fuyoo-SC/StarBox/releases/download/v1.6.2/StarBox.apk",
                }
            ],
        }).encode("utf-8")

        class _FakeResp:
            def __init__(self, data: bytes, url: str) -> None:
                self._buf = io.BytesIO(data)
                self._url = url

            def read(self, n: int = -1) -> bytes:
                return self._buf.read(n)

            def geturl(self) -> str:
                return self._url

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        # Mock update check
        with mock.patch("urllib.request.urlopen", return_value=_FakeResp(release_payload, "https://api.github.com/")):
            upd = check_starbox_update(self.root)
        self.assertTrue(upd["ok"])
        self.assertEqual(upd["latest"], "1.6.2")
        self.assertTrue(upd["update_available"])
        self.assertIn("StarBox.apk", upd["apk_url"])

        # Reject untrusted URLs without touching network
        for bad_url in (
            "https://evil.example.com/StarBox.apk",
            "http://github.com/Fuyoo-SC/StarBox/releases/download/v1.6.2/StarBox.apk",
            "https://github.com/other/repo/releases/download/v1.0/StarBox.apk",
        ):
            res_bad = download_starbox_apk(self.root, url=bad_url, version="1.6.2")
            self.assertFalse(res_bad["ok"])
            self.assertIn("untrusted", res_bad["error"])

        # Allowed URL downloads atomically and writes version.json
        apk_data = b"PK\x03\x04" + b"X" * 1024
        good_url = "https://github.com/Fuyoo-SC/StarBox/releases/download/v1.6.2/StarBox.apk"
        redirect_url = "https://objects.githubusercontent.com/github-production-release-asset/StarBox.apk"
        with mock.patch("urllib.request.urlopen", return_value=_FakeResp(apk_data, redirect_url)):
            res_ok = download_starbox_apk(self.root, url=good_url, version="1.6.2")
        self.assertTrue(res_ok["ok"])
        self.assertEqual(res_ok["version"], "1.6.2")
        self.assertTrue((self.root / "plugins" / "StarBox" / "StarBox.apk").is_file())
        self.assertEqual((self.root / "plugins" / "StarBox" / "StarBox.apk").read_bytes(), apk_data)
        meta = json.loads((self.root / "plugins" / "StarBox" / "version.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["version"], "1.6.2")
        self.assertEqual(meta["tag"], "v1.6.2")


if __name__ == "__main__":
    unittest.main()
