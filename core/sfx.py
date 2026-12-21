"""Independent non-blocking cockpit SFX channel for GPWS proximity and touchdown (supports custom 48kHz WAV)."""
from __future__ import annotations

import ctypes
import math
from pathlib import Path
import struct
import sys
import threading
import time
import wave


def _mci_send(cmd: str) -> int:
    winmm = ctypes.windll.winmm
    buf = ctypes.create_unicode_buffer(256)
    return int(winmm.mciSendStringW(cmd, buf, len(buf), 0))


def _resolve_sounds_dirs(app_root: Path) -> list[Path]:
    dirs = [app_root / "sounds"]
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        dirs.append(Path(getattr(sys, "_MEIPASS")) / "sounds")
    return dirs


class CockpitSfx:
    """Async cockpit sound effects player (GPWS & touchdown) with custom WAV override."""

    def __init__(self, config: dict | None = None, app_root: Path | None = None):
        self._lock = threading.Lock()
        self._last_played: dict[str, float] = {}
        self._app_root = app_root or (
            Path(sys.executable).resolve().parent
            if getattr(sys, "frozen", False)
            else Path(__file__).resolve().parent.parent
        )
        self.enabled = True
        self.volume = 0.7
        self.rwr_sfx_pack = "modern_digital"
        self.update_config(config)

    def update_config(self, config: dict | None) -> None:
        cfg = config or {}
        with self._lock:
            self.enabled = bool(cfg.get("sfx_enabled", True)) and not bool(cfg.get("mute"))
            self.rwr_sfx_pack = str(cfg.get("rwr_sfx_pack") or "modern_digital").strip().lower()
            try:
                v = float(cfg.get("sfx_volume", 0.7))
            except (TypeError, ValueError):
                v = 0.7
            self.volume = max(0.0, min(1.0, v))

    def _ensure_builtin_rwr_wav(self, stem: str) -> Path | None:
        """Generate crisp War Thunder fighter-jet style RWR lock/missile WAVs (Modern Digital & SPO-15)."""
        if stem not in ("rwr_lock", "rwr_missile", "rwr_lock_spo15", "rwr_missile_spo15"):
            return None
        sounds_dir = self._app_root / "sounds"
        out = sounds_dir / f"{stem}.wav"
        if out.is_file() and out.stat().st_size > 256:
            return out
        try:
            sounds_dir.mkdir(parents=True, exist_ok=True)
            sr = 44100
            samples: list[int] = []
            if stem == "rwr_lock":
                # Modern Digital RWR (J-10 / AN/ALR-69): crisp dual-harmonic 1046Hz + 2093Hz pulses
                pulse_on = int(sr * 0.065)
                pulse_off = int(sr * 0.055)
                fade = int(sr * 0.005)
                for _ in range(4):
                    for i in range(pulse_on):
                        t = i / sr
                        env = min(1.0, i / fade, (pulse_on - 1 - i) / fade)
                        v = (0.65 * math.sin(2 * math.pi * 1046.5 * t)
                             + 0.25 * math.sin(2 * math.pi * 2093.0 * t)
                             + 0.10 * math.sin(2 * math.pi * 3139.5 * t))
                        samples.append(int(max(-1.0, min(1.0, v * env * 0.72)) * 32767))
                    samples.extend([0] * pulse_off)
            elif stem == "rwr_missile":
                # Modern Digital RWR incoming missile: urgent rapid alternating 1480Hz / 1976Hz warble
                pulse_on = int(sr * 0.042)
                pulse_off = int(sr * 0.028)
                fade = int(sr * 0.004)
                for idx in range(8):
                    freq = 1975.5 if (idx % 2 == 0) else 1480.0
                    for i in range(pulse_on):
                        t = i / sr
                        env = min(1.0, i / fade, (pulse_on - 1 - i) / fade)
                        v = (0.70 * math.sin(2 * math.pi * freq * t)
                             + 0.22 * math.sin(2 * math.pi * freq * 2.0 * t))
                        samples.append(int(max(-1.0, min(1.0, v * env * 0.78)) * 32767))
                    samples.extend([0] * pulse_off)
            elif stem == "rwr_lock_spo15":
                # Classic SPO-15 "Beryoza" STT lock: continuous steady 1320Hz analog-edged tone (0.55s)
                total = int(sr * 0.55)
                fade = int(sr * 0.012)
                for i in range(total):
                    t = i / sr
                    env = min(1.0, i / fade, (total - 1 - i) / fade)
                    v = (0.68 * math.sin(2 * math.pi * 1320.0 * t)
                         + 0.20 * math.sin(2 * math.pi * 3960.0 * t)
                         + 0.08 * math.sin(2 * math.pi * 2640.0 * t))
                    samples.append(int(max(-1.0, min(1.0, v * env * 0.68)) * 32767))
            else:
                # Classic SPO-15 incoming missile: aggressive high-tempo 1760Hz rapid staccato (10 pulses)
                pulse_on = int(sr * 0.032)
                pulse_off = int(sr * 0.024)
                fade = int(sr * 0.003)
                for _ in range(10):
                    for i in range(pulse_on):
                        t = i / sr
                        env = min(1.0, i / fade, (pulse_on - 1 - i) / fade)
                        v = (0.72 * math.sin(2 * math.pi * 1760.0 * t)
                             + 0.22 * math.sin(2 * math.pi * 5280.0 * t))
                        samples.append(int(max(-1.0, min(1.0, v * env * 0.76)) * 32767))
                    samples.extend([0] * pulse_off)
            with wave.open(str(out), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))
            return out
        except Exception:
            return None

    def find_cue(self, cue: str) -> Path | None:
        stem = "".join(c for c in str(cue or "").strip().lower() if c.isalnum() or c in ("_", "-"))
        if not stem:
            return None
        if stem in ("rwr_lock", "rwr_missile") and self.rwr_sfx_pack == "spo15":
            spo_stem = f"{stem}_spo15"
            for d in _resolve_sounds_dirs(self._app_root):
                for ext in (".wav", ".mp3", ".ogg"):
                    cand = d / f"{spo_stem}{ext}"
                    if cand.is_file():
                        return cand
            return self._ensure_builtin_rwr_wav(spo_stem)
        for d in _resolve_sounds_dirs(self._app_root):
            # Prefer user-supplied lossless .wav over bundled .mp3/.ogg
            for ext in (".wav", ".mp3", ".ogg"):
                cand = d / f"{stem}{ext}"
                if cand.is_file():
                    return cand
        return self._ensure_builtin_rwr_wav(stem)

    def play(self, cue: str, *, force: bool = False) -> bool:
        if sys.platform != "win32":
            return False
        with self._lock:
            if not force and not self.enabled:
                return False
            vol = self.volume
            now = time.monotonic()
            if not force and (now - self._last_played.get(cue, -1e9)) < 0.8:
                return False
            self._last_played[cue] = now
        path = self.find_cue(cue)
        if path is None:
            return False
        threading.Thread(target=self._play_file, args=(path, vol), daemon=True, name="VerseSFX").start()
        return True

    @staticmethod
    def _play_file(path: Path, volume: float) -> None:
        alias = f"vcsfx_{threading.get_ident()}_{int(time.monotonic() * 10000) % 100000}"
        quoted = str(path.resolve()).replace('"', "")
        if _mci_send(f'open "{quoted}" type mpegvideo alias {alias}') != 0:
            return
        try:
            vol_val = max(0, min(1000, int(round(volume * 1000))))
            _mci_send(f"setaudio {alias} volume to {vol_val}")
            if _mci_send(f"play {alias}") != 0:
                return
            buf = ctypes.create_unicode_buffer(64)
            winmm = ctypes.windll.winmm
            deadline = time.monotonic() + 8.0
            while time.monotonic() < deadline:
                if winmm.mciSendStringW(f"status {alias} mode", buf, len(buf), 0) != 0:
                    break
                if buf.value.strip().lower() != "playing":
                    break
                time.sleep(0.05)
        finally:
            _mci_send(f"stop {alias}")
            _mci_send(f"close {alias}")
