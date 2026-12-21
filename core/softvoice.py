from pathlib import Path
import atexit, hashlib, json, os, re, subprocess, tempfile, threading, time

_CN_DIGITS = "零一二三四五六七八九"


def _int_to_cn(n: int) -> str:
    if n == 0:
        return "零"
    if n < 0:
        return "负" + _int_to_cn(-n)
    if n >= 100_000_000:
        hi, lo = divmod(n, 100_000_000)
        return _int_to_cn(hi) + "亿" + ("" if lo == 0 else ("零" if lo < 10_000_000 else "") + _int_to_cn(lo))
    if n >= 10_000:
        hi, lo = divmod(n, 10_000)
        return _int_to_cn(hi) + "万" + ("" if lo == 0 else ("零" if lo < 1000 else "") + _int_to_cn(lo))
    units = ("", "十", "百", "千")
    s = str(n)
    out = []
    zero = False
    for idx, ch in enumerate(s):
        d = int(ch)
        pos = len(s) - 1 - idx
        if d == 0:
            zero = True
        else:
            if zero and out:
                out.append("零")
            zero = False
            if not (d == 1 and pos == 1 and not out):
                out.append(_CN_DIGITS[d])
            out.append(units[pos])
    return "".join(out)


def _num_str_to_cn(num_str: str) -> str:
    neg = num_str.startswith("-")
    raw = num_str[1:] if neg else num_str
    if "." in raw:
        ip, fp = raw.split(".", 1)
        body = _int_to_cn(int(ip or "0")) + "点" + "".join(_CN_DIGITS[int(c)] for c in fp if c.isdigit())
    else:
        body = _int_to_cn(int(raw))
    return ("负" + body) if neg else body


_SC_EN_TO_ZH: tuple[tuple[str, str], ...] = (
    ("seraphim station", "炽天使空间站"),
    ("port tressler", "特雷斯勒港"),
    ("everus harbor", "埃弗勒斯港"),
    ("baijini point", "白鸡空间站"),
    ("grim hex", "格里姆黑市"),
    ("grimhex", "格里姆黑市"),
    ("new babbage", "新巴贝奇"),
    ("ruin station", "废墟空间站"),
    ("area 18", "十八区"),
    ("area18", "十八区"),
    ("crusader security", "十字军安保"),
    ("hurston dynamics", "赫斯顿动力"),
    ("microtech", "微科"),
    ("arccorp", "弧光"),
    ("stanton", "斯坦顿"),
    ("hurston", "赫斯顿"),
    ("crusader", "十字军"),
    ("origin", "起源"),
    ("aegis", "圣盾"),
    ("anvil", "铁砧"),
    ("drake", "德雷克"),
    ("mirai", "未来"),
    ("misc", "麦斯"),
    ("argo", "阿尔戈"),
    ("banu", "巴努"),
    ("esperia", "埃斯佩里亚"),
    ("aopoa", "希安"),
    ("gatac", "加塔克"),
    ("rsi", "罗伯茨"),
    ("station", "空间站"),
    ("harbor", "港"),
    ("outpost", "前哨站"),
    ("mining", "矿场"),
    ("facility", "设施"),
    ("gateway", "跃迁门"),
    ("jump", "跃迁"),
    ("orbital", "轨道"),
    ("security", "安保"),
    ("depot", "仓库"),
    ("vtol", "垂直起降"),
    ("scm", "战斗模式"),
    ("nav", "导航模式"),
    ("mock", "模拟"),
    ("live", "实机"),
    ("ok", "正常"),
    ("orison", "奥里森"),
    ("lorville", "罗威尔"),
    ("levski", "列夫斯基"),
    ("delamar", "德拉玛"),
    ("checkmate", "将军空间站"),
    ("orbituary", "轨道空间站"),
    ("terminus", "终点星"),
    ("monox", "莫诺克斯"),
    ("bloom", "布鲁姆"),
    ("pyro", "派罗"),
    ("nyx", "尼克斯"),
    ("shubin", "舒宾"),
    ("daymar", "戴玛"),
    ("yela", "耶拉"),
    ("cellin", "塞林"),
    ("lyria", "莱里亚"),
    ("wala", "瓦拉"),
    ("arial", "艾瑞尔"),
    ("aberdeen", "阿伯丁"),
    ("magda", "玛格达"),
    ("ita", "伊塔"),
    ("calliope", "卡利俄珀"),
    ("clio", "克里奥"),
    ("euterpe", "欧忒耳佩"),
    ("kruger", "克鲁格"),
    ("alpha wolf", "阿尔法狼"),
    ("alpha", "阿尔法"),
    ("beta", "贝塔"),
    ("gamma", "伽马"),
    ("omega", "欧米伽"),
    ("wolf", "狼"),
    ("hornet", "大黄蜂"),
    ("gladius", "短剑"),
    ("cutlass", "弯刀"),
    ("constellation", "星座"),
    ("corsair", "海盗船"),
    ("hercules", "大力神"),
    ("carrack", "克拉克"),
    ("polaris", "北极星"),
    ("hur-l", "赫斯顿拉格朗日"),
    ("cru-l", "十字军拉格朗日"),
    ("arc-l", "弧光拉格朗日"),
    ("mic-l", "微科拉格朗日"),
    ("om-", "轨道信标"),
    ("auec", "信用点"),
    ("uec", "信用点"),
    ("sfps", "服务器帧率"),
    ("fps", "帧率"),
)

