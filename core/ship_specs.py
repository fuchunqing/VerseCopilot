"""Online + offline Star Citizen ship specifications lookup for boarding self-check.

Uses the open community Star Citizen Wiki API (https://api.star-citizen.wiki/api/v2/vehicles/...)
which tracks live unpacked game specs (same source as Erkul / SPViewer) for all small, medium,
and capital ships, with a built-in offline table and persistent local JSON cache.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

WIKI_API_BASE = "https://api.star-citizen.wiki/api/v2/vehicles/"

# Offline baseline for popular small / medium / large / capital ships (pilot-controlled weapons).
BUILTIN_PILOT_WEAPONS: dict[str, int] = {
    # Small fighters & starters
    "gladius": 3, "arrow": 3, "avenger": 3, "hornet": 4, "f7c": 4, "f7a": 4,
    "sabre": 4, "buccaneer": 5, "hawk": 6, "talon": 2, "blade": 2, "defender": 4,
    "mustang": 2, "aurora": 2, "100i": 2, "125a": 2, "135c": 2, "300i": 3,
    "315p": 2, "325a": 3, "350r": 3, "m50": 2, "m80": 4, "pisces": 2, "c8x": 4,
    "cutter": 2, "nomad": 3, "reliant": 4, "khartu": 2, "santok": 4, "syulen": 3,
    "fury": 4, "merlin": 3, "archimedes": 4, "alpha wolf": 2, "l-22": 2,
    "vanguard": 5, "f8c": 8, "guardian": 2, "scorpius": 4, "hurricane": 2,
    "ares": 1, "eclipse": 2, "prowler": 4, "mantis": 2, "intrepid": 1,
    # Medium multi-crew
    "cutlass": 4, "freelancer": 4, "spirit": 4, "c1": 4, "a1": 4, "zeus": 2,
    "constellation": 4, "corsair": 6, "400i": 2, "mercury": 2, "valkyrie": 2,
    "terrapin": 2, "vulture": 2, "prospector": 1, "raft": 2, "mole": 0,
    "redeemer": 4, "retaliator": 0, "paladin": 4, "apollo": 2,
    # Large & Capital ships
    "600i": 3, "hercules": 2, "c2": 2, "m2": 2, "a2": 2, "caterpillar": 2,
    "starfarer": 4, "carrack": 0, "reclaimer": 0, "hammerhead": 0,
    "890 jump": 0, "polaris": 0, "idris": 1, "perseus": 0, "hull c": 0,
    "odyssey": 0, "merchantman": 2,
}

_CN_TO_EN_HINTS: tuple[tuple[str, str], ...] = (
    ("起源", "Origin"), ("圣盾", "Aegis"), ("铁砧", "Anvil"), ("德雷克", "Drake"),
    ("十字军", "Crusader"), ("克鲁格", "Kruger"), ("罗伯茨", "RSI"), ("巴努", "Banu"),
    ("希安", "Aopoa"), ("埃斯佩里亚", "Esperia"), ("阿尔戈", "Argo"),
    ("头狼", "Alpha Wolf"), ("短剑", "Gladius"), ("大黄蜂", "Hornet"), ("箭矢", "Arrow"),
    ("弯刀", "Cutlass"), ("海盗船", "Corsair"), ("星座", "Constellation"),
    ("大力神", "Hercules"), ("克拉克", "Carrack"), ("北极星", "Polaris"),
    ("伊德里斯", "Idris"), ("锤头鲨", "Hammerhead"), ("跃迁", "Jump"),
)

_cache_lock = threading.Lock()
_mem_cache: dict[str, dict[str, Any]] = {}
_inflight: set[str] = set()


def _extract_english_name(ship_name: str) -> str:
    raw = str(ship_name or "").strip()
    if not raw:
        return ""
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    # Prefer a line containing mostly ASCII letters (SC bilingual names put English on line 2).
    for ln in reversed(lines):
        if re.search(r"[A-Za-z]{2,}", ln):
            cleaned = re.sub(r"\(Mock\)|\(Standby\)", "", ln, flags=re.I).strip()
            return cleaned
    text = lines[0]
    for cn, en in _CN_TO_EN_HINTS:
        text = text.replace(cn, en)
    return text.strip()


def _normalize_key(ship_name: str) -> str:
    en = _extract_english_name(ship_name).lower()
    return re.sub(r"[^a-z0-9]+", " ", en).strip()


def _builtin_lookup(norm_key: str) -> dict[str, Any] | None:
    if not norm_key:
        return None
    for k, cnt in sorted(BUILTIN_PILOT_WEAPONS.items(), key=lambda x: -len(x[0])):
        if k in norm_key:
            return {"pilot_weapons": cnt, "source": "builtin"}
    return None


def _load_disk_cache(cache_file: Path) -> dict[str, dict[str, Any]]:
    try:
        if cache_file.is_file():
            data = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except (OSError, ValueError):
        pass
    return {}


def _save_disk_cache(cache_file: Path, data: dict[str, dict[str, Any]]) -> None:
    try:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(cache_file)
    except OSError:
        pass


def _parse_wiki_pilot_weapons(data: dict[str, Any]) -> int | None:
    """Estimate pilot-controlled weapon count from SC Wiki vehicle JSON."""
    # Prefer direct weapon_snapshot / components mounts
    comps = data.get("components")
    if isinstance(comps, list):
        total = 0
        found = False
        for c in comps:
            if not isinstance(c, dict):
                continue
            ctype = str(c.get("type") or "").lower()
            if ctype == "weapons":
                mounts = int(c.get("mounts") or 1)
                qty = int(c.get("quantity") or 1)
                total += max(1, mounts) * max(1, qty)
                found = True
        if found:
            return total
    wpn = data.get("weaponry")
    if isinstance(wpn, dict):
        for k in ("pilot_weapons", "weapon_count", "total"):
            if isinstance(wpn.get(k), int):
                return int(wpn[k])
    return None


def _fetch_online_spec(en_name: str, timeout: float = 4.0) -> dict[str, Any] | None:
    # Try full English name, then name without manufacturer prefix (e.g. "Origin 600i" -> "600i")
    candidates = [en_name]
    parts = en_name.split()
    if len(parts) >= 2:
        candidates.append(" ".join(parts[1:]))
    for cand in candidates:
        slug = urllib.parse.quote(cand.strip())
        if not slug:
            continue
        url = f"{WIKI_API_BASE}{slug}?include=components"
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "VerseCopilot/0.2.0", "Accept": "application/json"},
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if getattr(resp, "status", 200) != 200:
                    continue
                payload = json.loads(resp.read().decode("utf-8", errors="replace"))
            d = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(d, dict):
                continue
            pw = _parse_wiki_pilot_weapons(d)
            if pw is not None:
                return {
                    "name": str(d.get("name") or cand),
                    "pilot_weapons": pw,
                    "health": d.get("health"),
                    "source": "sc_wiki",
                    "fetched_at": int(time.time()),
                }
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, ValueError):
            continue
    return None


def prefetch_ship_spec_async(ship_name: str, cache_dir: Path | None = None) -> None:
    """Start a non-blocking background lookup while the ship self-check settles."""
    norm = _normalize_key(ship_name)
    en = _extract_english_name(ship_name)
    if not norm or not en:
        return
    cache_file = (cache_dir or Path.cwd()) / "ship_specs_cache.json"
    with _cache_lock:
        if norm in _mem_cache or norm in _inflight:
            return
        disk = _load_disk_cache(cache_file)
        if norm in disk:
            _mem_cache[norm] = disk[norm]
            return
        _inflight.add(norm)

    def _run() -> None:
        try:
            spec = _fetch_online_spec(en, timeout=4.0)
            if spec:
                with _cache_lock:
                    _mem_cache[norm] = spec
                    disk_now = _load_disk_cache(cache_file)
                    disk_now[norm] = spec
                    _save_disk_cache(cache_file, disk_now)
        finally:
            with _cache_lock:
                _inflight.discard(norm)

    threading.Thread(target=_run, daemon=True, name="ShipSpecLookup").start()


def get_cached_ship_spec(ship_name: str, cache_dir: Path | None = None) -> dict[str, Any] | None:
    """Zero-latency read from memory cache -> disk cache -> built-in ship specs table."""
    norm = _normalize_key(ship_name)
    if not norm:
        return None
    with _cache_lock:
        if norm in _mem_cache:
            return dict(_mem_cache[norm])
    cache_file = (cache_dir or Path.cwd()) / "ship_specs_cache.json"
    disk = _load_disk_cache(cache_file)
    if norm in disk:
        with _cache_lock:
            _mem_cache[norm] = disk[norm]
        return dict(disk[norm])
    return _builtin_lookup(norm)


# ---------------------------------------------------------------------------
# RSI Public Citizen Profile Rank / Title Lookup (for fun departure easter egg)
# ---------------------------------------------------------------------------
_RSI_RANK_ZH: dict[str, str] = {
    "high admiral": "高级上将",
    "grand admiral": "海军大将",
    "space marshal": "太空元帅",
    "wing commander": "联队指挥官",
    "praetorian": "禁卫指挥官",
    "legatus navium": "舰队总督",
    "rear admiral": "海军少将",
    "vice admiral": "海军中将",
    "colonel": "上校",
    "bounty hunter": "赏金猎人",
    "mercenary": "雇佣兵",
    "scout": "侦察兵",
    "freelancer": "自由航行员",
    "explorer": "星际探索者",
    "civilian": "星际公民",
    "backer": "星际公民",
    "concierge": "贵宾指挥官",
    "star citizen": "星际公民",
}

_citizen_lock = threading.Lock()
_citizen_mem: dict[str, str] = {}
_citizen_inflight: set[str] = set()


def _translate_rsi_rank(raw_title: str) -> str:
    t = re.sub(r"\s+", " ", str(raw_title or "")).strip()
    if not t:
        return "星际公民"
    low = t.lower()
    if low in _RSI_RANK_ZH:
        return _RSI_RANK_ZH[low]
    for en, zh in _RSI_RANK_ZH.items():
        if en in low:
            return zh
    return t


def _fetch_rsi_rank(handle: str, timeout: float = 5.0) -> str | None:
    safe_h = urllib.parse.quote(handle.strip())
    if not safe_h:
        return None
    url = f"https://robertsspaceindustries.com/en/citizens/{safe_h}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) VerseCopilot/0.2.0",
            "Accept": "text/html,application/xhtml+xml",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if getattr(resp, "status", 200) != 200:
                return None
            html = resp.read(200_000).decode("utf-8", errors="replace")
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError):
        return None
    m = re.search(r'<span class="icon">\s*<img[^>]+>\s*</span>\s*<span class="value">([^<]{2,48})</span>', html, re.I)
    if not m:
        m = re.search(r'class="value"\s*>\s*(High Admiral|Grand Admiral|Space Marshal|Wing Commander|Praetorian|Legatus Navium|Rear Admiral|Vice Admiral|Colonel|Bounty Hunter|Mercenary|Scout|Freelancer|Explorer|Civilian|Concierge|Star Citizen)\s*<', html, re.I)
    if m:
        return _translate_rsi_rank(m.group(1))
    return None


def prefetch_citizen_rank_async(handle: str, cache_dir: Path | None = None) -> None:
    h = str(handle or "").strip()
    if not h or len(h) < 2:
        return
    key = h.lower()
    cache_file = (cache_dir or Path.cwd()) / "citizen_cache.json"
    with _citizen_lock:
        if key in _citizen_mem or key in _citizen_inflight:
            return
        disk = _load_disk_cache(cache_file)
        if key in disk and isinstance(disk[key], dict) and disk[key].get("rank"):
            _citizen_mem[key] = str(disk[key]["rank"])
            return
        _citizen_inflight.add(key)

    def _run() -> None:
        try:
            rank = _fetch_rsi_rank(h) or "星际公民"
            with _citizen_lock:
                _citizen_mem[key] = rank
                disk_now = _load_disk_cache(cache_file)
                disk_now[key] = {"rank": rank, "fetched_at": int(time.time())}
                _save_disk_cache(cache_file, disk_now)
        finally:
            with _citizen_lock:
                _citizen_inflight.discard(key)

    threading.Thread(target=_run, daemon=True, name="RSICitizenLookup").start()


def get_cached_citizen_rank(handle: str, cache_dir: Path | None = None) -> str:
    h = str(handle or "").strip()
    if not h:
        return "星际公民"
    key = h.lower()
    with _citizen_lock:
        if key in _citizen_mem:
            return _citizen_mem[key]
    cache_file = (cache_dir or Path.cwd()) / "citizen_cache.json"
    disk = _load_disk_cache(cache_file)
    if key in disk and isinstance(disk[key], dict) and disk[key].get("rank"):
        rank = str(disk[key]["rank"])
        with _citizen_lock:
            _citizen_mem[key] = rank
        return rank
    return "星际公民"


# ---------------------------------------------------------------------------
# Player Handle Pinyin / Phonetic Chinese Reading (e.g. XIAOHEI1202LINCON -> 小黑一二零二林肯)
# ---------------------------------------------------------------------------
_HANDLE_WORDS_ZH: dict[str, str] = {
    "lincon": "林肯", "lincoln": "林肯", "xiaohei": "小黑", "xiaobai": "小白",
    "xiaoming": "小明", "xiaohong": "小红", "laowang": "老王", "laoli": "老李",
    "daming": "大明", "feiyu": "飞鱼", "baomiao": "暴喵", "star": "星",
    "citizen": "公民", "captain": "船长", "commander": "指挥官", "wolf": "狼",
    "tiger": "虎", "dragon": "龙", "eagle": "鹰", "king": "王", "ace": "王牌",
    "shadow": "暗影", "ghost": "幽灵", "dark": "暗黑", "sky": "天际",
    "nova": "新星", "zero": "零", "one": "一", "max": "麦克斯", "alex": "亚历克斯",
    "jack": "杰克", "mike": "迈克", "kevin": "凯文", "leo": "里奥", "sam": "山姆",
}

_PINYIN_SYLLABLES_ZH: dict[str, str] = {
    "xiao": "小", "da": "大", "lao": "老", "hei": "黑", "bai": "白", "hong": "红",
    "lan": "蓝", "jin": "金", "yin": "银", "long": "龙", "hu": "虎", "feng": "风",
    "yun": "云", "xing": "星", "yue": "月", "tian": "天", "hai": "海", "shan": "山",
    "lin": "林", "sen": "森", "mu": "木", "huo": "火", "shui": "水", "lei": "雷",
    "dian": "电", "guang": "光", "ying": "影", "ye": "夜", "chen": "晨", "yu": "宇",
    "zhou": "宙", "fei": "飞", "xiang": "翔", "jian": "剑", "dao": "刀", "qiang": "枪",
    "pao": "炮", "zhan": "战", "shen": "神", "wang": "王", "di": "帝", "huang": "皇",
    "jun": "军", "jiang": "将", "shuai": "帅", "bing": "兵", "xia": "侠", "ke": "客",
    "ren": "人", "min": "民", "ming": "明", "liang": "亮", "hua": "华", "guo": "国",
    "zhong": "中", "wen": "文", "wu": "武", "wei": "威", "qiang": "强", "gang": "刚",
    "jie": "杰", "hao": "豪", "bo": "博", "tao": "涛", "peng": "鹏", "chao": "超",
    "lei": "雷", "bin": "斌", "kai": "凯", "rui": "瑞", "ze": "泽", "xuan": "轩",
    "han": "涵", "yi": "一", "er": "二", "san": "三", "si": "四", "liu": "六",
    "qi": "七", "ba": "八", "jiu": "九", "shi": "十", "bai": "白", "qian": "千",
    "wan": "万", "ling": "零", "ge": "哥", "di": "弟", "jie": "姐", "mei": "妹",
    "shu": "叔", "bo": "伯", "mao": "猫", "gou": "狗", "xiong": "熊", "lang": "狼",
    "tu": "兔", "niao": "鸟", "yu": "鱼", "bao": "暴", "miao": "喵", "ken": "肯",
    "con": "肯", "ka": "卡", "la": "拉", "na": "娜", "sa": "萨", "ta": "塔",
    "ba": "巴", "ma": "马", "pa": "帕", "fa": "法", "ha": "哈", "ya": "亚",
    "wa": "瓦", "de": "德", "te": "特", "ne": "内", "le": "勒", "ke": "克",
    "he": "赫", "ze": "泽", "se": "塞", "me": "梅", "be": "贝", "pe": "佩",
    "di": "迪", "ti": "提", "ni": "尼", "li": "利", "ki": "基", "mi": "米",
    "bi": "比", "pi": "皮", "si": "斯", "zi": "兹", "xi": "西", "ji": "吉",
    "do": "多", "to": "托", "no": "诺", "lo": "洛", "ko": "科", "mo": "莫",
    "bo": "波", "po": "波", "so": "索", "ro": "罗", "zo": "佐", "go": "戈",
    "du": "杜", "tu": "图", "nu": "努", "lu": "卢", "ku": "库", "mu": "姆",
    "bu": "布", "pu": "普", "su": "苏", "ru": "鲁", "zu": "祖", "gu": "古",
    "an": "安", "en": "恩", "in": "因", "on": "昂", "un": "温",
    "zhang": "张", "li": "李", "zhao": "赵", "chen": "陈", "yang": "杨",
    "huang": "黄", "wu": "吴", "xu": "徐", "sun": "孙", "ma": "马", "zhu": "朱",
    "hu": "胡", "guo": "郭", "he": "何", "gao": "高", "zheng": "郑", "liang": "梁",
    "xie": "谢", "song": "宋", "tang": "唐", "deng": "邓", "cao": "曹", "fang": "方",
    "dong": "东", "nan": "南", "bei": "北", "shuang": "双", "cheng": "城", "du": "都",
    "jing": "京", "shang": "上", "xin": "新", "qing": "青", "lv": "绿", "zi": "紫",
}

_CN_DIGIT_STR = "零一二三四五六七八九"


_GROUND_VEHICLE_RE = re.compile(
    r"tumbril|cyclone|nova|storm|ranger|greycat|ptv|stv|roc|mtc|atls|"
    r"ursa|lynx|g12|x1|mule|dragonfly|nox|pulse|hoverquad|ballista|"
    r"centurion|spartan|csv|rover|buggy|tank|bike|gravlev|"
    r"旋风|新星坦克|风暴坦克|灰猫|熊车|山猫|骡子|蜻蜓|悬浮摩托|弩炮|百夫长|斯巴达|越野车|漫游车|机甲|地面载具",
    re.I,
)


def is_ground_vehicle(ship_name: str, snapshot: dict[str, Any] | None = None) -> bool:
    """Detect whether the current vehicle is a Star Citizen ground/hover vehicle rather than a spacecraft."""
    if ship_name and _GROUND_VEHICLE_RE.search(str(ship_name)):
        return True
    if isinstance(snapshot, dict):
        # Spacecraft with quantum drives report quantum_pct or quantum_state != None; pure ground vehicles never do.
        qt_pct = (snapshot.get("fuel") or {}).get("quantum_pct")
        qt_st = snapshot.get("quantum_state")
        if ship_name and qt_pct is None and qt_st in (None, "", "off"):
            # Only infer when ship_name is known and not a known snub fighter (Merlin/Archimedes/Fury/MPUV/P-52/P-72)
            if not re.search(r"merlin|archimedes|p-52|p-72|fury|mpuv|pisces|梅林|阿基米德|怒火", str(ship_name), re.I):
                return True
    return False


def handle_to_spoken_zh(handle: str) -> str:
    """Convert a player handle (with Chinese Pinyin / English / digits) into natural spoken Chinese."""
    raw = str(handle or "").strip()
    if not raw:
        return ""
    tokens = re.findall(r"[A-Za-z]+|\d+|[\u4e00-\u9fff]+", raw)
    out: list[str] = []
    for tok in tokens:
        if tok.isdigit():
            out.append("".join(_CN_DIGIT_STR[int(c)] for c in tok))
        elif re.match(r"^[\u4e00-\u9fff]+$", tok):
            out.append(tok)
        else:
            s = tok.lower()
            i = 0
            n = len(s)
            buf: list[str] = []
            while i < n:
                matched = False
                # Longest match first: whole words -> pinyin syllables
                for length in range(min(10, n - i), 1, -1):
                    sub = s[i : i + length]
                    if sub in _HANDLE_WORDS_ZH:
                        buf.append(_HANDLE_WORDS_ZH[sub])
                        i += length
                        matched = True
                        break
                if matched:
                    continue
                for length in range(min(6, n - i), 1, -1):
                    sub = s[i : i + length]
                    if sub in _PINYIN_SYLLABLES_ZH:
                        buf.append(_PINYIN_SYLLABLES_ZH[sub])
                        i += length
                        matched = True
                        break
                if matched:
                    continue
                # Fallback single char: keep as letter if unmatched
                buf.append(s[i].upper())
                i += 1
            out.append("".join(buf))
    return "".join(out)
