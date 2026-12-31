"""Live mode: watch the game window and tell the page what it shows.

It only looks (grim screenshots, a few a second); nothing is ever sent to the game. Three things
are recognised: the overlay map (the layout), the rune bars floating over remnants, and an open
Runeshape Combinations book. Bars and books are tied to a remnant by finding the player on the
saved layout: the icons and walls of the minimap (or of the overlay map, when that is open) are
fitted onto it, and a bar's place on screen says how far from the player its remnant stands.
"""
import collections
import json
import os
import shutil
import threading
import time
from pathlib import Path

import cv2
import numpy as np

import area
import bar
import book
import detect
import mods
import reach
import ring
import screen
import walls
import whole

ROOT = Path(__file__).resolve().parent
FRAMES = ROOT / "data" / "live"
FRAMES_MAX = 1_500_000_000     # bytes kept over all sessions; the oldest sessions go first
IDLE_STOP = 90                 # seconds without a page asking before the watcher stops
# Minimap in a 2560x1440 picture (it is anchored to the top right corner) and the player in it.
MINI, MINI_AT = (2190, 8, 2552, 372), (180, 181)
EDGE = 138                     # icons further out than this are pinned to the minimap's rim
# Size of the overlay map and its icons, by the game's Map Zoom option: 1 at 100%, 0.835 at its lowest.
SIZES = (1.0, 0.84, 0.92)
PLAYER = (1280, 699)           # the player on screen, and on the overlay map until it is dragged
LIFT = 21                      # that is this many pixels above the middle, on a screen of any height


PAUSE = {k: cv2.imread(str(ROOT / "templates" / "bar" / f"pause_{k}.png"), cv2.IMREAD_GRAYSCALE) for k in ("menu", "banner")}


# The objective under the minimap (or under the map's modifiers, when the overlay map is open).
GOAL = {k: cv2.imread(str(ROOT / "templates" / "bar" / f"goal_{k}.png"), cv2.IMREAD_GRAYSCALE) for k in ("place", "done")}
# The same line on a 1920x1080 screen, where the letters are not a scaled copy of the larger ones. "Map Completed"
# has not been seen there yet, so its larger picture has to do, with a lower score.
GOAL_1080 = cv2.imread(str(ROOT / "templates" / "bar" / "goal_place_1080.png"), cv2.IMREAD_GRAYSCALE)


def goal(img, raw=None):
    """"place" while explosives can be placed, "done" once "Map Completed" shows, or None.

    raw is the picture before it was enlarged, when it was."""
    small = raw is not None and raw.shape[0] == 1080
    if small:
        side = cv2.cvtColor(raw[248:848, raw.shape[1] - 350:], cv2.COLOR_BGR2GRAY)
        if cv2.matchTemplate(side, GOAL_1080, cv2.TM_CCOEFF_NORMED).max() > 0.75:
            return "place"
    right = img.shape[1] - 30
    side = cv2.cvtColor(img[330:1130, right - 430:right + 6], cv2.COLOR_BGR2GRAY)
    for k, t in GOAL.items():
        if cv2.matchTemplate(side[:, side.shape[1] - t.shape[1] - 12:], t, cv2.TM_CCOEFF_NORMED).max() > (0.55 if small and k == "done" else 0.65):
            return k
    return None


def paused(img, what):
    """Is the pause menu, or the GAME PAUSED strip that also shows over an open book, on screen?"""
    x0, x1, y0, y1 = {"menu": (-200, 200, 250, 380), "banner": (-170, 170, 165, 245)}[what]
    c = img.shape[1] // 2
    g = cv2.cvtColor(img[y0:y1, c + x0:c + x1], cv2.COLOR_BGR2GRAY)
    # On a 1920x1080 screen these letters are 8% larger than their share of the picture.
    return any(cv2.matchTemplate(g, t, cv2.TM_CCOEFF_NORMED).max() > 0.6
               for t in (PAUSE[what], cv2.resize(PAUSE[what], None, fx=1.08, fy=1.08, interpolation=cv2.INTER_CUBIC)))


def bar_offset(x, y):
    """Map pixels from the player to the remnant under a bar at screen x, y (2560x1440)."""
    return (x - 1280) / 11.6, float(np.interp(y, [-263, 151, 520, 812, 1231], [-85, -35, 10, 38, 78]))


