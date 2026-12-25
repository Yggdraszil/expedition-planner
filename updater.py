"""Updates of the Windows copy: looks at the newest GitHub release and puts its files in place.

tools/release.sh publishes latest.json (version, notes, checksum) and update.zip (the program without
Python and tesseract). Nothing is changed until the page asks for it (POST /api/update). The new files
are laid out in "staged"; launcher.py swaps them in, and undoes that if the new version does not start.
"""
import hashlib
import io
import json
import os
import shutil
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

APP = Path(__file__).resolve().parent
HOME = APP.parent                      # the unpacked folder: launcher.py, python, app
PAGE = "https://github.com/Yggdraszil/expedition-planner/releases/latest"
BASE = os.environ.get("EXPEDITION_UPDATE_URL", PAGE + "/download")
EVERY = 600                            # seconds between looks
RESTART = 42                           # exit code that makes launcher.py start the planner again
OWN = {"data/prices_cache.json", "data/user_recipes.json", "data/user_prices.json"}   # never overwritten


def number(version):
    return tuple(int(x) for x in version.split("."))


def fetch(name, timeout=20):
    req = urllib.request.Request(f"{BASE}/{name}", headers={"User-Agent": "expedition-planner"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


class Updater:
    def __init__(self):
        self.version = json.loads((APP / "version.json").read_text())["version"]
        self.runtime = int((HOME / "runtime.txt").read_text())
        self.latest, self.looked, self.error = None, 0.0, ""
        self.busy = threading.Lock()
        failed = HOME / "update.failed"
        self.failed = failed.read_text().strip() if failed.exists() else ""

    def status(self, force=False):
        if force or time.time() - self.looked > EVERY:
            self.looked = time.time()
            try:
                self.latest, self.error = json.loads(fetch("latest.json")), ""
            except Exception as e:       # offline, GitHub down: just try again later
                self.error = str(e)
        new = self.latest if self.latest and number(self.latest["version"]) > number(self.version) else None
        notes = [n for h in new["history"] if number(h["version"]) > number(self.version) for n in h["notes"]] if new else []
        return {"version": self.version, "latest": new and new["version"], "notes": notes, "error": self.error, "failed": self.failed,
                # A new Python or tesseract does not fit in an update: then the whole zip is needed.
                "download": PAGE if new and new["runtime"] > self.runtime else None}

    def install(self):
        """Put the newest version's files in place. The caller then ends the program with RESTART."""
        with self.busy:
            s = self.status(force=True)
            if not s["latest"]:
                raise ValueError(s["error"] or "this is already the newest version")
            if s["download"]:
                raise ValueError("this version needs a fresh download")
            data = fetch("update.zip", 60)
            if hashlib.sha256(data).hexdigest() != self.latest["sha256"]:
                raise ValueError("the download came through damaged, try again")
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                files = {n: z.read(n) for n in z.namelist() if not n.endswith("/")}
            if any(not (APP / n).resolve().is_relative_to(APP) for n in files) or "version.json" not in files:
                raise ValueError("the update looks wrong, nothing was changed")
            # Windows does not let go of files the running planner has open, so they are only laid out
            # here; launcher.py swaps them in once this program has ended.
            new = HOME / "staged"
            shutil.rmtree(new, ignore_errors=True)
            for n, content in files.items():
                if n in OWN and (APP / n).exists():
                    continue
                if n == "data/glyphs.json" and (APP / n).exists():      # keep what this copy learnt itself
                    content = json.dumps({**json.loads(content), **json.loads((APP / n).read_text())}).encode()
                (new / n).parent.mkdir(parents=True, exist_ok=True)
                (new / n).write_bytes(content)
            (HOME / "update.failed").unlink(missing_ok=True)
            (HOME / "update.pending").write_text(s["latest"])


def started():
    """The new version runs: no need to go back any more."""
    (HOME / "update.pending").unlink(missing_ok=True)
