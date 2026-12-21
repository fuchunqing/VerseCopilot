"""Beichen 1978 V2 standalone offline female TTS engine adapter.

- Persistent `--daemon` JSON-lines worker protocol (no secondary FX/reverb/titan filter).
- Independent cache key (`beichen_1978_v2_<hash>.wav`) + automatic backup mirror.
- Reuses Chinese numeral/English normalization and background critical-alert prewarming.
"""
from __future__ import annotations

import atexit
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import wave

from .softvoice import CRITICAL_PHRASES, normalize_for_softvoice

DEFAULT_RATE = 185.0
EXTERNAL_HANDOFF_EXE = Path(r"D:\youxi\Beichen-1978-V2\Beichen\Beichen.exe")


def _split_for_clarity(text: str, max_len: int = 24) -> list[str]:
    """Split only very long Chinese text (>24 chars) into at most 2-3 balanced chunks for speed + clarity."""
    clean = str(text or "").strip()
    if len(clean) <= max_len:
        return [clean] if clean else []
    import re
    raw_parts = [p.strip() for p in re.split(r"(?<=[。！？；：，])", clean) if p.strip()]
    chunks: list[str] = []
    cur = ""
    for part in raw_parts:
        if cur and len(cur) + len(part) > max_len:
            chunks.append(cur)
            cur = part
        else:
            cur += part
    if cur:
        chunks.append(cur)
    return chunks or [clean]


def _concat_wavs(parts: list[Path], out_path: Path, pause_ms: int = 160) -> None:
    params = None
    frames: list[bytes] = []
    for idx, p in enumerate(parts):
        with wave.open(str(p), "rb") as wf:
            if params is None:
                params = wf.getparams()
            if idx > 0 and params is not None and pause_ms > 0:
                silence_frames = int(params.framerate * pause_ms / 1000)
                frames.append(b"\x00" * (silence_frames * params.nchannels * params.sampwidth))
            frames.append(wf.readframes(wf.getnframes()))
    if params is None:
        raise RuntimeError("No audio frames to concatenate")
    with wave.open(str(out_path), "wb") as out_wf:
        out_wf.setparams(params)
        for chunk in frames:
            out_wf.writeframes(chunk)


def find_exe(root: Path) -> Path | None:
    candidates = (
        root / "Beichen" / "Beichen.exe",
        root / "personal" / "Beichen" / "Beichen.exe",
        EXTERNAL_HANDOFF_EXE,
    )
    for cand in candidates:
        try:
            if cand.is_file():
                return cand
        except OSError:
            continue
    return None


def cache_file(folder: Path, text: str, rate: float) -> Path:
    spoken = normalize_for_softvoice(text)
    key = hashlib.sha256(f"beichen_1978_v2|{rate:.2f}|{spoken}".encode("utf-8")).hexdigest()[:24]
    return folder / f"beichen_1978_v2_{key}.wav"


