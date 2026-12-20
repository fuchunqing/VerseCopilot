"""Built-in Star Citizen 5.0 Quantum Drive & ship tank database (Erkul / SPViewer reference).

Used to estimate quantum jump duration and fuel consumption before/at jump start.
Live jump measurements in FastAlerts can further calibrate per-ship fuel burn.
"""
from __future__ import annotations

# key: {name, size, speed_mms (Mm/s), burn_scu_per_gm (SCU per 1 Gm = 1e9 m)}
QUANTUM_DRIVES: dict[str, dict] = {
    # Size 1 (Small / Fighters)
    "atlas": {"name": "Atlas (S1 民用A · 均衡)", "size": 1, "speed_mms": 259.0, "burn_scu_per_gm": 0.0115},
    "foxfire": {"name": "FoxFire (S1 竞速B · 最快)", "size": 1, "speed_mms": 263.0, "burn_scu_per_gm": 0.0145},
    "vk-00": {"name": "VK-00 (S1 军用A · 高耗)", "size": 1, "speed_mms": 255.0, "burn_scu_per_gm": 0.0210},
    "lightfire": {"name": "LightFire (S1 省油远航)", "size": 1, "speed_mms": 225.0, "burn_scu_per_gm": 0.0092},
    "spectre": {"name": "Spectre (S1 隐身A)", "size": 1, "speed_mms": 242.0, "burn_scu_per_gm": 0.0135},
    "voyage": {"name": "Voyage (S1 民用B)", "size": 1, "speed_mms": 245.0, "burn_scu_per_gm": 0.0120},
    "beacon": {"name": "Beacon (S1 军用B)", "size": 1, "speed_mms": 248.0, "burn_scu_per_gm": 0.0185},
    "expedition": {"name": "Expedition (S1 民用C)", "size": 1, "speed_mms": 235.0, "burn_scu_per_gm": 0.0112},
    "goliath": {"name": "Goliath (S1 工业A)", "size": 1, "speed_mms": 215.0, "burn_scu_per_gm": 0.0102},
    # Size 2 (Medium / Heavy Fighters / Multi-crew)
    "hemera": {"name": "Hemera (S2 民用A · 全能)", "size": 2, "speed_mms": 326.0, "burn_scu_per_gm": 0.0220},
    "sunfire": {"name": "SunFire (S2 竞速 · 最快)", "size": 2, "speed_mms": 331.0, "burn_scu_per_gm": 0.0265},
    "xl-1": {"name": "XL-1 (S2 军用A · 高耗)", "size": 2, "speed_mms": 320.0, "burn_scu_per_gm": 0.0340},
    "sparkfire": {"name": "SparkFire (S2 省油远航)", "size": 2, "speed_mms": 290.0, "burn_scu_per_gm": 0.0180},
    "crossfield": {"name": "Crossfield (S2 军用B)", "size": 2, "speed_mms": 312.0, "burn_scu_per_gm": 0.0310},
    "yeager": {"name": "Yeager (S2 民用B)", "size": 2, "speed_mms": 308.0, "burn_scu_per_gm": 0.0235},
    "spicule": {"name": "Spicule (S2 隐身A)", "size": 2, "speed_mms": 300.0, "burn_scu_per_gm": 0.0245},
    "bolon": {"name": "Bolon (S2 工业A)", "size": 2, "speed_mms": 282.0, "burn_scu_per_gm": 0.0195},
    # Size 3 (Large / Capital)
    "erebos": {"name": "Erebos (S3 最快)", "size": 3, "speed_mms": 629.0, "burn_scu_per_gm": 0.0560},
    "agni": {"name": "Agni (S3 远航省油)", "size": 3, "speed_mms": 585.0, "burn_scu_per_gm": 0.0410},
    "ts-2": {"name": "TS-2 (S3 军用A)", "size": 3, "speed_mms": 610.0, "burn_scu_per_gm": 0.0680},
    "pontes": {"name": "Pontes (S3 民用A)", "size": 3, "speed_mms": 595.0, "burn_scu_per_gm": 0.0490},
    "kama": {"name": "Kama (S3 工业A)", "size": 3, "speed_mms": 560.0, "burn_scu_per_gm": 0.0430},
}