_LETTER_ZH = {
    "a": "艾", "b": "比", "c": "西", "d": "迪", "e": "伊", "f": "艾夫",
    "g": "吉", "h": "艾奇", "i": "艾", "j": "杰", "k": "凯", "l": "艾尔",
    "m": "艾姆", "n": "恩", "o": "欧", "p": "皮", "q": "丘", "r": "阿",
    "s": "艾斯", "t": "提", "u": "优", "v": "维", "w": "达布溜", "x": "艾克斯",
    "y": "歪", "z": "泽",
}


def normalize_for_softvoice(text: str) -> str:
    """Convert numbers and English terms into pure Chinese so SoftVoice never drops characters."""
    if not text:
        return text
    out = text.replace(",", "")
    # Unit G right after a number -> 倍 (avoid "重力零点三五倍重力" duplication when preceded by 重力)
    out = re.sub(r"重力\s*(-?\d+(?:\.\d+)?)\s*[Gg]\b", lambda m: "重力" + _num_str_to_cn(m.group(1)) + "倍", out)
    out = re.sub(r"(-?\d+(?:\.\d+)?)\s*[Gg]\b", lambda m: _num_str_to_cn(m.group(1)) + "倍重力", out)
    # Percentages: 85% -> 百分之八十五
    out = re.sub(r"(-?\d+(?:\.\d+)?)\s*%", lambda m: "百分之" + _num_str_to_cn(m.group(1)), out)
    # Ratios like 1/5
    out = re.sub(r"(\d+)\s*/\s*(\d+)", lambda m: f"{_int_to_cn(int(m.group(1)))}之{_int_to_cn(int(m.group(2)))}", out)
    # Known Star Citizen English names & abbreviations -> Chinese
    for en, zh in _SC_EN_TO_ZH:
        out = re.sub(re.escape(en), zh, out, flags=re.IGNORECASE)
    # Model hyphen/digits attached to letters (e.g. XIAOHEI1202LINCON, L-22, M80, 600i) -> digit-by-digit reading
    out = re.sub(r"([A-Za-z])-?(\d{2,})(?![0-9.])", lambda m: m.group(1) + " " + "".join(_CN_DIGITS[int(c)] for c in m.group(2)), out)
    out = re.sub(r"(?<![0-9.])(\d{2,})([A-Za-z])", lambda m: "".join(_CN_DIGITS[int(c)] for c in m.group(1)) + m.group(2), out)
    out = re.sub(r"([A-Za-z])-(\d)", r"\1 \2", out)
    # Remaining numbers (integers and decimals)
    out = re.sub(r"-?\d+(?:\.\d+)?", lambda m: _num_str_to_cn(m.group(0)), out)
    # Any remaining ASCII letters (e.g. L-22, F7C, VLRT) -> phonetic Chinese letters so nothing is silently skipped
    out = re.sub(r"[A-Za-z]", lambda m: _LETTER_ZH.get(m.group(0).lower(), ""), out)
    return out


def cache_file(folder, text, rate):
    spoken = normalize_for_softvoice(text)
    key = hashlib.sha256(f"soft_v2|{rate:.2f}|{spoken}".encode()).hexdigest()[:24]
    return folder / f"soft_v2_{key}.wav"


def find_exe(root: Path) -> Path | None:
    for cand in (root / "SoftVoice" / "SoftVoice.exe", root / "personal" / "SoftVoice" / "SoftVoice.exe"):
        if cand.is_file():
            return cand
    return None