def normal(img):
    k = 1440 / img.shape[0]
    if k == 1:
        return img
    return cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_LANCZOS4)


def shrunk(t, a, size):
    """An icon and its mask as they look on a map drawn at this size."""
    if size == 1:
        return t, a
    k = dict(fx=size, fy=size, interpolation=cv2.INTER_AREA)
    return cv2.resize(t, None, **k), cv2.threshold(cv2.resize(a, None, **k), 127, 255, cv2.THRESH_BINARY)[1]


def minimap(img, size=1.0):
    """(icons [(type, dx, dy)], wall points Nx2), both relative to the player."""
    x0, y0, x1, y1 = MINI
    right = img.shape[1] - 2560
    m = img[y0:y1, x0 + right:x1 + right]
    found = detect.find_markers(m, 1.0)
    if size != 1:                 # not known whether Map Zoom changes these icons too: take what fits better
        other = detect.find_markers(m, size)
        if sum(k["score"] for k in other) > sum(k["score"] for k in found):
            found = other
    hsv = cv2.cvtColor(m, cv2.COLOR_BGR2HSV)
    wall = cv2.inRange(hsv, (95, 35, 125), (140, 150, 255))
    for k in found:
        cv2.circle(wall, (int(k["x"]), int(k["y"])), 16, 0, -1)
    cx, cy = MINI_AT
    ys, xs = np.nonzero(wall)
    w = np.stack([xs - cx, ys - cy], 1).astype(float)
    w = w[(np.abs(w).max(1) < 150) & (np.hypot(w[:, 0], w[:, 1]) > 14)] if len(w) else w
    if len(w) > 400:
        w = w[np.random.RandomState(0).permutation(len(w))[:400]]
    icons = [(k["type"], k["x"] - cx, k["y"] - cy) for k in found if k["type"] != "player"]
    return [i for i in icons if max(abs(i[1]), abs(i[2])) < EDGE], w


class Layout:
    def __init__(self, data):
        self.w, self.h, self.scale = data["width"], data["height"], data.get("scale") or 1
        self.markers = [m for m in data["markers"] if m["type"] != "player"]
        self.remnants = [m for m in self.markers if m["type"] == "remnant"]
        self.points = collections.defaultdict(list)
        for m in self.markers:
            self.points[m["type"]].append((m["x"], m["y"]))
        self.points = {k: np.array(v, float) for k, v in self.points.items()}
        self.outline = data.get("outline") or []
        self.cut = data.get("cut") or []      # sides on which the map is cut off
        self.pad = 60
        lines = np.full((int(self.h) + 2 * self.pad, int(self.w) + 2 * self.pad), 255, np.uint8)
        for p in data.get("outline") or []:
            cv2.polylines(lines, [np.array(p, np.int32) + self.pad], True, 0, 2)
        self.far = cv2.distanceTransform(lines, cv2.DIST_L2, 3) if data.get("outline") else None

    def _fit(self, icons, walls, scale):
        out = []
        for t, dx, dy in icons:
            for x, y in self.points.get(t, ()):
                at = np.array((x - scale * dx, y - scale * dy))
                if not (-60 < at[0] < self.w + 60 and -60 < at[1] < self.h + 60):
                    continue
                hits = 0
                for t2, a, b in icons:
                    if t2 in self.points:
                        hits += np.hypot(*(self.points[t2] - (at + scale * np.array((a, b)))).T).min() < 8
                on = 0.0
                if self.far is not None and len(walls) >= 60:
                    q = (at + scale * walls + self.pad).round().astype(int)
                    ok = (q[:, 0] >= 0) & (q[:, 1] >= 0) & (q[:, 0] < self.far.shape[1]) & (q[:, 1] < self.far.shape[0])
                    on = float((self.far[q[ok, 1], q[ok, 0]] < 4).sum() / len(q))
                out.append((hits / max(3, len(icons)) + on, hits, on, at))
        return out

    def locate(self, icons, walls):
        """Where the player stands on the layout: (x, y), or None when that is not certain."""
        icons = [i for i in icons if i[0] in self.points]
        for scales in (sorted({self.scale, 1.0}), np.arange(0.6, 1.5, 0.05) * self.scale):
            fits = sorted((f for s in scales for f in self._fit(icons, walls, s)), key=lambda f: -f[0])
            if not fits:
                continue
            score, hits, on, at = fits[0]
            other = next((f[0] for f in fits if np.hypot(*(f[3] - at)) > 25), 0)
            sure = hits >= 3 and hits >= 0.6 * len(icons) or hits >= 2 and on >= 0.45 or hits >= 1 and on >= 0.6
            if sure and score - other >= 0.25:
                return at
        return None

    def shift(self, markers):
        """(dx, dy) that lays newly detected markers onto this layout, or None for another map."""
        new = [m for m in markers if m["type"] != "player"]
        votes = collections.Counter()
        for m in new:
            for x, y in self.points.get(m["type"], ()):
                votes[round((x - m["x"]) / 6), round((y - m["y"]) / 6)] += 1
        best = (0, None)
        for (a, b), _ in votes.most_common(8):
            d = np.array((a * 6.0, b * 6.0))
            for _ in range(2):
                pairs = []
                for m in new:
                    p = self.points.get(m["type"])
                    if p is None:
                        continue
                    e = p - (np.array((m["x"], m["y"])) + d)
                    i = np.hypot(e[:, 0], e[:, 1]).argmin()
                    if np.hypot(*e[i]) < 10:
                        pairs.append(e[i])
                if pairs:
                    d = d + np.mean(pairs, 0)
            if len(pairs) > best[0]:
                best = (len(pairs), d)
        need = max(4, 0.45 * min(len(new), len(self.markers)))
        return best[1] if best[0] >= need else None


