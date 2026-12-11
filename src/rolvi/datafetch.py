"""Get the real data. The public repo has the tool only; the data lives in a GitHub Release
(tag "data") and is downloaded once to ~/.rolvi/data, then checked for updates weekly.
Any failure keeps the data you already have (or demo data if there is none)."""

import hashlib
import json
import os
import threading
import shutil
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

from . import config as C

ZIP_NAME = "rolvi-data.zip"
CHECK_DAYS = 7
TIMEOUT = 60
MAX_BYTES = 200 * 1024 * 1024        # refuse anything bigger than 200 MB
status = "idle"                      # idle | downloading | done (read by the tools to warn the user)
UA = "rolvi"


def say(msg: str) -> None:
    print(f"[rolvi] {msg}", file=sys.stderr)   # stdout is the MCP channel: never print there


def base_url() -> str:
    return os.environ.get("ROLVI_DATA_URL", f"https://github.com/{C.DATA_REPO}/releases/download/data/")


def package_data() -> Path:
    return Path(__file__).resolve().parent / "data"


def download_dir() -> Path:
    from .settings import home_dir
    return home_dir() / "data"


def managed() -> bool:
    """True when the data is downloaded by us (not set by env and not shipped in the package)."""
    return not os.environ.get("ROLVI_DATA") and not (package_data() / "manifest.json").exists()


def _ssl() -> None:
    try:   # use the computer's own certificates (fixes SSL errors on some Windows setups)
        import truststore
        truststore.inject_into_ssl()
    except Exception:
        pass


def _get(url: str, limit: int | None = None) -> bytes:
    limit = limit or MAX_BYTES
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"download is bigger than {limit // 1024 // 1024} MB: refused")
    return data


def _local_built_at(folder: Path) -> str | None:
    f = folder / "manifest.json"
    try:
        return json.loads(f.read_text())["built_at"]
    except Exception:
        return None


def _safe_extract(zip_path: Path, dest: Path) -> None:
    """Only flat data files: no folders, no paths, nothing but .csv.gz and manifest.json."""
    with zipfile.ZipFile(zip_path) as z:
        names = z.namelist()
        if "manifest.json" not in names:
            raise ValueError("data zip has no manifest.json")
        for n in names:
            if "/" in n or "\\" in n or ".." in n or not (n.endswith(".csv.gz") or n == "manifest.json"):
                raise ValueError(f"unexpected file in data zip: {n}")
        z.extractall(dest)


def ensure(force: bool = False) -> str:
    """Make sure real data is on this computer. Returns what happened (for logs and tests)."""
    if not managed():
        return "local"
    folder = download_dir()
    stamp = folder / ".last_check"
    have = _local_built_at(folder)
    if have and not force and stamp.exists() and time.time() - stamp.stat().st_mtime < CHECK_DAYS * 86400:
        return "fresh"
    _ssl()
    try:
        rman = json.loads(_get(base_url() + "manifest.json", 1024 * 1024))
        remote, want_hash = rman["built_at"], rman.get("zip_sha256")
        if not want_hash:
            raise ValueError("release manifest has no zip_sha256: refused")
        if have and remote <= have:
            stamp.touch()
            return "up to date"
        say(f"downloading data ({remote})...")
        folder.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
            z = Path(tmp) / ZIP_NAME
            blob = _get(base_url() + ZIP_NAME)
            if hashlib.sha256(blob).hexdigest() != want_hash:
                raise ValueError("data zip does not match its checksum: refused")
            z.write_bytes(blob)
            new = Path(tmp) / "data"
            _safe_extract(z, new)
            old = Path(tmp) / "old"
            if folder.exists():
                folder.replace(old)      # swap fast so the tools never see a half-written folder
            new.replace(folder)
        (folder / ".last_check").touch()
        say("data ready")
        return "updated"
    except Exception as e:
        if have:
            say(f"could not check for new data, using what you have ({type(e).__name__})")
            return "offline"
        say(f"could not download data, using DEMO data ({type(e).__name__}: {e}). "
            "Try later with: rolvi download-data")
        return "failed"


def ensure_in_background() -> threading.Thread:
    """Start the download without blocking the server start (apps give up on slow servers).
    Tools answer from demo data, with a note, until it finishes."""
    def run():
        global status
        status = "downloading"
        try:
            ensure()
        finally:
            status = "done"
    t = threading.Thread(target=run, name="rolvi-data", daemon=True)
    t.start()
    return t
