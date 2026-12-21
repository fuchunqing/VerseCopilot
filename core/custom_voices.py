"""VerseCopilot custom offline voice pack channel (.vcvoice.zip / .zip / .exe).

Allows community users to import their own compliant local TTS engines into
`<app_root>/voices/<voice_id>/` without modifying core code or bundling private
voice models into public releases.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import zipfile
from typing import Any

ALLOWED_SUFFIXES = (".vcvoice.zip", ".zip", ".exe")


def _safe_id(raw: str) -> str:
    stem = re.sub(r"\.vcvoice$", "", raw, flags=re.I)
    clean = re.sub(r"[^0-9A-Za-z_\u4e00-\u9fff-]+", "_", stem).strip("_")
    return clean[:48] or "custom_voice"


def _voices_roots(app_root: Path) -> list[Path]:
    roots = [app_root / "voices"]
    personal_voices = app_root / "personal" / "voices"
    if personal_voices.is_dir():
        roots.append(personal_voices)
    return roots


def _load_voice_dir(folder: Path) -> dict[str, Any] | None:
    if not folder.is_dir():
        return None
    meta_file = folder / "voice.json"
    meta: dict[str, Any] = {}
    if meta_file.is_file():
        try:
            loaded = json.loads(meta_file.read_text(encoding="utf-8-sig"))
            if isinstance(loaded, dict):
                meta = loaded
        except (OSError, ValueError):
            meta = {}
    exe_rel = str(meta.get("exe") or "").strip()
    exe_path = (folder / exe_rel).resolve() if exe_rel else None
    if exe_path is None or not exe_path.is_file():
        exes = sorted(folder.rglob("*.exe"))
        exe_path = exes[0].resolve() if exes else None
    if exe_path is None or not exe_path.is_file():
        return None
    # Ensure resolved exe stays inside folder
    try:
        exe_path.relative_to(folder.resolve())
    except ValueError:
        return None
    args = meta.get("args")
    if not isinstance(args, list) or not args:
        args = ["--text", "{text}", "--out", "{out}"]
    return {
        "id": folder.name,
        "name": str(meta.get("name") or folder.name),
        "exe_path": str(exe_path),
        "args": [str(a) for a in args],
        "apply_fx": bool(meta.get("fx", False)),
    }


def list_custom_voices(app_root: Path) -> list[dict[str, Any]]:
    seen: set[str] = set()
    voices: list[dict[str, Any]] = []
    for root in _voices_roots(app_root):
        if not root.is_dir():
            continue
        for child in sorted(root.iterdir()):
            if not child.is_dir() or child.name in seen:
                continue
            info = _load_voice_dir(child)
            if info:
                seen.add(child.name)
                voices.append(info)
    return voices


def import_custom_voice_package(app_root: Path, source_path: str | Path) -> dict[str, Any]:
    src = Path(source_path)
    if not src.is_file():
        return {"ok": False, "error": "所选文件不存在。"}
    lower_name = src.name.lower()
    if not any(lower_name.endswith(suf) for suf in ALLOWED_SUFFIXES):
        return {
            "ok": False,
            "error": "不支持的文件后缀，仅支持 .vcvoice.zip / .zip / .exe 规范音色包。",
        }

    voice_id = _safe_id(src.stem)
    dest_dir = app_root / "voices" / voice_id
    dest_dir.mkdir(parents=True, exist_ok=True)

    try:
        if lower_name.endswith(".exe"):
            target_exe = dest_dir / src.name
            shutil.copy2(src, target_exe)
            meta_file = dest_dir / "voice.json"
            if not meta_file.is_file():
                meta = {
                    "name": voice_id,
                    "exe": src.name,
                    "args": ["--text", "{text}", "--out", "{out}"],
                    "fx": False,
                }
                meta_file.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        else:
            dest_resolved = dest_dir.resolve()
            with zipfile.ZipFile(src, "r") as zf:
                for member in zf.infolist():
                    out_path = (dest_dir / member.filename).resolve()
                    try:
                        out_path.relative_to(dest_resolved)
                    except ValueError:
                        return {"ok": False, "error": "压缩包包含非法路径，已拒绝导入。"}
                zf.extractall(dest_dir)
    except (OSError, zipfile.BadZipFile) as exc:
        return {"ok": False, "error": f"导入失败：{exc}"}

    info = _load_voice_dir(dest_dir)
    if info is None:
        return {
            "ok": False,
            "error": "导入包中未找到可执行语音引擎 (.exe)，请检查压缩包结构。",
        }
    return {"ok": True, "voice": info, "voices": list_custom_voices(app_root)}


def synthesize_custom_voice(
    app_root: Path,
    voice_id: str,
    cache_dir: Path,
    text: str,
    rate: int = 190,
) -> Path | None:
    voices = {v["id"]: v for v in list_custom_voices(app_root)}
    info = voices.get(voice_id)
    if not info:
        return None
    clean = (text or "").strip()
    if not clean:
        return None
    cache_dir.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha1(f"custom|{voice_id}|{rate}|{clean}".encode("utf-8")).hexdigest()[:16]
    out_wav = cache_dir / f"custom_{voice_id}_{key}.wav"
    if out_wav.is_file() and out_wav.stat().st_size > 256:
        return out_wav

    tmp_wav = cache_dir / f"custom_{voice_id}_{key}.tmp.wav"
    cmd = [info["exe_path"]]
    for arg in info["args"]:
        cmd.append(
            arg.replace("{text}", clean)
            .replace("{out}", str(tmp_wav))
            .replace("{rate}", str(int(rate)))
        )
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        res = subprocess.run(
            cmd,
            cwd=str(Path(info["exe_path"]).parent),
            capture_output=True,
            timeout=25,
            creationflags=creationflags,
            check=False,
        )
        if res.returncode == 0 and tmp_wav.is_file() and tmp_wav.stat().st_size > 256:
            os.replace(tmp_wav, out_wav)
            return out_wav
    except Exception:
        pass
    finally:
        if tmp_wav.is_file():
            try:
                tmp_wav.unlink()
            except OSError:
                pass
    return None
