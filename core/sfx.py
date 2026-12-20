"""Independent non-blocking cockpit SFX channel for GPWS proximity and touchdown (supports custom 48kHz WAV)."""
from __future__ import annotations

import ctypes
from pathlib import Path
import sys
import threading
import time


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
        self.update_config(config)

    def update_config(self, config: dict | None) -> None:
        cfg = config or {}
        with self._lock:
            self.enabled = bool(cfg.get("sfx_enabled", True)) and not bool(cfg.get("mute"))
            try:
                v = float(cfg.get("sfx_volume", 0.7))
            except (TypeError, ValueError):
                v = 0.7
            self.volume = max(0.0, min(1.0, v))

    def find_cue(self, cue: str) -> Path | None:
        stem = "".join(c for c in str(cue or "").strip().lower() if c.isalnum() or c in ("_", "-"))
        if not stem:
            return None
        for d in _resolve_sounds_dirs(self._app_root):
            # Prefer user-supplied lossless .wav over bundled .mp3/.ogg
            for ext in (".wav", ".mp3", ".ogg"):
                cand = d / f"{stem}{ext}"
                if cand.is_file():
                    return cand
        return None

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
