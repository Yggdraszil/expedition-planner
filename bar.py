"""Read the rune bars that float over remnants in the world view.

A bar is a row of round slots closed by a page icon on the right. Before a reroll it shows one or
two filled slots (the remnant's fixed runes). Picking a reward from the book fills it too, and so
does a reroll; the difference is the Liquid Verisium icon above the bar, which is gone after a
reroll (a remnant can be rerolled once). A gold crown marks the slots that carry on. Sizes below are for a 1440 px tall picture; others are scaled to it.
"""
import json
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent
HEIGHT = 1440
PITCH, TO_LAST, MAX_SLOTS = 75.0, 81, 12   # slot to slot, page icon to last slot
END = cv2.imread(str(ROOT / "templates" / "bar" / "end.png"), cv2.IMREAD_GRAYSCALE)
RING = cv2.imread(str(ROOT / "templates" / "bar" / "ring.png"), cv2.IMREAD_GRAYSCALE)
LIQUID = cv2.imread(str(ROOT / "templates" / "bar" / "liquid.png"), cv2.IMREAD_GRAYSCALE)
INFO = cv2.imread(str(ROOT / "templates" / "bar" / "info.png"), cv2.IMREAD_GRAYSCALE)
_runes = np.load(ROOT / "templates" / "bar" / "runes.npz")
RUNES = [(str(n), v) for n, v in zip(_runes["names"], _runes["glyphs"])]   # 37 px, from 1080p video
NEVER = {(r["qty"], r["item"], r["runes"]) for r in json.loads((ROOT / "data" / "never_offered.json").read_text())["recipes"]}

_yy, _xx = np.mgrid[-30:31, -30:31]
_r = np.hypot(_xx, _yy)
ANNULUS = ((_r >= 21) & (_r <= 30)).astype(np.uint8) * 255


def _slot(gray, x, y):
    """(score, x, y) of the slot ring nearest to x, y."""
    a = gray[y - 36:y + 37, x - 36:x + 37]
    if a.shape != (73, 73):
        return 0.0, x, y
    m = cv2.matchTemplate(a, RING, cv2.TM_CCOEFF_NORMED, mask=ANNULUS)
    m[~np.isfinite(m)] = 0
    _, s, _, (dx, dy) = cv2.minMaxLoc(m)
    return s, x + dx - 6, y + dy - 6


def _rune(img, x, y):
    """Name of the rune in the slot, "" for an empty slot, None when it cannot be told."""
    p = cv2.resize(img[y - 25:y + 25, x - 25:x + 25], (37, 37), interpolation=cv2.INTER_AREA)
    v = cv2.GaussianBlur(p.max(axis=2).astype(np.float32), (3, 3), 0)
    yy, xx = np.mgrid[-18:19, -18:19]
    inner = v[xx ** 2 + yy ** 2 <= 15 ** 2]
    if np.percentile(inner, 90) < 120 or inner.std() < 30:
        return ""
    scored = {}
    for name, t in RUNES:
        s = float(cv2.matchTemplate(v, t[3:-3, 3:-3], cv2.TM_CCOEFF_NORMED).max())
        scored[name] = max(s, scored.get(name, 0))
    top = sorted(scored.items(), key=lambda t: -t[1])[:2]
    return top[0][0] if top[0][1] >= 0.72 and top[0][1] - top[1][1] >= 0.06 else None


def _best(gray, tmpl, x0, x1, y0, y1):
    """Best match of a template whose middle lies in that box; None when the box leaves the picture."""
    h, w = tmpl.shape
    a = gray[max(0, y0 - h // 2):y1 + h // 2 + 1, max(0, x0 - w // 2):x1 + w // 2 + 1]
    return float(cv2.matchTemplate(a, tmpl, cv2.TM_CCOEFF_NORMED).max()) if a.shape[0] >= h and a.shape[1] >= w else None


def _liquid(gray, slots):
    """Is the Liquid Verisium icon above this bar? None when that cannot be told."""
    x, y = int(round((slots[0][0] + slots[-1][0]) / 2)), int(slots[0][1])
    if y < 112:                                   # the icon would be off the top of the screen
        return None
    # Slots hidden on the left put the true middle further left.
    if (_best(gray, LIQUID, x - 230, x + 40, y - 80, y - 64) or 0) > 0.6:
        return True
    first = int(slots[0][0]) - 81                 # only a bar seen to its left end can be missing it
    whole = _best(gray, INFO, first - 10, first + 10, y - 6, y + 6)
    return False if whole is not None and whole > 0.6 else None


def read(img, threshold=0.85):
    """-> [{"x", "y": middle of the bar, "runes": [name | "" | None], "crowned": [slots], "liquid": True | False | None}]"""
    k = img.shape[0] / HEIGHT
    if k != 1:
        img = cv2.resize(img, None, fx=1 / k, fy=1 / k, interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    found = cv2.matchTemplate(gray[:1180], END, cv2.TM_CCOEFF_NORMED)
    out = []
    while len(out) < 8:
        _, s, _, (x, y) = cv2.minMaxLoc(found)
        if s < threshold:
            break
        found[max(0, y - 25):y + 25, max(0, x - 25):x + 25] = 0
        ex, cy = x + END.shape[1] // 2, y + END.shape[0] // 2
        slots, at, sy = [], ex - TO_LAST, cy
        while len(slots) < MAX_SLOTS:
            score, sx, sy2 = _slot(gray, int(round(at)), int(sy))
            if score < 0.5:
                break
            slots.append((sx, sy2))
            at, sy = sx - PITCH, sy2
        if len(slots) < 2:
            continue
        slots.reverse()
        crowned = []
        for i, (sx, sy) in enumerate(slots):
            top = cv2.cvtColor(img[max(sy - 38, 0):sy - 28, sx - 22:sx + 23], cv2.COLOR_BGR2HSV) if sy > 30 else None
            if top is not None and top.size:
                gold = (top[:, :, 0] >= 15) & (top[:, :, 0] <= 35) & (top[:, :, 1] > 90) & (top[:, :, 2] > 130)
                if gold.mean() > 0.18:
                    crowned.append(i)
        out.append({"x": (slots[0][0] + slots[-1][0]) / 2 * k, "y": cy * k, "end": (ex * k, cy * k),
                    "runes": [_rune(img, sx, sy) for sx, sy in slots], "crowned": crowned, "liquid": _liquid(gray, slots), "score": round(s, 2)})
    return out


def rewards(runes, recipes):
    """What the book of a remnant with this bar offers: [{qty, item, runes}], longest first.

    A recipe fits when it is no longer than the bar and has the bar's runes in their slots. A full
    bar is one finished recipe. None when the bar could not be read well enough to say.
    """
    if any(r is None for r in runes) or not any(runes):
        return None
    if all(runes):
        full = [r for r in recipes if [x.lower() for x in r["runes"]] == [x.lower() for x in runes]]
        return full or None
    fits = [r for r in recipes if len(r["runes"]) <= len(runes)
            and all(i < len(r["runes"]) and r["runes"][i].lower() == x.lower() for i, x in enumerate(runes) if x)
            and (r["qty"], r["item"], len(r["runes"])) not in NEVER]
    return sorted(fits, key=lambda r: -len(r["runes"])) or None
