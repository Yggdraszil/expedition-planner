"""The map's walls and border on the overlay map.

They are thin lavender or pale blue lines, drawn half see-through, so on sand they are hardly blue
at all: what tells them is being thin and bluer than the ground right beside them. Each one is a
closed curve in the game, so a loose end only means that something covers the line there (an icon,
the Checkpoint label, fire). Such gaps are closed again; left open, a route would go through them.
"""
import json

import cv2
import numpy as np


def outline(img, markers, scale):
    """Closed polygons around every line, as the page and the routing use them."""
    return polygons(join(_strokes(img, markers, scale), markers, scale), scale)


class Seen:
    """What every picture of this map took for a wall.

    A real wall is at the same place of the map in all of them. Monsters' effects, snow, fire and the
    text of an item are somewhere else each time, so a line counts once enough pictures agree on it.
    Pictures taken from one spot share one vote: what is on the screen stays put in them as well.
    """
    KEEP = 10

    def __init__(self):
        self.views = []                   # [{"line": [[x, y]], "markers", "size"}], in each picture's own pixels

    def add(self, found):
        w, h = int(found["width"]), int(found["height"])
        m = np.zeros((h, w), np.uint8)
        for p in found["outline"]:
            cv2.polylines(m, [np.array(p, np.int32)], True, 1, 3)
        y, x = np.nonzero(_thin(cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))))
        self.views.append({"line": np.stack((x, y), 1).tolist(), "markers": [m for m in found["markers"] if m["type"] != "player"],
                           "size": (w, h)})
        self.views = self.views[-2 * self.KEEP:]

    def save(self, path, seed):
        """Live stops when nobody looks and the server restarts: the map's pictures must outlast both."""
        if seed:
            new = path.with_suffix(".new")
            new.write_text(json.dumps({"seed": seed, "views": self.views}, default=float))
            new.replace(path)

    def load(self, path, seed):
        try:
            old = json.loads(path.read_text())
        except (OSError, ValueError):
            return
        if seed and old.get("seed") == seed:
            self.views = old["views"]

    def agree(self, layout):
        """The walls as polygons on `layout`, or None when they are what it has already."""
        at = [(v, layout.shift(v["markers"])) for v in self.views]
        at = [(v, d) for v, d in at if d is not None]
        def spots():                      # per picture, the pictures taken from the same spot
            return [[j for j, (_, e) in enumerate(at) if np.hypot(*(e - d)) < 40] for _, d in at]
        while len(at) > self.KEEP:        # the oldest one from the most crowded spot goes
            at.pop(max(spots(), key=len)[0])
        self.views = [v for v, _ in at]
        share = [1 / len(s) for s in spots()]
        if sum(share) < 2.5:              # seen from too few places to tell what is wrong
            return None
        pad = 40
        w, h = int(layout.w) + 2 * pad, int(layout.h) + 2 * pad
        near = np.ones((11, 11), np.uint8)
        lines, votes, seen = [], np.zeros((h, w), np.float32), np.zeros((h, w), np.float32)
        for (v, (dx, dy)), one in zip(at, share):
            m = np.zeros((h, w), np.uint8)
            q = np.array(v["line"], int).reshape(-1, 2) + (round(float(dx)) + pad, round(float(dy)) + pad)
            q = q[(q[:, 0] >= 0) & (q[:, 1] >= 0) & (q[:, 0] < w) & (q[:, 1] < h)]
            m[q[:, 1], q[:, 0]] = 1
            lines.append(m)
            votes += one * cv2.dilate(m, near)
            x0, y0 = int(dx) + pad, int(dy) + pad
            seen[max(0, y0):max(0, y0 + v["size"][1]), max(0, x0):max(0, x0 + v["size"][0])] += one
        real = (votes >= 1.6) & (votes >= 0.4 * seen)
        # The picture that shows most of it is drawn; the others only fill in what it lacks.
        lines = sorted((m * real for m in lines), key=lambda m: -int(m.sum()))
        out = lines[0].astype(np.uint8)
        for m in lines[1:]:
            more = m.astype(np.uint8)
            more[cv2.dilate(out, np.ones((15, 15), np.uint8)) > 0] = 0
            out |= cv2.dilate(_long(more, 12 * layout.scale), np.ones((17, 17), np.uint8)) & m.astype(np.uint8)
        out = _thin(cv2.morphologyEx(out * 255, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8)))
        out = _long(out, 22 * layout.scale)
        spots = [{"x": m["x"] + pad, "y": m["y"] + pad} for m in layout.markers]
        out = join(out, spots, layout.scale)
        had = np.zeros((h, w), np.uint8)
        for p in layout.outline:
            cv2.polylines(had, [np.round(np.array(p, float) + pad).astype(np.int32)], True, 1, 1)
        wide = np.ones((13, 13), np.uint8)
        if _long(out * (cv2.dilate(had, wide) == 0), 24 * layout.scale).any() or _long(had * (cv2.dilate(out, wide) == 0), 24 * layout.scale).any():
            return [[[x - pad, y - pad] for x, y in p] for p in polygons(out, layout.scale)]
        return None


