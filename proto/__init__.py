"""Use the project-local pip target when present, without installing globally."""
import os
from pathlib import Path
import sys

_deps = Path(__file__).resolve().parent / "_deps"
if _deps.is_dir():
    sys.path.insert(0, str(_deps))
    if sys.platform == "win32" and (_deps / "pywin32_system32").is_dir():
        # pip --target doesn't process pywin32.pth. Keep the DLL handle alive.
        _dlls = os.add_dll_directory(str(_deps / "pywin32_system32"))
        sys.path.extend(str(_deps / p) for p in ("win32", "win32/lib", "Pythonwin"))
