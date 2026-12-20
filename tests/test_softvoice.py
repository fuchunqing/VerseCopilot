import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from core.softvoice import SoftVoiceWorker, find_exe


class SoftVoiceTests(unittest.TestCase):
    def test_worker_reuse_cache_and_shutdown(self):
        # Exercise real pipes without requiring personal models or an audio device.
        script = """
import json, pathlib, sys
for line in sys.stdin.buffer:
    req = json.loads(line)
    pathlib.Path(req['path']).write_bytes(b'0' * 45 + line)
    print('{"ok":true}', flush=True)
"""
        spawn = subprocess.Popen
        worker = SoftVoiceWorker()
        closed, interrupt = threading.Event(), threading.Event()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for parent in (root / "personal", root):
                exe = parent / "SoftVoice" / "SoftVoice.exe"
                exe.parent.mkdir(parents=True)
                exe.touch()
                self.assertEqual(find_exe(root), exe)
            cache = root / "cache"

            def launch(args, **kwargs):
                self.assertEqual(args, [str(exe), "--daemon"])
                child = spawn([sys.executable, "-c", script], **kwargs)
                child.args = args  # Expose the requested worker identity to the reuse check.
                return child

            with patch("core.softvoice.subprocess.Popen", side_effect=launch) as popen:
                try:
                    worker.warmup(root)
                    child = worker._child
                    path = worker.synthesize(cache, "Orison 12", 190, closed, interrupt)
                    self.assertEqual(json.loads(path.read_bytes()[45:])["text"], "奥里森 十二")
                    second = worker.synthesize(cache, "高度", 170, closed, interrupt)
                    self.assertEqual(json.loads(second.read_bytes()[45:])["rate"], 170)
                    self.assertEqual(popen.call_count, 1)
                finally:
                    worker.close()
                self.assertIsNotNone(child.poll())
                self.assertEqual(worker.synthesize(cache, "高度", 170, closed, interrupt), second)
                self.assertEqual(popen.call_count, 1)
