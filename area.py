"""Which area the player is in, and how many charges are left.

The game writes every area it loads to its own log ("Generating level 81 area
"ExpeditionLogBook_Tundra" with seed 123"), so live mode knows without taking a picture whether
there is anything to look at. The seed names one particular map: going to the hideout and back
gives the same one. Only those area lines are used; the rest of the log (chat) is skipped.
"""
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np

LINE = re.compile(rb'\] Generating level (\d+) area "([^"]+)" with seed (\d+)')
GRAND = "ExpeditionLogBook_"
NAMES = {"Tundra": "Frigid Bluffs", "Peninsula": "Craggy Peninsula", "Prairie": "Grazed Prairie",
         "Gully": "Sloughed Gully", "Atoll": "Barren Atoll", "Basin": "Stagnant Basin", "Tropical": "Lush Isle"}
STEAM = Path.home() / ".local/share/Steam/steamapps/common/Path of Exile 2/logs/LatestClient.txt"


def find_log():
    """The log of the running game (LatestClient.txt starts over with each launch), or None."""
    if os.environ.get("EXPEDITION_GAME_LOG"):
        return Path(os.environ["EXPEDITION_GAME_LOG"])
    if sys.platform == "win32":
        import screen_win
        return screen_win.game_log()
    for p in Path("/proc").glob("[0-9]*"):
        try:
            if b"PathOfExile" in (p / "cmdline").read_bytes():
                log = p / "cwd" / "logs" / "LatestClient.txt"
                if log.exists():
                    return log.resolve()
        except OSError:
            continue
    return STEAM if STEAM.exists() else None


class Area:
    """read() gives {"inside": bool, "name", "seed"}, or None when there is no log to go by."""

    def __init__(self):
        self.log, self.pos, self.rest, self.looked = None, 0, b"", -1e9
        self.now = None

    def read(self):
        if self.log is None or not self.log.exists():
            if time.time() - self.looked < 10:
                return self.now
            self.looked, self.log, self.pos, self.rest = time.time(), find_log(), 0, b""
            if self.log is None:
                self.now = None
                return None
        size = self.log.stat().st_size
        if size < self.pos:              # the game was started again
            self.pos, self.rest, self.now = 0, b"", None
        if size > self.pos:
            with self.log.open("rb") as f:
                f.seek(self.pos)
                data = self.rest + f.read()
                self.pos = f.tell()
            lines = data.split(b"\n")
            self.rest = lines.pop()
            for line in lines:
                m = LINE.search(line[:300])
                if m:
                    code = m.group(2).decode("utf-8", "replace")
                    inside = code.startswith(GRAND)
                    short = code[len(GRAND):] if inside else code
                    self.now = {"inside": inside, "name": NAMES.get(short, short), "seed": m.group(3).decode() if inside else None}
        return self.now or {"inside": False, "name": "", "seed": None}


class Charges:
    """The number in the box above the explosive, at the bottom of the screen (2560x1440)."""

    def __init__(self):
        self.crop = self.value = None
        self.same = 0

    def read(self, img):
        """The charges left, once two pictures in a row show the same; None when there is no box."""
        x = img.shape[1] // 2 + 410
        g = cv2.cvtColor(img[1236:1266, x:x + 52], cv2.COLOR_BGR2GRAY)
        if np.median(g) > 5 or g.max() < 100:      # black box; the 0 is grey instead of white
            self.crop = self.value = None
            return None
        if self.crop is None or np.abs(g.astype(int) - self.crop).mean() > 2:
            self.crop, self.value, self.same = g.astype(int), None, 0
            return None
        self.same += 1
        if self.same == 1:
            self.value = self._digits(g)
        return self.value

    def _digits(self, g):
        big = cv2.copyMakeBorder(255 - cv2.resize(g, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC), 20, 20, 20, 20, cv2.BORDER_REPLICATE)
        try:
            out = subprocess.run(["tesseract", "-", "-", "--psm", "7", "-c", "tessedit_char_whitelist=0123456789"],
                                 input=cv2.imencode(".png", big)[1].tobytes(), capture_output=True, timeout=5).stdout.decode().strip()
        except (OSError, subprocess.TimeoutExpired):
            return None
        return int(out) if out.isdigit() and int(out) <= 60 else None
