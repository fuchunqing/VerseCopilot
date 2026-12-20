# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for VerseCopilot portable green Windows .exe (no console)."""

from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
DEPS = ROOT / "proto" / "_deps"

hiddenimports = [
    "webview",
    "clr",
    "pythonnet",
    "grpc",
    "google.protobuf",
    "comtypes",
    "comtypes.client",
    "edge_tts",
    "aiohttp",
    "certifi",
    "sounddevice",
    "numpy",
    "faster_whisper",
    "ctranslate2",
    "tokenizers",
    "huggingface_hub",
    "av",
]
binaries = []
datas = [
    (str(ROOT / "ui"), "ui"),
    (str(ROOT / "sounds"), "sounds"),
]

for pkg in ("core", "proto"):
    if (ROOT / pkg).is_dir():
        try:
            hiddenimports += collect_submodules(pkg)
        except Exception:
            pass

for dep_pkg in ("edge_tts", "sounddevice", "_sounddevice_data", "faster_whisper", "ctranslate2", "certifi"):
    try:
        d, b, h = collect_all(dep_pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception:
        pass

for extra_data in ("webview", "grpc"):
    try:
        datas += collect_data_files(extra_data)
    except Exception:
        pass

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT), str(DEPS)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter", "matplotlib", "notebook", "pytest", "torch", "scipy", "pandas",
        "pythoncom", "pywintypes", "win32com", "win32api", "win32con", "win32gui",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="VerseCopilot",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,  # Zero black console window
    icon=str(ROOT / "ui" / "icon.ico") if (ROOT / "ui" / "icon.ico").is_file() else None,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