def _long(line, least):
    """`line` without its pieces smaller than `least` either way."""
    n, lab, box, _ = cv2.connectedComponentsWithStats(line.astype(np.uint8))
    ok = np.maximum(box[:, 2], box[:, 3]) >= least
    ok[0] = False
    return ok[lab].astype(np.uint8)


def polygons(line, scale):
    found, _ = cv2.findContours(cv2.dilate(line * 255, np.ones((3, 3), np.uint8)), cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    return [[[int(p[0][0]), int(p[0][1])] for p in cv2.approxPolyDP(c, 1.2, True)]
            for c in found if cv2.arcLength(c, True) >= 44 * scale]


def _strokes(img, markers, scale):
    """The lines, one pixel wide (0/1)."""
    b, g, r = (c.astype(np.int16) for c in cv2.split(img))
    k = int(round(11 * scale)) | 1
    disc = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    light = cv2.morphologyEx(img[:, :, 0], cv2.MORPH_TOPHAT, disc)                 # brighter than beside it
    bluer = cv2.morphologyEx(np.clip(b - r + 128, 0, 255).astype(np.uint8), cv2.MORPH_TOPHAT, disc)
    tint = (bluer >= 36) & (light >= 32) & (b - r >= -34) & (b - g >= 2) & (b >= 90)      # on red or yellow ground
    blue = (b - g >= 6) & (b >= 95) & (g >= r - 18) & (b - r >= 6) | tint
    weak = (blue & (light >= 16) & (bluer >= 8)).astype(np.uint8) * 255
    strong = blue & (light >= 32) & (bluer >= 14) & (b >= 120) & (b - r >= 12) | tint & (bluer >= 44) & (b >= 110)
    for m in markers:                     # icons are blue as well
        cv2.circle(weak, (int(m["x"]), int(m["y"])), int(15 * scale), 0, -1)
    weak = cv2.morphologyEx(weak, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    n, lab, box, _ = cv2.connectedComponentsWithStats(weak)
    x, y, w, h, area = box.T
    line = _thin(weak)
    length = np.maximum(1, np.bincount(lab[line > 0], minlength=n))
    ok = (np.maximum(w, h) >= 22 * scale) & (area <= 6.5 * scale * length) & (np.bincount(lab[strong], minlength=n) >= 0.3 * area)
    H, W = img.shape[:2]
    if abs(W / H - 16 / 9) < 0.02:        # a picture of the whole game: its texts, buttons and globes
        u = H / 1440
        ok &= ~((x >= 1690 * u) & (y >= 200 * u) & (y <= 1200 * u) & (h <= 20 * u))
        ok &= ~((y >= 1240 * u) & ((x < 700 * u) | (x > 1690 * u)))
        ok &= ~((x < 720 * u) & (y < 170 * u) & (w < 80 * u) & (h < 80 * u))
        ok &= ~((x < 330 * u) & (y > 1020 * u))
        ok &= ~((x > 1680 * u) & (y > 1205 * u))
    ok[0] = False
    return line * ok[lab]


def _thin(mask):
    """Zhang-Suen thinning: the middle line of every stroke."""
    p = np.pad((mask > 0).astype(np.uint8), 1)
    while True:
        gone = 0
        for step in (0, 1):
            y, x = np.nonzero(p)
            n = [p[y - 1, x], p[y - 1, x + 1], p[y, x + 1], p[y + 1, x + 1], p[y + 1, x], p[y + 1, x - 1], p[y, x - 1], p[y - 1, x - 1]]
            count = sum(q.astype(int) for q in n)
            turns = sum(((n[i] == 0) & (n[(i + 1) % 8] == 1)).astype(int) for i in range(8))
            side = (n[0] * n[2] * n[4] == 0) & (n[2] * n[4] * n[6] == 0) if step == 0 else (n[0] * n[2] * n[6] == 0) & (n[0] * n[4] * n[6] == 0)
            drop = (count >= 2) & (count <= 6) & (turns == 1) & side
            p[y[drop], x[drop]] = 0
            gone += int(drop.sum())
        if not gone:
            return p[1:-1, 1:-1]


def _ends(line, scale):
    """[(x, y, dx, dy)]: loose ends and the direction each line was heading. Short spurs are left out."""
    p = np.pad(line, 1)
    y, x = np.nonzero(p)
    near = [(a, b) for a in (-1, 0, 1) for b in (-1, 0, 1) if a or b]
    count = sum(p[y + a, x + b].astype(int) for a, b in near)
    out, far = [], int(16 * scale)
    for ex, ey in zip(x[count == 1].tolist(), y[count == 1].tolist()):
        at, path, seen = (ex, ey), [(ex, ey)], {(ex, ey)}
        while len(path) < far:
            on = [(at[0] + b, at[1] + a) for a, b in near if p[at[1] + a, at[0] + b] and (at[0] + b, at[1] + a) not in seen]
            if not on or any(abs(u[0] - v[0]) + abs(u[1] - v[1]) > 1 for u in on for v in on):
                break                     # its other end, or a junction
            on.sort(key=lambda q: abs(q[0] - at[0]) + abs(q[1] - at[1]))
            seen.update(on)
            at = on[0]
            path.append(at)
        if len(path) >= 0.7 * far:
            d = np.array((ex - at[0], ey - at[1]), float)
            out.append((ex - 1, ey - 1, *(d / np.hypot(*d))))
    return out


def join(line, markers, scale):
    """`line` with its loose ends connected to the ends they belong to."""
    ends, pairs = _ends(line, scale), []
    icons = np.array([(m["x"], m["y"]) for m in markers], float).reshape(-1, 2)
    for i, a in enumerate(ends):
        for j, b in enumerate(ends[:i]):
            v = np.array((b[0] - a[0], b[1] - a[1]), float)
            gap = np.hypot(*v)
            if gap > 90 * scale:
                continue
            u = v / (gap or 1)
            facing = min(u @ a[2:], -u @ np.array(b[2:]))      # 1: the two point straight at each other
            icon = len(icons) and np.hypot(*(icons - np.array(a[:2]) - v / 2).T).min() < 14 * scale
            if gap <= 12 * scale or gap <= 48 * scale and (icon or facing > 0) or facing > 0.8:
                pairs.append((gap * (1.6 - facing), i, j))
    out, used = line.copy(), set()
    for _, i, j in sorted(pairs):
        if i not in used and j not in used:
            used |= {i, j}
            cv2.line(out, tuple(map(int, ends[i][:2])), tuple(map(int, ends[j][:2])), 1, 1)
    return out
