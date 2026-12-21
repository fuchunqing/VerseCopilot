"""StarBox-compatible LAN mobile bridge and remote control server for VerseCopilot.

Python stdlib ONLY. Serves:
- StarBox Android App / MFD protocol (/api/hello, /api/pair, /api/status, /events, /api/actions, /api/trigger)
- VerseCopilot mobile voice & alert remote (/api/vc/config, /api/vc/toggle, /api/vc/command)
- Built-in responsive mobile MFD PWA (GET /)

Safety invariants:
- Never exposes telemetry passphrase or DeepSeek API key over HTTP.
- Never logs the Star Citizen telemetry passphrase.
- Strictly enforces the non-combat action whitelist from core.actions.
"""
from __future__ import annotations

from collections import deque
from functools import lru_cache
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import queue
import re
import secrets
import socket
import sys
import threading
import time
from typing import Any, Callable
import urllib.error
from urllib.parse import parse_qs, urlparse
import urllib.request
import xml.etree.ElementTree as ET

from ... import actions as vc_actions

BRIDGE_VERSION = "0.2.0-vc"
STARBOX_REPO = "Fuyoo-SC/StarBox"
STARBOX_RELEASE_API = f"https://api.github.com/repos/{STARBOX_REPO}/releases/latest"
STARBOX_ALLOWED_URL_PREFIXES = (
    "https://github.com/Fuyoo-SC/StarBox/",
    "https://objects.githubusercontent.com/",
    "https://release-assets.githubusercontent.com/",
)
STARBOX_FALLBACK_APK = Path(r"plugins\StarBox\StarBox.apk")
STARBOX_MAX_APK_BYTES = 200 * 1024 * 1024  # 200 MB safety cap
PAIR_MAX_FAILURES = 8
PAIR_WINDOW_SEC = 60.0
SSE_MIN_INTERVAL_SEC = 0.1  # ~10 Hz
SSE_HEARTBEAT_SEC = 15.0
MAX_BODY_BYTES = 16384

_NONCE_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_PAIR_CODE_RE = re.compile(r"^\d{6}$")
_DEVICE_TOKEN_RE = re.compile(r"^[0-9a-f]{32}$")
_TOGGLE_KEY_RE = re.compile(r"^enable_[a-z0-9_]{1,48}$")

# Strictly block all combat, countermeasure, weapon, self-destruct, and eject actions.
_EXTRA_BLOCKED_RE = re.compile(
    r"self[_-]?destruct|destruct|eject|bail|combat|weapon|wpn|fire|missile|torpedo|"
    r"flare|chaff|counter|decoy|noise|gun|bomb|attack|target|turret|launch|shoot|"
    r"ordnance|defen[cs]e|战斗|武器|开火|诱饵|干扰|自毁|弹射",
    re.I,
)

# Default 12 granular alert toggle flags (overlaid with whatever enable_* keys exist in config).
DEFAULT_ALERT_TOGGLES: dict[str, bool] = {
    "enable_landing_callouts": True,
    "enable_shield_alerts": True,
    "enable_fuel_alerts": True,
    "enable_vitals_alerts": True,
    "enable_warning_lights": True,
    "enable_countermeasure_alerts": True,
    "enable_quantum_alerts": True,
    "enable_ship_state_alerts": True,
    "enable_environment_alerts": True,
    "enable_contract_alerts": True,
    "enable_damage_alerts": True,
    "enable_heart_rate_alerts": False,
}

# StarBox logical action key -> VerseCopilot canonical non-combat action name.
_STARBOX_KEY_MAP: dict[str, str] = {
    "couple": "decoupled_toggle",
    "gear": "landing_gear_toggle",
    "vtol": "vtol_toggle",
    "master_scm": "flight_mode",
    "master_nav": "quantum_mode",
    "power_master": "power_toggle",
    "power_thrusters": "engines_toggle",
    "power_shields": "shields_toggle",
    "ping": "radar_ping",
    "lights": "ship_lights_toggle",
    "doors_open": "doors_open_all",
    "doors_close": "doors_close_all",
    "flight_ready": "flight_ready",
    "atc": "atc_request",
}

# Safe non-combat power pip keys (excludes weapons_inc / weapons_max).
_SAFE_PIPS: tuple[str, ...] = (
    "shields_inc",
    "shields_max",
    "thrusters_inc",
    "thrusters_max",
    "reset_balance",
)


def _is_blocked_action(name: str) -> bool:
    s = str(name or "").strip()
    if not s:
        return True
    return bool(vc_actions.BLOCKED.search(s) or _EXTRA_BLOCKED_RE.search(s))


def _build_safe_action_tables() -> tuple[set[str], dict[str, str], list[dict[str, Any]]]:
    """Build canonical whitelist and alias -> canonical lookup from core.actions."""
    canonical_set: set[str] = set()
    alias_to_canonical: dict[str, str] = {}
    action_list: list[dict[str, Any]] = []

    for canon, raw_ids in vc_actions.OFFICIAL.items():
        if _is_blocked_action(canon):
            continue
        canonical_set.add(canon)
        alias_to_canonical[canon.lower()] = canon
        for raw in raw_ids:
            if not _is_blocked_action(raw):
                alias_to_canonical[raw.lower()] = canon
        action_list.append({
            "actionName": canon,
            "engineAction": raw_ids[0] if raw_ids else canon,
            "label": vc_actions._ACTION_LABELS.get(canon, canon),
            "category": "vehicle_non_combat",
            "holdable": False,
        })

    for canon in vc_actions.HOLD_ACTIONS:
        if _is_blocked_action(canon):
            continue
        canonical_set.add(canon)
        alias_to_canonical[canon.lower()] = canon
        action_list.append({
            "actionName": canon,
            "engineAction": canon,
            "label": vc_actions._ACTION_LABELS.get(canon, canon),
            "category": "vehicle_non_combat",
            "holdable": True,
        })

    for canon in _SAFE_PIPS:
        if _is_blocked_action(canon):
            continue
        canonical_set.add(canon)
        alias_to_canonical[canon.lower()] = canon
        action_list.append({
            "actionName": canon,
            "engineAction": canon,
            "label": vc_actions._ACTION_LABELS.get(canon, canon),
            "category": "power_management",
            "holdable": False,
        })

    # Add StarBox logical keys & common engine aliases (all verified non-combat).
    extra_aliases = {
        "v_deploy_landing_system": "landing_gear_deploy",
        "v_master_mode_set_navigation": "quantum_mode",
    }
    for alias, canon in {**_STARBOX_KEY_MAP, **extra_aliases}.items():
        if canon in canonical_set and not _is_blocked_action(alias):
            alias_to_canonical[alias.lower()] = canon

    return canonical_set, alias_to_canonical, action_list