# Ship keyword -> (default_drive_key, quantum_tank_scu)
SHIP_QT_DEFAULTS: tuple[tuple[str, str, float], ...] = (
    # Small (S1)
    ("l-22", "atlas", 0.65),
    ("alpha wolf", "atlas", 0.65),
    ("gladius", "beacon", 0.65),
    ("arrow", "expedition", 0.58),
    ("hornet", "expedition", 0.72),
    ("sabre", "spectre", 0.75),
    ("avenger", "expedition", 0.78),
    ("aurora", "expedition", 0.68),
    ("mustang", "expedition", 0.65),
    ("cutter", "lightfire", 1.80),
    ("pisces", "expedition", 0.70),
    ("100i", "voyage", 0.75),
    ("300i", "voyage", 0.85),
    ("325a", "voyage", 0.80),
    ("nomad", "voyage", 0.90),
    ("syulen", "voyage", 1.10),
    ("buccaneer", "beacon", 0.65),
    ("talon", "spectre", 0.65),
    ("vulture", "goliath", 0.95),
    ("prospector", "goliath", 0.95),
    ("f8c", "beacon", 1.15),
    ("intrepid", "voyage", 1.10),
    # Medium (S2)
    ("cutlass", "yeager", 1.80),
    ("c1 spirit", "yeager", 2.00),
    ("a1 spirit", "yeager", 1.85),
    ("zeus", "hemera", 2.60),
    ("freelancer", "yeager", 2.40),
    ("constellation", "bolon", 3.00),
    ("corsair", "xl-1", 3.00),
    ("vanguard", "crossfield", 2.40),
    ("guardian", "crossfield", 2.20),
    ("mercury", "yeager", 3.60),
    ("star runner", "yeager", 3.60),
    ("400i", "hemera", 3.20),
    ("redeemer", "crossfield", 2.60),
    ("starlancer", "hemera", 3.80),
    ("apollo", "hemera", 2.80),
    ("mole", "bolon", 2.80),
    # Large (S3)
    ("hercules", "pontes", 14.0),
    ("c2", "pontes", 14.0),
    ("m2", "pontes", 14.0),
    ("a2", "pontes", 14.0),
    ("caterpillar", "kama", 11.0),
    ("carrack", "agni", 22.0),
    ("600i", "pontes", 9.0),
    ("890", "pontes", 24.0),
    ("reclaimer", "kama", 18.0),
    ("hammerhead", "ts-2", 14.0),
    ("polaris", "ts-2", 32.0),
    ("hull c", "agni", 20.0),
)


def lookup_ship_quantum(ship_name: str, override_drive: str = "auto") -> tuple[dict, float]:
    """Return (drive_spec, tank_scu) for a ship name and optional UI drive override."""
    name_l = (ship_name or "").strip().lower()
    drive_key = "atlas"
    tank_scu = 1.0
    for kw, def_drv, cap in SHIP_QT_DEFAULTS:
        if kw in name_l:
            drive_key, tank_scu = def_drv, cap
            break
    ov = (override_drive or "auto").strip().lower()
    if ov != "auto" and ov in QUANTUM_DRIVES:
        drive_key = ov
        if tank_scu == 1.0:
            sz = QUANTUM_DRIVES[drive_key]["size"]
            tank_scu = {1: 0.75, 2: 2.4, 3: 14.0}.get(sz, 1.0)
    return QUANTUM_DRIVES.get(drive_key, QUANTUM_DRIVES["atlas"]), tank_scu


def estimate_jump(
    ship_name: str,
    dist_m: float | None,
    eta_s: float | None = None,
    override_drive: str = "auto",
) -> dict | None:
    """Estimate jump duration (s) and fuel cost (% of tank) from distance & drive specs."""
    if not dist_m or dist_m <= 0:
        return None
    drive, tank_scu = lookup_ship_quantum(ship_name, override_drive)
    dist_gm = dist_m / 1_000_000_000.0
    speed_mps = drive["speed_mms"] * 1_000_000.0
    est_eta = eta_s if (eta_s is not None and eta_s > 0) else (dist_m / speed_mps + 8.0)
    cost_scu = dist_gm * drive["burn_scu_per_gm"]
    cost_pct = (cost_scu / max(tank_scu, 0.1)) * 100.0
    return {
        "drive_name": drive["name"],
        "est_eta_s": round(est_eta, 1),
        "cost_pct": round(cost_pct, 2),
        "tank_scu": tank_scu,
    }