def pick(layout, at, x, y):
    """(remnant id or None, candidate ids) for a bar at screen x, y with the player at `at`."""
    dx, dy = bar_offset(x, y)
    want = at + layout.scale * np.array((dx, dy))
    near = sorted((float(np.hypot(m["x"] - want[0], m["y"] - want[1])), m["id"]) for m in layout.remnants)
    if not near:
        return None, []
    sure = near[0][0] <= 14 * layout.scale and (len(near) < 2 or near[1][0] - near[0][0] >= 9 * layout.scale)
    return (near[0][1] if sure else None), [i for d, i in near[:4] if d < 90 * layout.scale]


def agrees(bar_runes, rows):
    """Does a book fit this bar? Every rune the bar shows must sit in the same slot of each row."""
    known = [r["runes"] for r in rows if r["runes"]]
    low = [x.lower() for x in bar_runes]
    if all(low) and any([x.lower() for x in r] == low for r in known):   # the reward picked from this book
        return True
    return bool(known) and any(bar_runes) and all(
        len(r) <= len(bar_runes) and all(i < len(r) and r[i].lower() == x.lower() for i, x in enumerate(bar_runes) if x)
        for r in known)


class Watcher:
    """Turns frames into events. `match` looks book rows up, `recipes` gives the dictionary."""

    def __init__(self, match, recipes, emit, keep=None):
        self.match, self.recipes, self.emit, self.keep = match, recipes, emit, keep or (lambda *a: None)
        self.layout = None
        self.sent = {}            # remnant id -> last bar sent
        self.gone = {}            # remnant id -> since when its full bar has had no icon
        self.last_bars = []
        self.book_key = self.book_done = None
        self.session = {}         # rows of the book that is open, by reward
        self.map_seen = None
        self.map_done = 0.0
        self.map_key = None
        self.told = {}
        self.seed = None          # which map this is, from the game's log
        self.phase = None         # what the page is doing: setup, read, reroll, placing
        self.charges = area.Charges()
        self.armed = self.done = False   # "Place Explosives" was seen on this map; it has gone off
        self.goals, self.goal_at = 0, -1e9
        self.waiting = None       # a book read before its remnant could be found
        self.map_after = False    # the overlay map was seen since then
        self.full_at = -1e9
        self.size, self.tries = 1.0, 0   # how big the overlay map is drawn; kept from map to map
        self.mid = self.seat = PLAYER    # the player's X on the open overlay map: before and after dragging it
        self.last = None          # (layout, cuts) of the picture before, to tell scenery from walls
        self.offer = None         # a picture not taken because the map is cut off in it
        self.accept = False       # the player said to use a cut-off map
        self.ring = self.blast = None   # the green blast circle: last measured, and settled on
        self.ring_at = 0
        self.walls = walls.Seen() # the walls as each picture of this map showed them
        self.asks = True          # the page can ask for the map to be moved (not when loaded before it could)

    def new_area(self):
        """Another map: nothing known about the last one counts any more."""
        self.layout, self.sent, self.gone, self.last_bars, self.session = None, {}, {}, [], {}
        self.waiting = self.map_seen = self.map_key = self.book_key = self.book_done = None
        self.full_at = -1e9
        self.last = self.offer = self.ring = self.blast = None
        self.accept = False
        self.walls = walls.Seen()
        self.phase = "setup"
        self.armed, self.done, self.goals = False, False, 0
        self.charges = area.Charges()

    def set_layout(self, data):
        phase = (data or {}).get("phase")
        if phase == "fight":
            self.done = True
        elif self.phase == "fight" and phase:      # the page asked to go on reading
            self.done = self.armed = False
        self.phase = phase
        self.layout = Layout(data) if data and data.get("width") and data.get("markers") else None
        ids = {m["id"] for m in self.layout.remnants} if self.layout else set()
        self.sent = {k: v for k, v in self.sent.items() if k in ids}
        if self.waiting and self.map_after and self.layout:
            icons, walls, bars, rows, got = self.waiting
            self.waiting = None
            at = self.layout.locate(icons, walls)
            rid, near = self.whose(at, bars, rows)
            self.emit("book", id=rid, near=near, rows=rows, carry=got["carry"], unread=got["unread"])

    def tell(self, kind, **data):
        """An event that is only worth sending when it is news."""
        key = json.dumps(data, sort_keys=True)
        if key != self.told.get(kind):
            self.told[kind] = key
            self.emit(kind, **data)

    # --- where am I ---
    def position(self, img, overlay):
        if self.layout is None:
            return None
        if not overlay:
            return self.layout.locate(*minimap(img, self.size))
        d = self.layout.shift([{"type": "remnant", "x": x, "y": y} for x, y in self.overlay_icons(img)])
        if d is None:
            d = self.layout.shift(detect.find_markers(img, self.size))
        return None if d is None else np.array(self.on_map(img), float) + d

    def on_map(self, img):
        """The player's orange X on the overlay map: mid-screen, unless the map was dragged."""
        t, a = shrunk(*detect.TEMPLATES["player"], self.size)
        half = t.shape[0] // 2
        res = cv2.matchTemplate(img[:1215], t, cv2.TM_CCOEFF_NORMED, mask=a)
        res[~np.isfinite(res)] = 0
        res[:whole.BUFFS[1], :whole.BUFFS[0]] = 0
        x, y = self.mid
        if res[y - half - 4:y - half + 5, x - half - 4:x - half + 5].max() > 0.5:
            self.seat = self.mid
            return self.seat
        for _ in range(4):            # other icons have the same shape, but not its orange
            _, s, _, (x, y) = cv2.minMaxLoc(res)
            if s < 0.68:
                break
            hsv = cv2.cvtColor(img[y:y + 2 * half, x:x + 2 * half], cv2.COLOR_BGR2HSV)
            if cv2.inRange(hsv, (5, 120, 140), (25, 255, 255)).mean() / 255 > 0.032:
                self.seat = (x + half, y + half)
                break
            res[max(0, y - 12):y + 12, max(0, x - 12):x + 12] = 0
        return self.seat              # not to be seen under an effect: where it was last

    def overlay_icons(self, img):
        """Remnant icons in the middle of the picture: the overlay map is open when there are some."""
        out = self.icons_at(img, self.size)
        if len(out) >= 3:
            return out
        # No map, or one drawn at another size: try one other size per picture, that is cheap enough.
        self.tries += 1
        size = SIZES[self.tries % len(SIZES)]
        if abs(size - self.size) < 0.03:
            return out
        other = self.icons_at(img, size)
        if len(other) < 3:
            return out
        self.size = self.exact(img, other)
        return self.icons_at(img, self.size)

    @staticmethod
    def exact(img, icons):
        """The size the map is drawn at, from how well these remnant icons fit at each size."""
        best = (-1, 1.0)
        for size in np.arange(0.78, 1.045, 0.005):
            t, a = shrunk(*detect.TEMPLATES["remnant"], float(size))
            fit = []
            for x, y in icons:
                x0, y0 = int(x - t.shape[1] / 2) - 3, int(y - t.shape[0] / 2) - 3
                res = cv2.matchTemplate(img[y0:y0 + t.shape[0] + 6, x0:x0 + t.shape[1] + 6], t, cv2.TM_CCOEFF_NORMED, mask=a)
                fit.append(float(res[np.isfinite(res)].max(initial=0)))
            best = max(best, (float(np.median(fit)), float(size)))
        # The icons alone are good to about 2%, so sizes near an end of the option are taken as that end.
        return 1.0 if best[1] > 0.965 else 0.835 if best[1] < 0.856 else round(best[1], 3)

    @staticmethod
    def icons_at(img, size):
        part = img[60:1180, 420:2130]
        t, a = shrunk(*detect.TEMPLATES["remnant"], size)
        res = cv2.matchTemplate(part, t, cv2.TM_CCOEFF_NORMED, mask=a)
        res[~np.isfinite(res)] = 0
        out = []
        while len(out) < 40:
            _, s, _, (x, y) = cv2.minMaxLoc(res)
            if s < 0.78:
                break
            res[max(0, y - 12):y + 12, max(0, x - 12):x + 12] = 0
            out.append((x + 420 + t.shape[1] / 2, y + 60 + t.shape[0] / 2))
        return sorted(out)

    # --- one frame ---
    def frame(self, img, now=None):
        raw, img = img, normal(img)
        mid = (PLAYER[0], round(720 - LIFT * 1440 / raw.shape[0]))
        if mid != self.mid:
            self.mid = self.seat = mid
        now = time.time() if now is None else now
        blind = {"book": False, "bars": 0, "overlay": 0, "at": None}
        if paused(img, "menu"):          # the menu covers part of the map, and nothing moves anyway
            self.last_bars, self.map_seen = [], None
            return blind
        if now - self.goal_at > 0.9:
            self.goal_at = now
            what = goal(img, raw)
            self.armed = self.armed or what == "place"
            # Some maps say "Map Completed" from the start, so it only counts after "Place Explosives".
            self.goals = self.goals + 1 if self.armed and what == "done" else 0
            if self.goals >= 2:
                self.done = True
                self.emit("detonated")
                return blind
        left = self.charges.read(img)
        if left is not None:
            self.tell("charges", left=left)
        self.circle(img, now)
        strips = book._strips(img)
        if not strips and paused(img, "banner"):
            self.last_bars, self.map_seen = [], None
            return blind
        bars = [b for b in bar.read(img) if b["runes"] and None not in b["runes"] and any(b["runes"])]
        # A bar counts once two frames in a row read the same: bars fade in and fill slot by slot.
        steady = [b for b in bars if any(b["runes"] == o["runes"] and b["crowned"] == o["crowned"] and b["liquid"] == o["liquid"]
                                         and abs(b["x"] - o["x"]) < 260 and abs(b["y"] - o["y"]) < 260 for o in self.last_bars)]
        self.last_bars = bars
        overlay = None
        if not strips and (now - self.map_done > 1.0 or steady or self.map_seen):
            overlay = self.overlay_icons(img)
            self.map_done = now
            self.map(img, overlay, now)
        elif strips:
            overlay = self.overlay_icons(img) if steady else []
        at = None
        if steady:
            at = self.position(img, len(overlay or []) >= 3)
            if at is not None:
                self.tell("here", x=round(float(at[0])), y=round(float(at[1])))
        if at is not None:
            for b in steady:
                self.bar(img, b, at, now)
        if strips:
            self.book(img, strips, steady or bars, at, raw)
        else:
            self.book_key = self.book_done = None
            self.session = {}
        return {"book": bool(strips), "bars": len(bars), "overlay": len(overlay or []), "at": None if at is None else at.tolist()}

    def circle(self, img, now):
        """The green circle around the explosive about to be placed: the blast radius itself."""
        if self.phase in ("placing", "fight") or now - self.ring_at < 0.5:
            return
        self.ring_at = now
        size, before = ring.measure(img), self.ring
        self.ring = size
        # Two pictures in a row must agree; after that only a real change is news.
        if size and before and abs(size - before) < 1 and (self.blast is None or abs(size - self.blast) > 1.5):
            self.blast = size
            self.emit("blast", blast=size)

    def map(self, img, icons, now):
        if len(icons) < 3:
            self.map_seen, self.seat = None, self.mid
            return
        # The reach is measured until there is a route; after that it would only disturb it.
        line = self.line(img) if self.phase in (None, "setup", "read") else None
        if line and self.layout:
            self.tell("reach", reach=line)
        # Once a charge is down the route is locked, so there is nothing more to look for.
        if self.phase == "placing" and self.layout and not self.waiting:
            return
        if self.map_seen != icons:       # still fading in or scrolling: wait for the same picture twice
            self.map_seen = icons
            return
        if icons == self.map_key and not self.waiting and (self.layout or now - self.full_at < 10):
            return
        # On the map already known, look for missed icons now and then (soon, while part of it is missing).
        if self.layout and now - self.full_at < (3 if self.layout.cut else 12) and self.layout.shift([{"type": "remnant", "x": x, "y": y} for x, y in icons]) is not None:
            return
        self.map_key = icons
        found = detect.detect(img, scale=self.size)
        found["reach"] = line
        rem = sum(m["type"] == "remnant" for m in found["markers"])
        if rem < 3:
            return
        self.full_at = now
        d = self.layout.shift(found["markers"]) if self.layout else None
        found["cut"] = self.cuts(img, found)
        found["mods"] = mods.read(img)
        found["blast"] = self.blast
        if found["cut"] and d is None and self.asks and not self.accept:
            if self.layout and self.seed:     # this map is known; the picture just does not show enough of it
                return
            self.offer = (img, found, rem)
            if json.dumps({"sides": found["cut"], "seed": self.seed}, sort_keys=True) != self.told.get("cut"):
                self.keep("cut", img, {"remnants": rem, "sides": found["cut"]})
            self.tell("cut", sides=found["cut"], seed=self.seed)
            return
        self.take(img, found, rem, d)

    def take(self, img, found, rem, d=None):
        """Use this picture of the overlay map as the layout, or add it to the one there is."""
        self.offer = None
        self.told.pop("cut", None)
        self.map_after = True
        if d is None:
            self.sent = {}
            self.walls = walls.Seen()
            self.walls.add(found)
        else:                     # what several pictures agree on; one alone also shows fire, monsters and texts
            self.walls.add(found)
            found["walls"] = self.walls.agree(self.layout)
        self.walls.save(FRAMES / "walls.json", self.seed)
        self.keep("map", img, {"remnants": rem, "shift": None if d is None else d.tolist(), "cut": found["cut"]})
        self.emit("layout", data=found, seed=self.seed, shift=None if d is None else [round(float(v), 1) for v in d])

    def take_anyway(self):
        """The player wants the map as it is, though part of it is out of sight."""
        self.accept = True
        if self.offer:
            self.take(*self.offer)

    def cuts(self, img, found):
        """The sides on which the map runs out of sight, e.g. ["right", "top"]."""
        ends = whole.cut(img)
        before, self.last = self.last, (Layout(found), ends)
        if before and ends:
            d = before[0].shift(found["markers"])
            if d is not None and np.hypot(*d) > 30:    # the map was dragged: what stayed put is scenery
                ends = [e for e in ends if not any(e[0] == o[0] and abs(e[1] - o[1]) < 6 and abs(e[2] - o[2]) < 6 for o in before[1])]
        return sorted({e[0] for e in ends})

    def line(self, img):
        """The dotted placement line on the overlay map; its dots are about 20 px apart."""
        line = reach.measure(img)
        return line if line and 14 <= line["spacing"] / self.size <= 28 else None

    def bar(self, img, b, at, now):
        rid, near = pick(self.layout, at, b["x"], b["y"])
        if rid is None:
            return
        full = all(b["runes"])
        what = [b["runes"], b["crowned"], b["liquid"] if full else None]
        # A full bar is a reroll only when its Liquid Verisium icon is gone, and stays gone for a moment.
        if full and b["liquid"] is None:
            return
        if not full or b["liquid"]:
            self.gone.pop(rid, None)
        elif now - self.gone.setdefault(rid, now) < 1.0:
            return
        if self.sent.get(rid) == what:
            return
        rows = bar.rewards(b["runes"], self.recipes())
        if not rows:
            return
        self.sent[rid] = what
        self.keep("bar", img, {"id": rid, "at": at.tolist(), "bar": b})
        self.emit("bar", id=rid, runes=b["runes"], full=full, rerolled=full and b["liquid"] is False, carry=b["crowned"],
                  rows=[{"qty": r["qty"], "item": r["item"], "runes": r["runes"]} for r in rows])

    def book(self, img, strips, bars, at, raw=None):
        x0, x1 = min(s[0] for s in strips), max(s[0] + s[2] for s in strips)
        y0, y1 = strips[0][1], strips[-1][1] + strips[-1][3]
        small = cv2.resize(cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY), (64, 48), interpolation=cv2.INTER_AREA).astype(int)
        key = (len(strips), small)
        same = self.book_key is not None and key[0] == self.book_key[0] and np.abs(small - self.book_key[1]).mean() < 2
        self.book_key = key
        if not same or (self.book_done is not None and self.book_done[0] == key[0] and np.abs(small - self.book_done[1]).mean() < 2):
            return
        self.book_done = key
        got = self.match(book.read_well(img if raw is None else raw, self.match))
        rows = [{"qty": r["qty"], "item": r["item"], "runes": r["runes"], "count": r["count"]} for r in got["rows"]]
        if not rows:
            return
        name = lambda r: (r["qty"], r["item"], r["count"])
        new = {name(r): r for r in rows}
        # Scrolling a long book shows more rows of the same remnant; no row in common is another book.
        self.session = {**self.session, **new} if set(new) & set(self.session) else new
        rows = list(self.session.values())
        if at is None:
            at = self.position(img, len(self.overlay_icons(img)) >= 3)
        rid, near = self.whose(at, bars, rows)
        self.keep("book", img, {"id": rid, "near": near, "at": None if at is None else at.tolist(), "rows": rows, "bars": bars})
        if at is None:      # keep it until the overlay map has been opened
            self.waiting, self.map_after, self.full_at = (*minimap(img, self.size), bars, rows, got), False, -1e9
            self.emit("unplaced", rewards=len(rows))
            return
        self.waiting = None
        self.emit("book", id=rid, near=near, rows=rows, carry=got["carry"], unread=got["unread"])

    def whose(self, at, bars, rows):
        """(remnant id or None, candidate ids) of a book, from the bars in view and the player's place."""
        if at is None:
            return None, []
        fits = [b for b in bars if agrees(b["runes"], rows)]
        if len(fits) == 1:
            return pick(self.layout, at, fits[0]["x"], fits[0]["y"])
        # No bar to go by: the remnant next to the player, if there is only one.
        d = sorted((float(np.hypot(m["x"] - at[0], m["y"] - at[1])) / self.layout.scale, m["id"]) for m in self.layout.remnants)
        near = [i for v, i in d[:4] if v < 90]
        sure = not fits and d and d[0][0] < 45 and (len(d) < 2 or d[1][0] > d[0][0] + 45)
        return (d[0][1] if sure else None), near