SAFE_ACTIONS, _ACTION_ALIAS_MAP, SAFE_ACTION_LIST = _build_safe_action_tables()


def resolve_safe_action(action: str = "", key: str = "") -> tuple[str | None, str]:
    """Validate and resolve a requested action or StarBox key.

    Returns (canonical_action_name, error_reason).
    If blocked or invalid, canonical_action_name is None.
    """
    raw = str(action or "").strip() or str(key or "").strip()
    if not raw:
        return None, "missing_action"
    if _is_blocked_action(raw):
        return None, "blocked_combat_action"
    if key and not action:
        mapped = _STARBOX_KEY_MAP.get(key.strip().lower())
        if mapped and mapped in SAFE_ACTIONS:
            return mapped, ""
    canon = _ACTION_ALIAS_MAP.get(raw.lower())
    if canon and canon in SAFE_ACTIONS and not _is_blocked_action(canon):
        return canon, ""
    return None, "action_not_whitelisted"


def _parse_passphrase_from_xml(path: Path) -> str:
    """Extract GameTelemetryPassphrase from a Star Citizen attributes.xml file."""
    try:
        raw = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""
    try:
        root = ET.fromstring(raw)
        for elem in root.iter():
            if elem.attrib.get("name") == "GameTelemetryPassphrase":
                val = (elem.attrib.get("value") or "").strip()
                if val:
                    return val
    except ET.ParseError:
        pass
    m = re.search(r'name="GameTelemetryPassphrase"\s+value="([^"]+)"', raw)
    return m.group(1).strip() if m else ""


def find_sc_passphrase(extra_paths: list[Path | str] | None = None) -> str:
    """Auto-detect GameTelemetryPassphrase from common Star Citizen install paths.

    Scans C:..F: standard RSI layouts plus Standard RSI installation\\...
    Never logs the passphrase.
    """
    attr_rel = Path("user") / "client" / "0" / "Profiles" / "default" / "attributes.xml"
    candidates: list[Path] = []

    if extra_paths:
        for p in extra_paths:
            candidates.append(Path(p))

    env_override = (os.environ.get("SC_ATTRIBUTES") or "").strip()
    if env_override:
        candidates.append(Path(env_override))

    # Explicit custom layout requested
    candidates.append(Path(r"C:\Program Files\Roberts Space Industries\StarCitizen\LIVE") / attr_rel)

    drives = ("C:\\", "D:\\", "E:\\", "F:\\")
    live_layouts = (
        ("Roberts Space Industries", "StarCitizen", "LIVE"),
        ("Program Files", "Roberts Space Industries", "StarCitizen", "LIVE"),
        ("Program Files (x86)", "Roberts Space Industries", "StarCitizen", "LIVE"),
        ("StarCitizen", "LIVE"),
        ("StarCitizen", "StarCitizen", "LIVE"),
        ("Games", "StarCitizen", "LIVE"),
        ("Games", "Roberts Space Industries", "StarCitizen", "LIVE"),
        ("Roberts Space Industries", "StarCitizen", "LIVE"),
    )
    ptu_layouts = (
        ("Roberts Space Industries", "StarCitizen", "PTU"),
        ("Program Files", "Roberts Space Industries", "StarCitizen", "PTU"),
        ("StarCitizen", "PTU"),
    )

    for drive in drives:
        root = Path(drive)
        if not root.exists():
            continue
        for rel in live_layouts:
            candidates.append(root.joinpath(*rel, attr_rel))
    for drive in drives:
        root = Path(drive)
        if not root.exists():
            continue
        for rel in ptu_layouts:
            candidates.append(root.joinpath(*rel, attr_rel))

    seen: set[str] = set()
    for path in candidates:
        key = str(path).casefold()
        if key in seen:
            continue
        seen.add(key)
        if path.is_file():
            secret = _parse_passphrase_from_xml(path)
            if secret:
                return secret
    return ""


# ----------------------------------------------------------------------
# StarBox GitHub Plugin Update & One-Click APK Download
# ----------------------------------------------------------------------
def _starbox_plugin_dir(app_root: Path) -> Path:
    return Path(app_root) / "plugins" / "StarBox"


def _is_allowed_starbox_url(url: str) -> bool:
    s = str(url or "").strip()
    return any(s.startswith(prefix) for prefix in STARBOX_ALLOWED_URL_PREFIXES)