class SoftVoiceWorker:
    """One serialized stream per speech queue. EOF also shuts down an idle worker."""

    def __init__(self):
        self._lock = threading.Lock()
        self._child = None

    def _start(self, exe):
        exe = exe.resolve()
        if self._child is not None:
            if self._child.poll() is None and self._child.args[0] == str(exe):
                return self._child
            self._stop()
        self._child = subprocess.Popen(
            [str(exe), "--daemon"], cwd=exe.parent,
            env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1", OPENBLAS_NUM_THREADS="1"),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return self._child

    def warmup(self, root):
        exe = find_exe(root)
        if exe:
            with self._lock:
                self._start(exe)

    def _stop(self, force=False):
        child, self._child = self._child, None
        if child is None:
            return
        with child:
            if not force:
                child.stdin.close()
                try:
                    child.wait(timeout=.4)
                    return
                except subprocess.TimeoutExpired:
                    pass
            if child.poll() is None:
                child.kill()
            child.wait()

    def close(self):
        with self._lock:
            self._stop()

    def _request(self, exe, request, closed, interrupt):
        child = self._start(exe)
        done = threading.Event()
        reply = None

        # Windows pipe reads block. Keep cancellation and timeout on the queue thread.
        def exchange():
            nonlocal reply
            try:
                child.stdin.write(json.dumps(request).encode() + b"\n")
                child.stdin.flush()
                reply = child.stdout.readline(256)
            except OSError:
                pass
            finally:
                done.set()

        io = threading.Thread(target=exchange, daemon=True, name="SoftVoiceIO")
        io.start()
        deadline = time.monotonic() + 60
        try:
            while not done.wait(.04):
                if closed.is_set() or interrupt.is_set():
                    return False
                if time.monotonic() >= deadline:
                    raise TimeoutError("Local speech timed out")
            if not reply:
                raise RuntimeError("SoftVoice worker exited")
            if json.loads(reply) != {"ok": True}:
                raise RuntimeError("Local speech generation failed")
            return True
        finally:
            if not done.is_set() or not reply:
                self._stop(force=True)
            io.join()

    def synthesize(self, folder, text, rate, closed, interrupt):
        with self._lock:
            if closed.is_set() or interrupt.is_set():
                return None
            folder.mkdir(exist_ok=True, parents=True)
            target = cache_file(folder, text, rate)
            if target.exists() and target.stat().st_size > 44:
                return target
            exe = find_exe(folder.parent)
            if exe is None:
                raise FileNotFoundError("SoftVoice.exe not found")
            with tempfile.NamedTemporaryFile(dir=folder, suffix=".wav", delete=False) as file:
                temp = Path(file.name)
            try:
                request = dict(text=normalize_for_softvoice(text), rate=rate, path=str(temp.resolve()))
                if not self._request(exe, request, closed, interrupt):
                    return None
                if closed.is_set() or interrupt.is_set():
                    return None
                if temp.stat().st_size <= 44:
                    raise RuntimeError("Empty SoftVoice output")
                temp.replace(target)
                return target
            finally:
                temp.unlink(missing_ok=True)


CRITICAL_PHRASES: tuple[str, ...] = (
    # Aviation EGPWS & Landing Altitude Callouts (exact match with fast_alerts.py)
    "警告，下降过快，立即拉起！",
    "警告，下降过快，立即拉起！预计1秒撞地！",
    "警告，下降过快，立即拉起！预计2秒撞地！",
    "警告，下降过快，立即拉起！预计3秒撞地！",
    "警告，下降过快，立即拉起！预计4秒撞地！",
    "警告，下降过快，立即拉起！预计5秒撞地！",
    "下降速率偏高，注意减速拉平。",
    "当前空速偏高，已进入建议减速距离，请提前减速进近。",
    "当前空速偏高，已进入下滑道引导，请提前减速进近。",
    "已进入百米进近高度，正在为您自动部署起落架，请保持低速平稳接地。",
    "已安全着陆，引擎已自动关闭，主电源保持在线，辅助降落程序完成。",
    "已取消辅助降落程序，控制权交还手动驾驶。",
    "警告，不要下沉！",
    "高度过低，请放下起落架！",
    "高度500米。",
    "高度300米。",
    "高度200米。",
    "高度100米。",
    "高度50米。",
    "高度40米。",
    "高度30米。",
    "高度20米。",
    "高度10米。",
    "高度5米。",
    "高度2米。",
    # Annunciator Panel / Raw Warning Lights (exact match with LIGHTS in fast_alerts.py)
    "碰撞预警，注意规避！",
    "严重碰撞预警，注意规避！",
    "导弹来袭告警。",
    "导弹来袭严重告警。",
    "机体受击告警。",
    "机体受击严重告警。",
    "电源告警。",
    "电源严重告警。",
    "武器系统严重告警。",
    "推进器告警。",
    "推进器严重告警。",
    "护盾系统告警。",
    "护盾系统严重告警。",
    "冷却系统告警。",
    "冷却系统严重告警。",
    "量子引擎告警。",
    "量子引擎严重告警。",
    "雷达告警。",
    "雷达严重告警。",
    # Shields, Hull, G-LOC, Fuel & Survival Alerts (exact match)
    "警告，护盾濒临失效。",
    "护盾偏低。",
    "高过载警告，注意黑视，立即松杆！",
    "负过载警告，注意红视，立即松杆！",
    "警告，飞船严重损毁，动力已失效！",
    "警告，检测到机体向右持续异常自转，疑似右侧推进器受损导致力矩失衡，请注意稳住姿态并减速！",
    "警告，检测到机体向左持续异常自转，疑似左侧推进器受损导致力矩失衡，请注意稳住姿态并减速！",
    "警告，检测到机体姿态剧烈震荡自转，疑似推进器受损导致力矩失衡，请注意稳住姿态并减速！",
    "引擎受损失效！",
    "主电源受损失效！",
    "船舱生命维持系统受损！",
    "注意，船舱生命维持系统已关闭。",
    "人工重力发生器受损！",
    "注意，人工重力发生器已关闭。",
    "驾驶员血氧偏低。",
    "心率异常。",
    "警告，驾驶员已倒地，请求医疗救援！",
    "生命体征已恢复，欢迎重新上线。",
    "氢燃料不足。",
    "量子燃料不足。",
    "加力推进槽耗尽，正在冷却充能。",
    # Countermeasure Low Alerts (0-2)
    "诱饵弹剩余0发。",
    "诱饵弹剩余1发。",
    "诱饵弹剩余2发。",
    "噪声干扰弹剩余0发。",
    "噪声干扰弹剩余1发。",
    "噪声干扰弹剩余2发。",
    "反制弹药补给完成。",
    # Critical Flight States & Mode Transitions (exact match)
    "已安全着陆。",
    "已离地升空。",
    "已离地升空，注意飞船舱门尚未关闭！",
    "已离地升空，当前处于高重力环境，建议展开垂直起降推进器辅助爬升。",
    "起落架已部署，着陆姿态确认。",
    "起落架已收起，飞行姿态恢复。",
    "引擎已上线，推力系统待命。",
    "引擎已关闭。",
    "主电源已上线。",
    "主电源已关闭。",
    "已切换至导航模式，量子驱动正在预热，等待航线锁定。",
    "已切回战斗模式，护盾正在重新充能。",
    "正在进入星球大气层，空速正在下降。",
    "大气密度持续下降，即将脱离大气层，可准备切换导航模式校准跃迁。",
    "已脱离大气层，进入太空环境。",
    "指挥官，检测到已登舰，飞船维生系统正在工作。",
    "指挥官，检测到已登舰，飞船维生系统正在工作，舱内21度。",
    "飞船系统正在自检中，请稍候。",
    "请检查补给品，弹药、医疗枪、牵引枪和打捞装置已准备就绪。",
)


def prewarm_critical_phrases(
    worker: "SoftVoiceWorker",
    folder: Path,
    rate: float,
    closed: threading.Event,
    is_busy=None,
) -> int:
    """Silently pre-render missing critical alert WAVs into tts_cache (and backup dir) in the background."""
    if find_exe(folder.parent) is None:
        return 0
    if closed.wait(8.0):
        return 0
    folder.mkdir(exist_ok=True, parents=True)
    backup_dir = folder.parent / "tts_cache_backup"
    backup_dir.mkdir(exist_ok=True, parents=True)
    rendered = 0
    never_interrupt = threading.Event()
    for text in CRITICAL_PHRASES:
        if closed.is_set():
            break
        target = cache_file(folder, text, rate)
        backup = backup_dir / target.name
        if target.exists() and target.stat().st_size > 44:
            if not backup.exists() or backup.stat().st_size <= 44:
                try:
                    backup.write_bytes(target.read_bytes())
                except OSError:
                    pass
            continue
        if backup.exists() and backup.stat().st_size > 44:
            try:
                target.write_bytes(backup.read_bytes())
                continue
            except OSError:
                pass
        # Yield to live speech requests so pre-warming never delays real-time alerts.
        while not closed.is_set() and is_busy is not None and is_busy():
            closed.wait(0.2)
        if closed.is_set():
            break
        try:
            out = worker.synthesize(folder, text, rate, closed, never_interrupt)
            if out is not None and out.exists() and out.stat().st_size > 44:
                rendered += 1
                try:
                    backup.write_bytes(out.read_bytes())
                except OSError:
                    pass
        except Exception:
            break
        closed.wait(0.05)
    return rendered


_default_worker = SoftVoiceWorker()
atexit.register(_default_worker.close)
synthesize = _default_worker.synthesize