class Live:
    """The background thread and the events waiting for the page."""

    def __init__(self, match, recipes):
        self.match, self.recipes = match, recipes
        self.news = threading.Condition()
        self.events, self.seq, self.asked = [], 0, 0.0
        self.thread, self.layout, self.stop_now = None, None, False
        self.layout_new = self.again = False
        self.dir = self.picture = None
        self.anyway = False

    def emit(self, kind, **data):
        with self.news:
            self.seq += 1
            self.events = (self.events + [{"seq": self.seq, "kind": kind, **data}])[-60:]
            self.news.notify_all()

    def wait(self, after, wait=20):
        """Events newer than `after`; -1 only learns the current number."""
        with self.news:
            self.asked = time.time()
            if after < 0 or after > self.seq:
                return {"seq": self.seq, "on": self.running(), "events": []}
            self.news.wait_for(lambda: self.seq > after, timeout=wait)
            self.asked = time.time()
            return {"seq": self.seq, "on": self.running(), "events": [e for e in self.events if e["seq"] > after]}

    def running(self):
        return bool(self.thread and self.thread.is_alive() and not self.stop_now)

    def take_anyway(self):
        self.anyway = True

    def set_layout(self, data):
        with self.news:
            self.layout, self.layout_new = data, True

    def start(self):
        with self.news:
            self.asked = time.time()
            self.again = True        # a page that just connected needs the current state once more
            if self.running():
                return
            old = self.thread
            self.stop_now = False
        if old and old.is_alive():
            old.join(5)
        self.thread = threading.Thread(target=self.run, daemon=True, name="live")
        self.thread.start()

    def stop(self):
        self.stop_now = True

    def keep(self, kind, img, info):
        """Save a frame with what was made of it, to tune the reading on later."""
        if kind == "map":
            self.picture = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes()
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            name = f"{time.strftime('%H%M%S')}-{int(time.time() * 1000) % 1000:03d}-{kind}"
            cv2.imwrite(str(self.dir / f"{name}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 95])
            with (self.dir / "log.jsonl").open("a") as f:
                f.write(json.dumps({"frame": name, **info}, default=str) + "\n")
        except (OSError, TypeError, ValueError) as e:
            print("live: frame not kept:", e)

    def tidy(self):
        runs = sorted(d for d in FRAMES.glob("2*") if d.is_dir()) if FRAMES.exists() else []
        size = {d: sum(f.stat().st_size for f in d.iterdir()) for d in runs}
        while runs and sum(size[d] for d in runs) > FRAMES_MAX:
            shutil.rmtree(runs.pop(0), ignore_errors=True)

    def run(self):
        me = threading.current_thread()
        try:
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 10)   # the game comes first
        except OSError:
            pass
        threads = cv2.getNumThreads()
        cv2.setNumThreads(2)         # under one core in all, half of what the default takes
        self.dir = FRAMES / time.strftime("%Y%m%d-%H%M%S")
        FRAMES.mkdir(parents=True, exist_ok=True)      # a fresh copy has none yet
        self.tidy()
        eye = Watcher(self.match, self.recipes, self.emit, self.keep)
        self.layout_new = True
        kept, where, seed = 0.0, area.Area(), None
        while not self.stop_now and self.thread is me and time.time() - self.asked < IDLE_STOP:
            t = time.time()
            try:
                if self.again:
                    self.again, eye.told = False, {}
                here = where.read()
                if here:
                    eye.tell("area", **here)
                    if here["seed"] and here["seed"] != seed:
                        if seed:
                            eye.new_area()
                        eye.seed = seed = here["seed"]
                        eye.walls.load(FRAMES / "walls.json", seed)
                        self.layout_new = True
                    if not here["inside"]:       # hideout, town, other maps: no pictures at all
                        eye.tell("state", text="")
                        time.sleep(1)
                        continue
                if self.layout_new:
                    with self.news:
                        data, self.layout_new = self.layout, False
                    eye.asks = not data or "cut" in data
                    if data and data.get("seed") and seed and data["seed"] != seed:
                        data = {"phase": "setup"}          # the page still shows the previous map
                    eye.set_layout(data)
                if self.anyway:
                    self.anyway = False
                    eye.take_anyway()
                if eye.done:                     # the fight is on: no pictures until the next map
                    eye.tell("state", text="")
                    time.sleep(1)
                    continue
                img = cv2.imdecode(np.frombuffer(screen.grab(kind="ppm"), np.uint8), cv2.IMREAD_COLOR)
                seen = eye.frame(img)
                eye.tell("state", text="")
                # Now and then a frame where a remnant was in view but could not be placed.
                if (seen["bars"] or seen["book"]) and seen["at"] is None and time.time() - kept > 5:
                    kept = time.time()
                    self.keep("lost", normal(img), seen)
                pause = 0.7 if eye.phase == "placing" else 0.3
            except screen.GrabError as e:
                eye.tell("state", text=str(e))
                pause = 2.0
            except Exception as e:       # one odd frame must not end the session
                print("live:", repr(e))
                pause = 1.0
            time.sleep(max(0.05, pause - (time.time() - t)))
        if self.thread is me:
            self.stop_now = True
            cv2.setNumThreads(threads)
