"""User-initiated desktop release staging. Never extract, launch or switch ports."""
from pathlib import Path
import hashlib
import json
import re
import tempfile
import urllib.request
import zipfile

from ..contracts import compare

API = "https://api.github.com/repos/Fuyoo-SC/StarBox/releases/latest"
BASELINE = Path(__file__).with_name("baseline.py")


def inspect_zip(path):
    with zipfile.ZipFile(path) as z:
        if sum(x.file_size for x in z.infolist()) > 256*1024*1024 or z.testzip():
            raise ValueError("ZIP")
        def read(name):
            return z.read("StarBox/core/" + name).decode("utf-8-sig").replace("\r\n","\n")
        server = read("app/server.js")
        routes = set(re.findall(r"""p\s*===\s*['"](/(?:api/[\w/-]+|events))['"]""", server))
        if not routes:
            raise ValueError("routes")
        result = {}
        for route in routes:
            match = re.search(r"""p\s*===\s*['"]""" + re.escape(route) + r"""['"]\s*&&\s*req.method\s*===\s*['"](\w+)""", server)
            result[route] = match.group(1) if match else "GET"
        for filename in ("api.proto", "types.proto"):
            data = read("proto/sc/game/telemetry/v1/" + filename)
            data = re.sub(r"//[^\n]*|/\*.*?\*/", "", data, flags=re.S)
            result[filename] = hashlib.sha256(" ".join(data.split()).encode()).hexdigest()
        return result, hashlib.sha256(server.encode()).hexdigest()


def inspect_release(path):
    from .baseline import CONTRACT, SERVER
    contract, server = inspect_zip(path)
    return dict(compare(CONTRACT, contract), server_changed=server != SERVER)


def stage(root):
    with urllib.request.urlopen(API,timeout=12) as response:
        info = json.load(response)
    tag = info["tag_name"]
    if not re.fullmatch(r"v?\d+(?:\.\d+){1,3}",tag):
        raise ValueError("version")
    asset = next(a for a in info["assets"] if a["name"] == "StarBox.zip")
    url = asset["browser_download_url"]
    if url != "https://github.com/Fuyoo-SC/StarBox/releases/download/"+tag+"/StarBox.zip":
        raise ValueError("source")
    digest = asset.get("digest","")
    if not re.fullmatch("sha256:[0-9a-f]{64}",digest or "") or not 0 < asset["size"] <= 128*1024*1024:
        raise ValueError("digest")
    folder = Path(root)/"releases"/"upstream"/"StarBox"/tag
    folder.mkdir(parents=True,exist_ok=True)
    target = folder/"StarBox.zip"
    if not target.exists():
        tmp = None
        try:
            with urllib.request.urlopen(url,timeout=25) as src, tempfile.NamedTemporaryFile(dir=folder,delete=False) as dest:
                tmp = Path(dest.name)
                left = asset["size"]
                while left:
                    chunk = src.read(min(left,65536))
                    if not chunk:
                        raise ValueError("truncated")
                    dest.write(chunk)
                    left -= len(chunk)
                if src.read(1):
                    raise ValueError("size")
            if "sha256:"+hashlib.sha256(tmp.read_bytes()).hexdigest() != digest:
                raise ValueError("digest")
            tmp.rename(target)
        finally:
            if tmp:
                tmp.unlink(missing_ok=True)
    if "sha256:"+hashlib.sha256(target.read_bytes()).hexdigest() != digest:
        raise ValueError("local digest")
    try:
        result = inspect_release(target)
    except (KeyError, ValueError, zipfile.BadZipFile):
        result = dict(state="review",changed=["archive"],removed=[],added=[],server_changed=True)
    return dict(result,version=tag,path=str(target),ok=True)