def _version_tuple(ver: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", str(ver or ""))
    return tuple(int(n) for n in nums) if nums else ()


def get_starbox_plugin_status(app_root: Path) -> dict[str, Any]:
    """Return local installation status for the StarBox Android APK plugin."""
    plugin_dir = _starbox_plugin_dir(app_root)
    apk_file = plugin_dir / "StarBox.apk"
    ver_file = plugin_dir / "version.json"

    installed = apk_file.is_file()
    apk_size_mb = 0.0
    if installed:
        try:
            size = apk_file.stat().st_size
            installed = size > 0
            apk_size_mb = round(size / (1024 * 1024), 2) if installed else 0.0
        except OSError:
            installed = False

    local_version = ""
    if ver_file.is_file():
        try:
            meta = json.loads(ver_file.read_text(encoding="utf-8"))
            if isinstance(meta, dict):
                raw_v = str(meta.get("version") or meta.get("tag") or "").strip()
                local_version = raw_v.lstrip("vV")
        except (OSError, json.JSONDecodeError):
            pass

    return {
        "installed": installed,
        "local_version": local_version,
        "apk_path": str(apk_file) if installed else "",
        "apk_size_mb": apk_size_mb,
    }


def check_starbox_update(app_root: Path) -> dict[str, Any]:
    """Check GitHub releases for the latest StarBox Android APK."""
    local = get_starbox_plugin_status(app_root)
    req = urllib.request.Request(
        STARBOX_RELEASE_API,
        headers={
            "User-Agent": "VerseCopilot/0.2.0",
            "Accept": "application/vnd.github+json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            raw = resp.read(512 * 1024).decode("utf-8", errors="replace")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("invalid release payload")
    except (urllib.error.URLError, OSError, ValueError, json.JSONDecodeError) as exc:
        return {
            "ok": False,
            "error": str(exc),
            "update_available": False,
            **local,
        }

    tag = str(data.get("tag_name") or "").strip()
    latest = tag.lstrip("vV")
    html_url = str(data.get("html_url") or f"https://github.com/{STARBOX_REPO}/releases/latest")
    notes = str(data.get("body") or "")[:2000]

    apk_url = ""
    for asset in data.get("assets") or []:
        if isinstance(asset, dict) and str(asset.get("name") or "").lower() == "starbox.apk":
            apk_url = str(asset.get("browser_download_url") or "").strip()
            break

    local_ver = local["local_version"]
    if not latest:
        update_available = False
    elif not local["installed"] or not local_ver:
        update_available = True
    else:
        lt_t, loc_t = _version_tuple(latest), _version_tuple(local_ver)
        update_available = (lt_t > loc_t) if (lt_t and loc_t) else (latest != local_ver)

    return {
        "ok": True,
        "tag": tag or (f"v{latest}" if latest else ""),
        "latest": latest,
        "html_url": html_url,
        "apk_url": apk_url,
        "notes": notes,
        "update_available": update_available,
        **local,
    }


def download_starbox_apk(app_root: Path, url: str = "", version: str = "") -> dict[str, Any]:
    """Download and atomically install StarBox.apk from official GitHub release URLs."""
    target_url = str(url or "").strip()
    ver = str(version or "").strip().lstrip("vV")
    tag = f"v{ver}" if ver else ""

    if not target_url:
        info = check_starbox_update(app_root)
        if not info.get("ok"):
            return {"ok": False, "error": info.get("error") or "update check failed"}
        target_url = str(info.get("apk_url") or "").strip()
        if not ver:
            ver = str(info.get("latest") or "").strip()
            tag = str(info.get("tag") or (f"v{ver}" if ver else ""))
        if not target_url:
            return {"ok": False, "error": "StarBox.apk asset not found in latest release"}

    if not _is_allowed_starbox_url(target_url):
        return {"ok": False, "error": "untrusted download url"}

    plugin_dir = _starbox_plugin_dir(app_root)
    apk_file = plugin_dir / "StarBox.apk"
    tmp_file = plugin_dir / "StarBox.apk.tmp"
    ver_file = plugin_dir / "version.json"

    try:
        plugin_dir.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(
            target_url,
            headers={"User-Agent": "VerseCopilot/0.2.0"},
        )
        total = 0
        with urllib.request.urlopen(req, timeout=60) as resp:
            final_url = resp.geturl() if hasattr(resp, "geturl") else target_url
            if final_url and not _is_allowed_starbox_url(final_url):
                return {"ok": False, "error": "untrusted redirect url"}
            with tmp_file.open("wb") as fh:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > STARBOX_MAX_APK_BYTES:
                        raise ValueError("apk exceeds maximum allowed size")
                    fh.write(chunk)
        if total <= 0:
            raise ValueError("downloaded apk is empty")
        os.replace(tmp_file, apk_file)
        meta = {
            "version": ver,
            "tag": tag or (f"v{ver}" if ver else ""),
            "downloaded_at": int(time.time()),
        }
        ver_tmp = plugin_dir / "version.json.tmp"
        ver_tmp.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(ver_tmp, ver_file)
        return {
            "ok": True,
            "version": ver,
            "apk_path": str(apk_file),
            "apk_size_mb": round(total / (1024 * 1024), 2),
        }
    except Exception as exc:
        try:
            if tmp_file.exists():
                tmp_file.unlink()
        except OSError:
            pass
        return {"ok": False, "error": str(exc)}


def _lan_urls(port: int) -> list[dict[str, str]]:
    """Discover non-loopback LAN IPv4 URLs using stdlib socket only."""
    ips: list[str] = []
    seen: set[str] = set()

    def _add(ip: str, name: str) -> None:
        if not ip or ip in seen or ip.startswith("127.") or ip.startswith("169.254."):
            return
        seen.add(ip)
        ips.append((name, ip))

    # Primary outbound interface IP (no packets are actually transmitted for UDP connect)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            _add(s.getsockname()[0], "LAN")
    except OSError:
        pass

    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            _add(info[4][0], "NIC")
    except OSError:
        pass

    urls = [
        {"name": name, "address": ip, "url": f"http://{ip}:{port}/"}
        for name, ip in ips
    ]
    if not urls:
        urls.append({"name": "Local", "address": "127.0.0.1", "url": f"http://127.0.0.1:{port}/"})
    return urls


def _sanitize_config(cfg: dict[str, Any] | None) -> dict[str, Any]:
    """Return ONLY safe voice/alert toggles. Never expose passphrase or API keys."""
    src = cfg if isinstance(cfg, dict) else {}
    tts = src.get("tts") if isinstance(src.get("tts"), dict) else {}
    th = src.get("alert_thresholds") if isinstance(src.get("alert_thresholds"), dict) else {}

    alerts: dict[str, bool] = dict(DEFAULT_ALERT_TOGGLES)
    for k, v in th.items():
        if isinstance(k, str) and k.startswith("enable_"):
            alerts[k] = bool(v)

    return {
        "ok": True,
        "tts": {
            "mute": bool(tts.get("mute", False)),
            "sfx_enabled": bool(tts.get("sfx_enabled", True)),
        },
        "alert_thresholds": alerts,
    }


def _to_ratio(pct: Any) -> float | None:
    if pct is None:
        return None
    try:
        v = float(pct)
        return max(0.0, min(1.0, v / 100.0))
    except (TypeError, ValueError):
        return None


def _deploy_enum(val: Any) -> str:
    if val is True:
        return "VEHICLE_COMPONENT_DEPLOYMENT_STATE_DEPLOYED"
    if val is False:
        return "VEHICLE_COMPONENT_DEPLOYMENT_STATE_RETRACTED"
    return "VEHICLE_COMPONENT_DEPLOYMENT_STATE_UNSPECIFIED"


# StarBox SC-MFD server.js matching rules, MIT, see ui/mobile/starbox/LICENSE.
@lru_cache(maxsize=1)
def _ships():
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[3]))
    return json.loads((root / "ui/mobile/starbox/ship-index.json").read_text("utf-8"))


@lru_cache(maxsize=128)
def _ship(cls, name):
    index = _ships()
    def sig(s):
        return sorted(re.findall("[a-z0-9]+", s.lower()))
    lower = re.sub("[^a-z0-9]+", "_", cls.lower()).strip("_")
    nm = name.lower()
    hit = lower if lower in index else None
    if not hit and lower:
        tokens = sig(lower)
        hit = next((k for k in index if sig(k) == tokens), None)
        if not hit:
            hit = max((k for k in index if lower.startswith(k + "_")), key=len, default=None)
    if not hit and nm:
        hit = next((k for k,v in index.items() if v["name"].lower() == nm), None)
        if not hit:
            hit = next((k for k,v in index.items() if len(v["name"]) > 2 and v["name"].lower() in nm), None)
    if not hit and (lower or nm):
        src = set(sig(nm + " " + lower))
        score = 0
        for k,v in index.items():
            if not v.get("image"):
                continue
            ft = [t for t in sig(k + " " + v["name"]) if len(t)>1]
            ratio = sum(t in src for t in ft) / max(len(ft),1)
            if ratio >= .6 and ratio > score:
                score, hit = ratio, k
    return dict(index[hit], id=hit) if hit and index[hit].get("image") else None


@lru_cache(maxsize=12)
def _ship_image(ship_id):
    url = _ships()[ship_id]["image"]
    if urlparse(url).scheme != "https" or urlparse(url).hostname not in ("fleetyards.net","api.fleetyards.net"):
        raise ValueError("invalid image origin")
    with urllib.request.urlopen(url, timeout=6) as response:
        mime = response.headers.get_content_type()
        data = response.read(4194305)
        if mime not in ("image/jpeg","image/png","image/webp","image/avif","image/gif") or not 0 < len(data) <= 4194304:
            raise ValueError("invalid image")
        return mime, data


def _wire_frame(proto_frame, snapshot):
    if proto_frame is None:
        return _build_starbox_frame(snapshot)
    from google.protobuf.json_format import MessageToDict
    # Same lowerCamelCase fields, named enums and int64 strings as proto-loader.
    data = MessageToDict(proto_frame, always_print_fields_with_no_presence=True)

    def defaults(msg, out):
        # Mirror @grpc/proto-loader defaults:true and oneofs:true.
        for f in msg.DESCRIPTOR.fields:
            k = f.json_name
            if f.containing_oneof is not None and k in out:
                out["_" + k] = k
            if f.message_type is None:
                continue
            if k not in out:
                if f.containing_oneof is None:
                    out[k] = None
                continue
            value = getattr(msg, f.name)
            if f.is_repeated:
                if not f.message_type.GetOptions().map_entry:
                    for child, dest in zip(value, out[k]):
                        defaults(child, dest)
            else:
                defaults(value, out[k])
    defaults(proto_frame, data)
    return data


def _build_starbox_frame(snap: dict[str, Any]) -> dict[str, Any]:
    """Convert a VerseCopilot telemetry snapshot into StarBox-compatible frame shape."""
    shields = snap.get("shields") or {}
    fuel = snap.get("fuel") or {}
    boost = snap.get("boost") or {}
    vitals = snap.get("vitals") or {}
    fset = snap.get("flight_settings") or {}
    cm = snap.get("countermeasures") or {}
    wpn = snap.get("weapons") or {}
    perf = snap.get("perf") or {}
    warnings_set = {str(w).upper() for w in (snap.get("warnings") or [])}

    def _ann(prefix: str) -> str:
        if f"{prefix}_CRITICAL" in warnings_set:
            return "ANNUNCIATOR_STATE_CRITICAL_FLASHING"
        if prefix in warnings_set:
            return "ANNUNCIATOR_STATE_MINOR_FLASHING"
        return "ANNUNCIATOR_STATE_NOMINAL"

    mm = str(snap.get("master_mode") or "").lower()
    if mm == "scm":
        mm_enum = "VEHICLE_MASTER_MODE_SCM"
    elif mm == "navigation":
        mm_enum = "VEHICLE_MASTER_MODE_NAVIGATION"
    elif mm == "stealth":
        mm_enum = "VEHICLE_MASTER_MODE_STEALTH"
    else:
        mm_enum = "VEHICLE_MASTER_MODE_UNSPECIFIED"

    faces_raw = [
        _to_ratio(shields.get(face))
        for face in ("front", "back", "left", "right")
        if shields.get(face) is not None
    ]
    shield_level = _to_ratio(shields.get("avg"))
    hull_health = _to_ratio(snap.get("hull_health_pct"))

    cm_list = []
    if cm.get("flares") is not None:
        cm_list.append({"type": "COUNTERMEASURE_TYPE_DECOY", "amount": int(cm["flares"])})
    if cm.get("noise") is not None:
        cm_list.append({"type": "COUNTERMEASURE_TYPE_NOISE", "amount": int(cm["noise"])})

    wpn_total = int(wpn.get("total") or 0)
    wpn_ready = int(wpn.get("ready") or 0)
    wpn_names = list(wpn.get("names") or [])
    wpn_items = []
    for i in range(wpn_total):
        wpn_items.append({
            "name": wpn_names[i] if i < len(wpn_names) else f"Weapon {i + 1}",
            "containedInPreset": True,
            "readyToFire": i < wpn_ready,
        })

    loc_name = snap.get("location_name") or ""
    juris = snap.get("jurisdiction") or ""

    has_vehicle = bool(snap.get("ship_name") or snap.get("altitude_m") is not None or snap.get("speed_mps") is not None)
    vehicle_state = None
    if has_vehicle:
        vehicle_state = {
            "name": snap.get("ship_name") or "",
            "className": snap.get("ship_name") or "",
            "health": hull_health,
            "lightsEnabled": snap.get("lights_enabled"),
            "shields": {
                "level": shield_level,
                "faces": faces_raw,
            },
            "power": {
                "powerplants": snap.get("powerplants_on"),
                "engines": snap.get("engines_powered"),
                "shieldGenerators": snap.get("shields_powered"),
                "shieldEmitters": snap.get("shields_powered"),
                "lifeSupport": snap.get("life_support_on"),
                "gravityGenerators": snap.get("gravity_gen_on"),
            },
            "masterMode": {
                "mode": mm_enum,
                "spooled": bool(snap.get("master_mode_spooled")),
            },
            "annunciators": {
                "pwr": _ann("PWR"),
                "wpn": _ann("WPN"),
                "thr": _ann("THR"),
                "shld": _ann("SHLD"),
                "cool": _ann("COOL"),
                "qdrv": _ann("QDRV"),
                "radr": _ann("RADR"),
                "prox": _ann("PROX"),
                "hit": _ann("HIT"),
                "misl": _ann("MISL"),
            },
            "flight": {
                "state": {
                    "gear": _deploy_enum(snap.get("landing_gear_down")),
                    "vtol": _deploy_enum(snap.get("vtol_deployed")),
                    "transformation": _deploy_enum(snap.get("transformed")),
                    "isLanded": bool(snap.get("is_landed")),
                },
                "settings": {
                    "ifcsCoupled": {"enabled": fset.get("coupled") is not None, "active": bool(fset.get("coupled"))},
                    "ifcsCruiseMode": {"enabled": fset.get("cruise") is not None, "active": bool(fset.get("cruise"))},
                    "ifcsSpeedLimiter": {"enabled": fset.get("speed_limiter") is not None, "active": bool(fset.get("speed_limiter"))},
                    "ifcsGSafe": {"enabled": fset.get("g_safe") is not None, "active": bool(fset.get("g_safe"))},
                },
                "instruments": {
                    "speed": snap.get("speed_mps"),
                    "altitude": snap.get("sea_altitude_m") if snap.get("sea_altitude_m") is not None else snap.get("altitude_m"),
                    "radarAltitude": snap.get("altitude_m"),
                    "verticalSpeedIndicator": snap.get("vertical_speed_mps"),
                    "heading": snap.get("heading_deg"),
                    "hydrogenFuel": _to_ratio(fuel.get("hydrogen_pct")),
                    "quantumFuel": _to_ratio(fuel.get("quantum_pct")),
                    "boost": {
                        "engaged": bool(boost.get("engaged")),
                        "reserves": _to_ratio(boost.get("reserves_pct")),
                        "critical": bool(boost.get("critical")),
                    },
                },
            },
        }

    return {
        "connected": bool(snap.get("connected")),
        "mode": str(snap.get("mode") or "disconnected"),
        "vehicle": {"state": vehicle_state} if vehicle_state else {},
        "actor": {
            "state": {
                "uecBalance": snap.get("uec_balance"),
                "crimeStat": snap.get("crime_stat", 0),
                "location": {
                    "armisticeZone": snap.get("armistice_zone"),
                    "hierarchy": [{"displayName": loc_name}] if loc_name else [],
                    "jurisdiction": {"displayName": juris} if juris else None,
                },
            },
            "vitals": {
                "healthPct": vitals.get("health_pct"),
                "oxygenPct": vitals.get("oxygen_pct"),
                "heartRate": vitals.get("heart_rate"),
                "gForce": vitals.get("g_force"),
                "hungerPct": vitals.get("hunger_pct"),
                "thirstPct": vitals.get("thirst_pct"),
                "bodyTempC": vitals.get("body_temp_c"),
            },
        },
        "weapons": {
            "presetName": wpn.get("preset") or "",
            "weapons": wpn_items,
            "countermeasures": cm_list,
        },
        "game": {
            "debug": {
                "fps": perf.get("fps"),
                "server": {"fps": perf.get("sfps")},
                "network": {
                    "pingMs": perf.get("ping_ms"),
                    "packetLossPercent": perf.get("packet_loss_pct"),
                },
            }
        },
    }


_FALLBACK_HTML = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>VerseCopilot Mobile MFD</title>
<style>body{background:#030707;color:#7df5c9;font-family:system-ui,sans-serif;padding:24px;text-align:center}</style>
</head><body><h2>VerseCopilot Mobile MFD</h2><p>ui/mobile/index.html 未找到，请检查安装包完整性。</p></body></html>
"""


class _ThreadingBridgeHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class MobileBridgeServer:
    """LAN HTTP + SSE bridge compatible with StarBox.apk and VerseCopilot Mobile PWA."""

    def __init__(
        self,
        app_root: Path,
        get_state: Callable[[], dict[str, Any]],
        get_config: Callable[[], dict[str, Any]],
        apply_toggle: Callable[[str, bool], Any],
        trigger_action: Callable[[str], dict[str, Any]],
        ask_copilot: Callable[[str], dict[str, Any]],
        port: int = 8787,
        update_session: Callable[[str | None, str | None], dict[str, Any]] | None = None,
    ) -> None:
        self.app_root = Path(app_root)
        self._get_state = get_state
        self._get_config = get_config
        self._apply_toggle = apply_toggle
        self._trigger_action = trigger_action
        self._ask_copilot = ask_copilot
        self._update_session = update_session
        self.port = int(port)

        self.pairing_code = self._load_or_create_pairing()
        self.device_token = self._load_or_create_device_token()

        self._lock = threading.RLock()
        self._server: _ThreadingBridgeHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._running = False
        self._error = ""

        # Per-IP pairing brute-force throttle: ip -> {"n": int, "until": float}
        self._pair_failures: dict[str, dict[str, float]] = {}

        # SSE clients & telemetry state
        self._clients: set[queue.Queue[str | None]] = set()
        self._last_snapshot: dict[str, Any] | None = None
        self._lan_results = {}
        self._proto_frame = None
        self._action_source = None
        self._received_ms = 0
        self._last_broadcast_mono = 0.0
        self._frame_times: deque[float] = deque(maxlen=40)
        self._seq = 0
        self._hz = 0.0

    # ------------------------------------------------------------------
    # Persistent secrets (.pairing & .device-token)
    # ------------------------------------------------------------------
    def _load_or_create_pairing(self) -> str:
        env_code = (os.environ.get("MFD_PAIRING") or "").strip()
        if _PAIR_CODE_RE.match(env_code):
            return env_code
        pfile = self.app_root / ".pairing"
        try:
            existing = pfile.read_text(encoding="utf-8").strip()
            if _PAIR_CODE_RE.match(existing):
                return existing
        except OSError:
            pass
        code = str(100000 + secrets.randbelow(900000))
        try:
            self.app_root.mkdir(parents=True, exist_ok=True)
            pfile.write_text(code, encoding="utf-8")
        except OSError:
            pass
        return code

    def _load_or_create_device_token(self) -> str:
        tfile = self.app_root / ".device-token"
        try:
            existing = tfile.read_text(encoding="utf-8").strip()
            if _DEVICE_TOKEN_RE.match(existing):
                return existing
        except OSError:
            pass
        token = secrets.token_hex(16)
        try:
            self.app_root.mkdir(parents=True, exist_ok=True)
            tfile.write_text(token, encoding="utf-8")
        except OSError:
            pass
        return token

    # ------------------------------------------------------------------
    # Auth & rate limiting helpers
    # ------------------------------------------------------------------
    def _hello_proof(self, nonce: str) -> str:
        return hmac.new(
            self.device_token.encode("utf-8"),
            str(nonce).encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def _is_authorized(self, header_token: str, query_token: str) -> bool:
        given = (header_token or query_token or "").strip()
        if not given:
            return False
        return (
            hmac.compare_digest(given, self.device_token)
            or hmac.compare_digest(given, self.pairing_code)
        )

    def _is_pair_blocked(self, ip: str) -> bool:
        now = time.monotonic()
        with self._lock:
            entry = self._pair_failures.get(ip)
            if not entry:
                return False
            if now > entry["until"]:
                self._pair_failures.pop(ip, None)
                return False
            return entry["n"] >= PAIR_MAX_FAILURES

    def _note_pair_failure(self, ip: str) -> None:
        now = time.monotonic()
        with self._lock:
            entry = self._pair_failures.get(ip)
            if not entry or now > entry["until"]:
                entry = {"n": 0, "until": now + PAIR_WINDOW_SEC}
            entry["n"] += 1
            entry["until"] = now + PAIR_WINDOW_SEC
            self._pair_failures[ip] = entry
            if len(self._pair_failures) > 256:
                expired = [k for k, v in self._pair_failures.items() if now > v["until"]]
                for k in expired:
                    self._pair_failures.pop(k, None)

    def _clear_pair_failures(self, ip: str) -> None:
        with self._lock:
            self._pair_failures.pop(ip, None)

    # ------------------------------------------------------------------
    # Status & SSE broadcasting
    # ------------------------------------------------------------------
    def _current_snapshot(self) -> dict[str, Any]:
        with self._lock:
            if self._last_snapshot is not None:
                return dict(self._last_snapshot)
        try:
            state = self._get_state()
            if isinstance(state, dict):
                return {k: state[k] for k in ("connected", "mode", "pilot", "status_text") if k in state}
        except Exception:
            pass
        return {"connected": False, "mode": "disconnected", "status_text": "未连接"}

    def _catalog(self, fresh=False):
        source = self._action_source
        if source is None or source.dry_run:
            return dict(_STARBOX_KEY_MAP), SAFE_ACTION_LIST
        if fresh:
            source.refresh_mobile_actions()
        actions = [a for a in source.mobile_actions
                   if resolve_safe_action(a["actionName"])[0] is not None]
        by_canon = {resolve_safe_action(a["actionName"])[0]: a["actionName"] for a in actions}
        keys = {k: by_canon.get(v, "") for k, v in _STARBOX_KEY_MAP.items()}
        return keys, actions

    def _public_status(self) -> dict[str, Any]:
        snap = self._current_snapshot()
        connected = bool(snap.get("connected"))
        mode = str(snap.get("mode") or "disconnected")
        status_str = "live" if connected else "offline"
        keys, available = self._catalog()
        with self._lock:
            hz = round(self._hz, 1)
            seq = self._seq
            clients = len(self._clients)
        return {
            "version": BRIDGE_VERSION,
            "demo": mode == "mock",
            "connected": connected,
            "mode": mode,
            "status": status_str,
            "hz": hz,
            "seq": seq,
            "actionKeys": keys,
            "actionCount": len(available),
            "lanResults": dict(self._lan_results),
            "frameReceivedAt": self._received_ms,
            "lastError": "",
            "urls": _lan_urls(self.port),
            "clients": clients,
        }

    def _discovery_status(self) -> dict[str, Any]:
        snap = self._current_snapshot()
        connected = bool(snap.get("connected"))
        mode = str(snap.get("mode") or "disconnected")
        return {
            "version": BRIDGE_VERSION,
            "demo": mode == "mock",
            "status": "live" if connected else "offline",
            "urls": _lan_urls(self.port),
            "authRequired": True,
        }

    def publish_snapshot(self, snapshot: dict[str, Any], proto_frame=None, controller=None) -> None:
        """Push live telemetry to connected SSE clients (throttled ~10 Hz)."""
        if not isinstance(snapshot, dict):
            return
        now_mono = time.monotonic()
        with self._lock:
            self._last_snapshot = dict(snapshot)
            self._proto_frame = proto_frame
            self._action_source = controller
            self._received_ms = int(time.time() * 1000)
            self._seq += 1
            self._frame_times.append(now_mono)
            if len(self._frame_times) >= 2:
                dt = self._frame_times[-1] - self._frame_times[0]
                if dt > 0:
                    self._hz = (len(self._frame_times) - 1) / dt
            if not self._clients or (now_mono - self._last_broadcast_mono) < SSE_MIN_INTERVAL_SEC:
                return
            self._last_broadcast_mono = now_mono
            clients = list(self._clients)

        payload = json.dumps(
            {
                "now": int(time.time() * 1000),
                "status": self._public_status(),
                "frame": _wire_frame(proto_frame, snapshot),
                "vc": snapshot,
            },
            ensure_ascii=False,
        )
        msg = f"event: frame\ndata: {payload}\n\n"
        self._send_sse_raw(msg, clients)

    def _send_sse_raw(self, msg: str, clients: list[queue.Queue[str | None]] | None = None) -> None:
        if clients is None:
            with self._lock:
                clients = list(self._clients)
        for q in clients:
            try:
                if q.full():
                    try:
                        q.get_nowait()
                    except queue.Empty:
                        pass
                q.put_nowait(msg)
            except queue.Full:
                pass

    def _broadcast(self, event_name: str, data: dict[str, Any]) -> None:
        payload = json.dumps(data, ensure_ascii=False)
        self._send_sse_raw(f"event: {event_name}\ndata: {payload}\n\n")

    def _resolve_starbox_apk(self) -> Path | None:
        local_apk = _starbox_plugin_dir(self.app_root) / "StarBox.apk"
        if local_apk.is_file():
            return local_apk
        if STARBOX_FALLBACK_APK.is_file():
            return STARBOX_FALLBACK_APK
        return None

    def _resolve_mobile_html(self) -> bytes:
        candidates: list[Path] = []
        if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
            candidates.append(Path(getattr(sys, "_MEIPASS")) / "ui" / "mobile" / "index.html")
        candidates.append(self.app_root / "ui" / "mobile" / "index.html")
        candidates.append(Path(__file__).resolve().parents[3] / "ui" / "mobile" / "index.html")
        for p in candidates:
            if p.is_file():
                try:
                    return p.read_bytes()
                except OSError:
                    continue
        return _FALLBACK_HTML.encode("utf-8")

    # ------------------------------------------------------------------
    # Lifecycle: start / stop / info
    # ------------------------------------------------------------------
    def start(self) -> dict[str, Any]:
        with self._lock:
            if self._running and self._server is not None:
                return self.info()
            self._stop_event.clear()
            self._error = ""
            handler_cls = self._make_handler()
            try:
                srv = _ThreadingBridgeHTTPServer(("0.0.0.0", self.port), handler_cls)
            except OSError as exc:
                self._error = f"端口 {self.port} 启动失败：{exc}"
                self._running = False
                return self.info()
            self.port = int(srv.server_address[1])
            self._server = srv
            self._running = True
            self._thread = threading.Thread(
                target=srv.serve_forever,
                kwargs={"poll_interval": 0.25},
                daemon=True,
                name="VerseMobileBridge",
            )
            self._thread.start()
            return self.info()

    def stop(self) -> None:
        with self._lock:
            self._stop_event.set()
            srv, self._server = self._server, None
            thread, self._thread = self._thread, None
            self._running = False
            clients = list(self._clients)
        for q in clients:
            try:
                q.put_nowait(None)
            except queue.Full:
                pass
        if srv is not None:
            try:
                srv.shutdown()
            except Exception:
                pass
            try:
                srv.server_close()
            except Exception:
                pass
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)

    def info(self) -> dict[str, Any]:
        with self._lock:
            return {
                "running": self._running,
                "port": self.port,
                "pairing_code": self.pairing_code,
                "urls": _lan_urls(self.port),
                "clients": len(self._clients),
                "error": self._error,
            }

    # ------------------------------------------------------------------
    # HTTP Handler
    # ------------------------------------------------------------------
    def _make_handler(self) -> type[BaseHTTPRequestHandler]:
        bridge = self

        class BridgeRequestHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_request(self, code="-", size="-"):
                path = urlparse(self.path).path
                if self.client_address[0] != "127.0.0.1" and path in (
                    "/events", "/api/pair", "/api/session", "/api/actions", "/api/ship-info", "/api/ship-image"):
                    with bridge._lock:
                        bridge._lan_results[self.command + " " + path] = int(code)

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                # Silence default stderr access logs to avoid leaking tokens/query params.
                return

            def _send_json(self, payload: dict[str, Any], code: int = 200) -> None:
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Headers", "Content-Type, X-MFD-Token")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.end_headers()
                self.wfile.write(body)

            def _read_json_body(self) -> dict[str, Any] | None:
                try:
                    length = int(self.headers.get("Content-Length") or "0")
                except ValueError:
                    return None
                if length < 0 or length > MAX_BODY_BYTES:
                    return None
                raw = self.rfile.read(length) if length > 0 else b"{}"
                try:
                    data = json.loads(raw.decode("utf-8"))
                    return data if isinstance(data, dict) else None
                except (UnicodeDecodeError, json.JSONDecodeError):
                    return None

            def _auth_state(self, query: dict[str, list[str]]) -> bool:
                h_tok = self.headers.get("X-MFD-Token") or ""
                q_tok = (query.get("token") or [""])[0]
                return bridge._is_authorized(h_tok, q_tok)

            def do_OPTIONS(self) -> None:  # noqa: N802
                self.send_response(204)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Headers", "Content-Type, X-MFD-Token")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_GET(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                p = parsed.path
                query = parse_qs(parsed.query)
                authed = self._auth_state(query)

                # Static Mobile PWA
                if p in ("/", "/index.html"):
                    html_bytes = bridge._resolve_mobile_html()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(html_bytes)))
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                    self.wfile.write(html_bytes)
                    return

                # Public StarBox Android APK download (same as StarBox bridge)
                if p in ("/StarBox.apk", "/app.apk"):
                    apk_path = bridge._resolve_starbox_apk()
                    if apk_path is None:
                        msg = b"StarBox.apk not installed"
                        self.send_response(404)
                        self.send_header("Content-Type", "text/plain; charset=utf-8")
                        self.send_header("Content-Length", str(len(msg)))
                        self.end_headers()
                        self.wfile.write(msg)
                        return
                    try:
                        size = apk_path.stat().st_size
                        self.send_response(200)
                        self.send_header("Content-Type", "application/vnd.android.package-archive")
                        self.send_header("Content-Length", str(size))
                        self.send_header("Content-Disposition", 'attachment; filename="StarBox.apk"')
                        self.send_header("Cache-Control", "no-cache")
                        self.end_headers()
                        with apk_path.open("rb") as fh:
                            while True:
                                chunk = fh.read(65536)
                                if not chunk:
                                    break
                                self.wfile.write(chunk)
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        pass
                    return

                # Public StarBox discovery & challenge endpoints
                if p == "/api/status":
                    self._send_json(bridge._public_status() if authed else bridge._discovery_status())
                    return

                if p == "/api/hello":
                    nonce = (query.get("nonce") or [""])[0]
                    if not _NONCE_RE.match(nonce):
                        self._send_json({"ok": False, "error": "bad nonce"}, 400)
                        return
                    self._send_json({
                        "mfd": "starbox",
                        "version": BRIDGE_VERSION,
                        "proof": bridge._hello_proof(nonce),
                    })
                    return

                if p == "/api/update":
                    upd = check_starbox_update(bridge.app_root)
                    if upd.get("ok"):
                        self._send_json({
                            "ok": True,
                            "latest": upd.get("latest", ""),
                            "tag": upd.get("tag", ""),
                            "htmlUrl": upd.get("html_url", ""),
                            "apkUrl": upd.get("apk_url", ""),
                            "notes": upd.get("notes", ""),
                        })
                    else:
                        self._send_json({"ok": False, "error": upd.get("error", "update check failed")})
                    return

                # Protected endpoints
                if (p == "/events" or p.startswith("/api/")) and not authed:
                    self._send_json({"ok": False, "error": "unauthorized", "authRequired": True}, 401)
                    return

                if p in ("/api/ship-info", "/api/ship-image"):
                    ship = _ship(query.get("cls", [""])[0][:256], query.get("name", [""])[0][:256])
                    if p.endswith("info"):
                        self._send_json(dict(ship, ok=True) if ship else {"ok": False})
                    elif not ship:
                        self._send_json({"ok": False, "error": "ship not found"}, 404)
                    else:
                        try:
                            mime, data = _ship_image(ship["id"])
                        except (OSError, ValueError, urllib.error.URLError):
                            self._send_json({"ok":False, "error":"image fetch failed"}, 502)
                            return
                        self.send_response(200)
                        self.send_header("Content-Type", mime)
                        self.send_header("Content-Length", str(len(data)))
                        self.send_header("Cache-Control", "public, max-age=86400")
                        self.send_header("X-Ship-Id", ship["id"])
                        self.end_headers()
                        self.wfile.write(data)
                    return

                if p == "/api/actions":
                    try:
                        keys, available = bridge._catalog(query.get("fresh") == ["1"])
                    except Exception:
                        self._send_json({"ok": False, "error": "game actions unavailable"})
                        return
                    self._send_json({
                        "ok": True,
                        "keys": keys,
                        "actions": available,
                        "fetchedAt": int(time.time() * 1000),
                    })
                    return

                if p == "/api/vc/config":
                    try:
                        cfg = bridge._get_config()
                    except Exception:
                        cfg = {}
                    self._send_json(_sanitize_config(cfg))
                    return

                if p == "/events":
                    self._handle_sse()
                    return

                self._send_json({"ok": False, "error": "not found"}, 404)

            def do_POST(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                p = parsed.path
                query = parse_qs(parsed.query)

                # Public pairing endpoint (rate-limited per IP)
                if p == "/api/pair":
                    ip = (self.client_address[0] if self.client_address else "?")
                    if bridge._is_pair_blocked(ip):
                        self._send_json({"ok": False, "error": "too many attempts"}, 429)
                        return
                    body = self._read_json_body()
                    if body is None:
                        bridge._note_pair_failure(ip)
                        self._send_json({"ok": False, "error": "bad request"}, 400)
                        return
                    code = str(body.get("code") or "").strip()
                    if hmac.compare_digest(code, bridge.pairing_code):
                        bridge._clear_pair_failures(ip)
                        self._send_json({"ok": True, "token": bridge.device_token})
                    else:
                        bridge._note_pair_failure(ip)
                        self._send_json({"ok": False, "error": "bad pairing code"}, 401)
                    return

                # Protected POST endpoints
                if not self._auth_state(query):
                    self._send_json({"ok": False, "error": "unauthorized", "authRequired": True}, 401)
                    return

                body = self._read_json_body()
                if body is None:
                    self._send_json({"ok": False, "error": "invalid json body"}, 400)
                    return

                if p == "/api/session":
                    pp = body.get("passphrase")
                    ep = body.get("endpoint")
                    pp_val = pp.strip() if isinstance(pp, str) else None
                    ep_val = ep.strip() if isinstance(ep, str) else None
                    if bridge._update_session is not None:
                        try:
                            res = bridge._update_session(pp_val, ep_val)
                            if not isinstance(res, dict):
                                res = {"ok": True}
                        except Exception:
                            res = {"ok": False, "error": "session update failed"}
                    else:
                        res = {
                            "ok": True,
                            "passphraseSource": "override" if pp_val else "profile",
                            "endpoint": ep_val or "127.0.0.1:2942",
                        }
                    bridge._broadcast("status", {"now": int(time.time() * 1000), "status": bridge._public_status()})
                    self._send_json({
                        "ok": bool(res.get("ok", True)),
                        "passphraseSource": str(res.get("passphraseSource") or ("override" if pp_val else "profile")),
                        "endpoint": str(res.get("endpoint") or ep_val or "127.0.0.1:2942"),
                    })
                    return

                if p == "/api/trigger":
                    action = str(body.get("action") or "").strip()
                    key = str(body.get("key") or "").strip()
                    canon, err = resolve_safe_action(action=action, key=key)
                    if not canon:
                        code = 400 if err == "missing_action" else 403
                        self._send_json({"ok": False, "error": err}, code)
                        return
                    try:
                        res = bridge._trigger_action(canon)
                        if not isinstance(res, dict):
                            res = {"ok": bool(res), "message": ""}
                    except Exception:
                        res = {"ok": False, "message": "动作执行异常。"}
                    ok = bool(res.get("ok"))
                    self._send_json({
                        "ok": ok,
                        "action": canon,
                        "status": "TRIGGER_GAME_ACTION_STATUS_OK" if ok else "TRIGGER_GAME_ACTION_STATUS_FAILED",
                        "message": str(res.get("message") or ""),
                    })
                    return

                if p == "/api/vc/toggle":
                    key = str(body.get("key") or "").strip()
                    val = body.get("value")
                    valid_key = key in ("mute", "sfx", "all_alerts") or bool(_TOGGLE_KEY_RE.match(key))
                    if not valid_key or not isinstance(val, bool):
                        self._send_json({"ok": False, "error": "invalid toggle key or value"}, 400)
                        return
                    try:
                        bridge._apply_toggle(key, val)
                    except Exception:
                        self._send_json({"ok": False, "error": "failed to apply toggle"}, 500)
                        return
                    try:
                        cfg = bridge._get_config()
                    except Exception:
                        cfg = {}
                    self._send_json(_sanitize_config(cfg))
                    return

                if p == "/api/vc/command":
                    text = str(body.get("text") or "").strip()
                    if not text or len(text) > 500:
                        self._send_json({"ok": False, "error": "invalid command text"}, 400)
                        return
                    try:
                        res = bridge._ask_copilot(text)
                        if not isinstance(res, dict):
                            res = {"ok": True, "reply": str(res or "")}
                    except Exception:
                        res = {"ok": False, "reply": "指令处理失败。"}
                    self._send_json({
                        "ok": bool(res.get("ok", True)),
                        "reply": str(res.get("reply") or res.get("message") or ""),
                    })
                    return

                self._send_json({"ok": False, "error": "not found"}, 404)

            def _handle_sse(self) -> None:
                q: queue.Queue[str | None] = queue.Queue(maxsize=16)
                with bridge._lock:
                    bridge._clients.add(q)
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                    self.send_header("Cache-Control", "no-cache, no-transform")
                    self.send_header("Connection", "keep-alive")
                    self.send_header("X-Accel-Buffering", "no")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.end_headers()

                    self.wfile.write(b"retry: 1000\n\n")
                    status_payload = json.dumps(
                        {"now": int(time.time() * 1000), "status": bridge._public_status()},
                        ensure_ascii=False,
                    )
                    self.wfile.write(f"event: status\ndata: {status_payload}\n\n".encode("utf-8"))

                    with bridge._lock:
                        proto_frame = bridge._proto_frame
                        snap = bridge._last_snapshot
                    if snap is None:
                        snap = bridge._current_snapshot()
                    frame_payload = json.dumps(
                        {
                            "now": int(time.time() * 1000),
                            "status": bridge._public_status(),
                            "frame": _wire_frame(proto_frame, snap),
                            "vc": snap,
                        },
                        ensure_ascii=False,
                    )
                    self.wfile.write(f"event: frame\ndata: {frame_payload}\n\n".encode("utf-8"))
                    self.wfile.flush()

                    while not bridge._stop_event.is_set():
                        try:
                            chunk = q.get(timeout=SSE_HEARTBEAT_SEC)
                        except queue.Empty:
                            self.wfile.write(b": hb\n\n")
                            self.wfile.flush()
                            continue
                        if chunk is None:
                            break
                        self.wfile.write(chunk.encode("utf-8"))
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    pass
                finally:
                    with bridge._lock:
                        bridge._clients.discard(q)

        return BridgeRequestHandler