# Approximate 2D star-map coordinates (system, x_gm, y_gm, body_group) in Gigameters (1 Gm = 1 million km).
# Enables pre-jump distance/time/fuel estimation while locked before CIG telemetry emits remaining_distance_m.
_STARMAP_NODES: tuple[tuple[tuple[str, ...], str, float, float, str], ...] = (
    # Stanton System
    (("hurston", "赫斯顿", "lorville", "罗威尔", "everus", "埃弗勒斯", "arial", "aberdeen", "magda", "ita"), "stanton", 12.85, 0.0, "hurston"),
    (("crusader", "十字军", "orison", "奥里森", "seraphim", "炽天使", "grim hex", "grimhex", "格里姆", "cellin", "daymar", "yela"), "stanton", -18.96, -2.66, "crusader"),
    (("arccorp", "弧光", "area18", "area 18", "18区", "baijini", "白鸡", "lyria", "wala"), "stanton", 18.59, -22.15, "arccorp"),
    (("microtech", "微科", "new babbage", "新巴贝奇", "tressler", "特雷斯勒", "calliope", "clio", "euterpe"), "stanton", 22.46, 37.19, "microtech"),
    (("hur-l1",), "stanton", 11.5, 0.0, "hur-l1"),
    (("hur-l2",), "stanton", 14.2, 0.0, "hur-l2"),
    (("hur-l3",), "stanton", -12.85, 0.0, "hur-l3"),
    (("hur-l4",), "stanton", 6.4, 11.1, "hur-l4"),
    (("hur-l5",), "stanton", 6.4, -11.1, "hur-l5"),
    (("cru-l1",), "stanton", -17.0, -2.4, "cru-l1"),
    (("cru-l4",), "stanton", -7.2, -17.7, "cru-l4"),
    (("cru-l5",), "stanton", -11.8, 15.1, "cru-l5"),
    (("arc-l1",), "stanton", 16.7, -19.9, "arc-l1"),
    (("arc-l2",), "stanton", 20.5, -24.4, "arc-l2"),
    (("mic-l1",), "stanton", 20.2, 33.5, "mic-l1"),
    (("mic-l2",), "stanton", 24.7, 40.9, "mic-l2"),
    (("pyro gateway", "派罗星门"), "stanton", 28.5, -26.0, "stanton-pyro-gate"),
    # Pyro System
    (("pyro i", "pyro 1"), "pyro", 22.0, 29.0, "pyro1"),
    (("pyro ii", "pyro 2", "monox", "checkmate"), "pyro", -34.0, 24.0, "pyro2"),
    (("pyro iii", "pyro 3", "bloom", "orbituary"), "pyro", 42.0, -28.0, "pyro3"),
    (("pyro iv", "pyro 4"), "pyro", -48.0, -30.0, "pyro4"),
    (("pyro v", "pyro 5", "ignis", "vatra", "adir", "fairo", "fuego", "vuur"), "pyro", 55.0, 26.0, "pyro5"),
    (("pyro vi", "pyro 6", "terminus", "ruin station", "废墟空间站"), "pyro", -64.0, -24.0, "pyro6"),
    (("stanton gateway", "斯坦顿星门"), "pyro", -30.0, 35.0, "pyro-stanton-gate"),
    # Nyx System
    (("nyx i", "nyx 1"), "nyx", 15.0, 8.0, "nyx1"),
    (("nyx ii", "nyx 2"), "nyx", -24.0, 18.0, "nyx2"),
    (("nyx iii", "nyx 3"), "nyx", 32.0, -26.0, "nyx3"),
    (("delamar", "levski", "列夫斯基"), "nyx", -14.0, -19.0, "delamar"),
)


def _match_node(text: str):
    t = (text or "").strip().lower()
    if not t:
        return None
    # Match longest keyword first so "pyro iii" matches before "pyro i"
    best = None
    best_len = 0
    for kws, sys_name, x, y, grp in _STARMAP_NODES:
        for kw in kws:
            if kw in t and len(kw) > best_len:
                best = (sys_name, x, y, grp)
                best_len = len(kw)
    return best


def estimate_starmap_distance_m(origin_text: str, dest_text: str) -> float | None:
    """Estimate approximate distance in meters between two named Star Citizen locations."""
    d_low = (dest_text or "").strip().lower()
    if not d_low:
        return None
    a = _match_node(origin_text)
    b = _match_node(dest_text)
    if a and b and a[0] == b[0]:
        if a[3] == b[3]:
            # Same planetary system (e.g. planet <-> moon/station): ~60,000 km rough local hop
            return 60_000_000.0
        dx, dy = b[1] - a[1], b[2] - a[2]
        dist_gm = (dx * dx + dy * dy) ** 0.5
        return dist_gm * 1_000_000_000.0
    # Local orbital markers / surface outposts / mining facilities around current planet (~400 km short hop)
    if any(k in d_low for k in (
        "om-", "om ", "shubin", "mining", "outpost", "bunker", "aid shelter", "distribution",
        "舒宾", "矿场", "前哨", "哨站", "运营中心", "设施", "救援", "基地",
    )):
        return 400_000.0
    return None