class BeichenWorker:
    """One serialized persistent `--daemon` process per SpeechQueue."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._child: subprocess.Popen | None = None

    def _start(self, exe: Path) -> subprocess.Popen:
        exe = exe.resolve()
        if self._child is not None:
            if self._child.poll() is None and self._child.args[0] == str(exe):
                return self._child
            self._stop()
        env = dict(
            os.environ,
            PYINSTALLER_RESET_ENVIRONMENT="1",
            OPENBLAS_NUM_THREADS="1",
            OMP_NUM_THREADS="1",
            MKL_NUM_THREADS="1",
        )
        self._child = subprocess.Popen(
            [str(exe), "--daemon"],
            cwd=exe.parent,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return self._child

    def warmup(self, root: Path) -> None:
        exe = find_exe(root)
        if exe:
            with self._lock:
                self._start(exe)

    def _stop(self, force: bool = False) -> None:
        child, self._child = self._child, None
        if child is None:
            return
        with child:
            if not force and child.stdin is not None:
                try:
                    child.stdin.close()
                    child.wait(timeout=0.5)
                    return
                except (OSError, subprocess.TimeoutExpired):
                    pass
            if child.poll() is None:
                child.kill()
            child.wait()

    def close(self) -> None:
        with self._lock:
            self._stop()

    def _request(self, exe: Path, request: dict, closed: threading.Event, interrupt: threading.Event) -> bool:
        child = self._start(exe)
        done = threading.Event()
        reply = None

        def exchange() -> None:
            nonlocal reply
            try:
                assert child.stdin is not None and child.stdout is not None
                child.stdin.write(json.dumps(request, ensure_ascii=False).encode("utf-8") + b"\n")
                child.stdin.flush()
                reply = child.stdout.readline(512)
            except OSError:
                pass
            finally:
                done.set()

        io = threading.Thread(target=exchange, daemon=True, name="BeichenIO")
        io.start()
        deadline = time.monotonic() + 60.0
        try:
            while not done.wait(0.04):
                if closed.is_set() or interrupt.is_set():
                    return False
                if time.monotonic() >= deadline:
                    raise TimeoutError("Beichen speech timed out")
            if not reply:
                raise RuntimeError("Beichen worker exited")
            parsed = json.loads(reply.decode("utf-8", errors="replace"))
            if parsed.get("ok") is not True:
                raise RuntimeError(parsed.get("error") or "Beichen generation failed")
            return True
        finally:
            if not done.is_set() or not reply:
                self._stop(force=True)
            io.join()

    def synthesize(
        self,
        folder: Path,
        text: str,
        rate: float,
        closed: threading.Event,
        interrupt: threading.Event,
    ) -> Path | None:
        with self._lock:
            if closed.is_set() or interrupt.is_set():
                return None
            folder.mkdir(exist_ok=True, parents=True)
            target = cache_file(folder, text, rate)
            if target.exists() and target.stat().st_size > 44:
                return target
            exe = find_exe(folder.parent)
            if exe is None:
                raise FileNotFoundError("Beichen.exe not found")
            spoken_full = normalize_for_softvoice(text)
            # Beichen 1978 V2 sounds crispest at <=185 rate; higher rates clip aspirated consonants like 亲/请.
            eff_rate = min(float(rate), 185.0)
            chunks = _split_for_clarity(spoken_full, max_len=24)
            temps: list[Path] = []
            try:
                if len(chunks) <= 1:
                    with tempfile.NamedTemporaryFile(dir=folder, suffix=".wav", delete=False) as fh:
                        temp = Path(fh.name)
                    temps.append(temp)
                    req = {"text": spoken_full, "rate": eff_rate, "path": str(temp.resolve())}
                    if not self._request(exe, req, closed, interrupt):
                        return None
                    if closed.is_set() or interrupt.is_set():
                        return None
                    if not temp.exists() or temp.stat().st_size <= 44:
                        raise RuntimeError("Empty Beichen output")
                    temp.replace(target)
                    return target
                part_wavs: list[Path] = []
                for seg in chunks:
                    if closed.is_set() or interrupt.is_set():
                        return None
                    with tempfile.NamedTemporaryFile(dir=folder, suffix=".wav", delete=False) as fh:
                        pt = Path(fh.name)
                    temps.append(pt)
                    req = {"text": seg, "rate": eff_rate, "path": str(pt.resolve())}
                    if not self._request(exe, req, closed, interrupt):
                        return None
                    if not pt.exists() or pt.stat().st_size <= 44:
                        raise RuntimeError("Empty Beichen segment output")
                    part_wavs.append(pt)
                with tempfile.NamedTemporaryFile(dir=folder, suffix=".wav", delete=False) as fh:
                    merged = Path(fh.name)
                temps.append(merged)
                _concat_wavs(part_wavs, merged, pause_ms=140)
                if closed.is_set() or interrupt.is_set():
                    return None
                merged.replace(target)
                return target
            finally:
                for t in temps:
                    t.unlink(missing_ok=True)


def prewarm_critical_phrases(
    worker: BeichenWorker,
    folder: Path,
    rate: float,
    closed: threading.Event,
    is_busy=None,
) -> int:
    """Silently pre-render missing critical alert WAVs for Beichen 1978 V2 in the background."""
    if find_exe(folder.parent) is None:
        return 0
    # Wait briefly after startup/voice-switch so live speech and test-TTS never queue behind prewarming.
    if closed.wait(10.0):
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


_default_worker = BeichenWorker()
atexit.register(_default_worker.close)
synthesize = _default_worker.synthesize
