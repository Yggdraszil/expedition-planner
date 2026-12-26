"""Find map icons and the map outline in a Path of Exile 2 overlay-map screenshot."""
import json
from pathlib import Path

import cv2
import numpy as np

import walls

ROOT = Path(__file__).resolve().parent
TEMPLATE_DIR = ROOT / "templates"

# Minimum match score per icon type. One-instance templates get a stricter bar.
THRESHOLDS = {"orb": 0.80, "player": 0.85, "chest_ring": 0.80, "detonator": 0.60}
DEFAULT_THRESHOLD = 0.72
SCALES = (0.67, 0.75, 0.85, 1.0, 1.15, 1.33, 1.5)
SCALE_PROBES = ("remnant", "chest", "chest_red")


def load_templates():
    out = {}
    for f in sorted(TEMPLATE_DIR.glob("*.png")):
        rgba = cv2.imread(str(f), cv2.IMREAD_UNCHANGED)
        out[f.stem] = (rgba[:, :, :3].copy(), rgba[:, :, 3].copy())
    return out


TEMPLATES = load_templates()
# The detonator's box and the yellow X that belongs to it, for when a label covers the plunger.
START = {k: cv2.imread(str(TEMPLATE_DIR / "start" / f"{k}.png"), cv2.IMREAD_UNCHANGED) for k in ("both", "box", "x")}
REFERENCE_HEIGHT = json.loads((TEMPLATE_DIR / "meta.json").read_text())["reference_height"]


class Matcher:
    """Masked, normalised template matching: the scores of cv2.matchTemplate(TM_CCOEFF_NORMED)
    with a mask. OpenCV transforms the whole picture again for every template, which is most of
    the time a detection takes; here a picture is transformed once and shared by all of them."""

    def __init__(self, img):
        self.h, self.w = img.shape[:2]
        pad = max(max(t.shape[:2]) for t, _ in TEMPLATES.values())
        self.size = cv2.getOptimalDFTSize(self.h + pad), cv2.getOptimalDFTSize((self.w + pad + 1) // 2) * 2
        # The score ignores a constant offset; centring keeps the sums small enough for float32.
        planes = [c.astype(np.float32) - 128 for c in cv2.split(img)]
        self.planes = [self._forward(c) for c in planes]
        self.square = self._forward(sum(c * c for c in planes))
        self.local = {}

    def _forward(self, a):
        out = np.zeros(self.size, np.float32)
        out[:a.shape[0], :a.shape[1]] = a
        return cv2.dft(out, nonzeroRows=a.shape[0])

    def _back(self, spectrum, h, w):
        return cv2.dft(spectrum, flags=cv2.DFT_INVERSE | cv2.DFT_SCALE | cv2.DFT_REAL_OUTPUT,
                       nonzeroRows=self.h - h + 1)[:self.h - h + 1, :self.w - w + 1]

    def _spread(self, m):
        """Summed squared deviation of the picture under the mask, at every position."""
        key = m.shape, m.tobytes()
        if key not in self.local:
            h, w = m.shape
            fm = self._forward(m)
            var = self._back(cv2.mulSpectrums(self.square, fm, 0, conjB=True), h, w).copy()
            for c in self.planes:
                mean = self._back(cv2.mulSpectrums(c, fm, 0, conjB=True), h, w)
                var -= mean * mean / m.sum()
            self.local[key] = var
        return self.local[key]

    def match(self, name):
        tmpl, mask = TEMPLATES[name]
        m = (mask > 0).astype(np.float32)
        h, w = m.shape
        total, energy = None, 0.0
        for i, c in enumerate(self.planes):
            t = tmpl[:, :, i].astype(np.float32)
            t = (t - (t * m).sum() / m.sum()) * m
            energy += float((t * t).sum())
            part = cv2.mulSpectrums(c, self._forward(t), 0, conjB=True)
            total = part if total is None else total + part
        var = self._spread(m)
        flat = var < m.sum()      # an even patch has no icon, and its score would be rounding noise
        res = self._back(total, h, w) / np.sqrt(np.where(flat, 1, var) * energy)
        res[flat] = 0
        return res


def peaks(res, threshold, radius=10):
    """Local maxima of res above threshold, as (x, y, score)."""
    k = 2 * radius + 1
    dil = cv2.dilate(res, np.ones((k, k), np.uint8))
    ys, xs = np.where((res >= threshold) & (res >= dil))
    return [(int(x), int(y), float(res[y, x])) for x, y in zip(xs, ys)]


def pick_scale(img):
    """Icon size relative to the reference screenshot: the scale whose best matches score highest."""
    guess = img.shape[0] / REFERENCE_HEIGHT
    candidates = sorted({1.0, *SCALES, round(guess, 2)})
    best, best_score = 1.0, -1.0
    for s in candidates:
        scaled = img if s == 1.0 else cv2.resize(img, None, fx=1 / s, fy=1 / s, interpolation=cv2.INTER_AREA)
        if min(scaled.shape[:2]) < 64:
            continue
        score, matcher = 0.0, Matcher(scaled)
        for name in SCALE_PROBES:
            score += float(np.partition(matcher.match(name), -3, axis=None)[-3:].mean())
        if score > best_score:
            best, best_score = s, score
    return best


def find_markers(img, scale):
    scaled = img if scale == 1.0 else cv2.resize(img, None, fx=1 / scale, fy=1 / scale, interpolation=cv2.INTER_AREA)
    found, matcher = [], Matcher(scaled)
    for name, (tmpl, _) in TEMPLATES.items():
        if name == "detonator":
            continue  # found separately, see find_detonator
        h, w = tmpl.shape[:2]
        for x, y, score in peaks(matcher.match(name), THRESHOLDS.get(name, DEFAULT_THRESHOLD)):
            found.append({"type": name, "x": (x + w / 2) * scale, "y": (y + h / 2) * scale, "score": round(score, 3)})
    # One icon per spot: keep the best-scoring type where several templates fire.
    found.sort(key=lambda m: -m["score"])
    kept = []
    for m in found:
        if all((m["x"] - k["x"]) ** 2 + (m["y"] - k["y"]) ** 2 > (14 * scale) ** 2 for k in kept):
            kept.append(m)
    for m in kept:
        m["x"], m["y"] = round(m["x"], 1), round(m["y"], 1)
    return kept


def find_detonator(img, scale):
    """The detonator's map icon, or None. There is one per map.

    The Checkpoint label sits on top of the icon, in a different place on every map, so the
    template is only the plunger handle, which the label never covers. That is a thin shape, so
    it is tried at a few sizes around the map's scale, and a match only counts with the yellow
    spark under the handle.
    """
    best = None
    for s in (scale * f for f in (0.92, 0.96, 1.0, 1.04, 1.08)):
        scaled = cv2.resize(img, None, fx=1 / s, fy=1 / s, interpolation=cv2.INTER_AREA if s > 1 else cv2.INTER_CUBIC)
        if min(scaled.shape[:2]) < 64:
            continue
        hsv = cv2.cvtColor(scaled, cv2.COLOR_BGR2HSV)
        for x, y, score in peaks(Matcher(scaled).match("detonator"), THRESHOLDS["detonator"]):
            box = hsv[y + 15:y + 29, x + 6:x + 26]
            spark = ((box[:, :, 0] >= 18) & (box[:, :, 0] <= 34) & (box[:, :, 1] > 110) & (box[:, :, 2] > 170)).sum()
            if spark >= 4 and (best is None or score > best["score"]):
                best = {"type": "detonator", "x": round((x + 16) * s, 1), "y": round((y + 17) * s, 1), "score": round(score, 3)}
    return best or find_box(img, scale)


def find_box(img, scale):
    """The detonator by its box and yellow X: the Checkpoint label can cover the plunger, and next to
    other icons the box is drawn 20 or 40 px above its X. The dotted line starts at the box."""
    pic = img if scale == 1.0 else cv2.resize(img, None, fx=1 / scale, fy=1 / scale, interpolation=cv2.INTER_AREA)

    def scores(part, name):
        t = START[name]
        if part.shape[0] < t.shape[0] or part.shape[1] < t.shape[1]:
            return np.zeros((1, 1), np.float32)
        res = cv2.matchTemplate(part, t[:, :, :3], cv2.TM_CCOEFF_NORMED, mask=t[:, :, 3])
        res[~np.isfinite(res)] = 0
        return res

    def yellow(x, y):
        spot = cv2.cvtColor(pic[max(0, y - 7):y + 8, max(0, x - 7):x + 8], cv2.COLOR_BGR2HSV)
        return cv2.inRange(spot, (14, 70, 110), (34, 255, 255)).mean() / 255

    best = None
    for x, y, s in peaks(scores(pic, "both"), 0.77):
        if (best is None or s > best[2]) and yellow(x + 11, y + 6) > 0.12:
            best = (x + 13, y + 3, s)
    if best is None:
        for x, y, s in peaks(scores(pic, "x"), 0.78, 4):
            x, y = x + 7, y + 7
            if yellow(x, y) < 0.12:
                continue
            for up in (20, 40):               # the box straight above it
                left, top = x - 11 - 2, y - 28 + 20 - up - 2
                if left >= 0 and top >= 0:
                    b = float(scores(pic[top:top + 28, left:left + 28], "box").max())
                    if b >= 0.72 and (best is None or b > best[2]):
                        best = (x, y - up - 2, b)
    return best and {"type": "detonator", "x": round(best[0] * scale, 1), "y": round(best[1] * scale, 1), "score": round(best[2], 3)}


def find_outline(img, markers, scale):
    """The map's border and walls, as simplified polygons around each stroke."""
    return walls.outline(img, markers, scale)


def detect(img, masked=False, scale=None):
    """masked: the picture is a screenshot with the uninteresting parts painted pure black (see
    interesting). The edge of such a patch can pass for an icon, so a match with black right
    around it is dropped; real icons were kept with a wide margin. scale: the icon size, when known."""
    scale = scale or pick_scale(img)
    markers = find_markers(img, scale)
    if masked:
        black = cv2.dilate((img.max(axis=2) == 0).astype(np.uint8), np.ones((3, 3), np.uint8))
        r = int(20 * scale)
        clear = lambda m: black[max(0, int(m["y"]) - r):int(m["y"]) + r, max(0, int(m["x"]) - r):int(m["x"]) + r].mean() < 0.02
        markers = [m for m in markers if clear(m)]
    det = find_detonator(img, scale)
    if det:
        # Nothing else sits on the detonator's icon; a chest or orb matched there is a misread.
        markers = [m for m in markers if (m["x"] - det["x"]) ** 2 + (m["y"] - det["y"]) ** 2 > (14 * scale) ** 2]
        markers.append(det)
    return {
        "width": img.shape[1],
        "height": img.shape[0],
        "scale": scale,
        "markers": markers,
        "outline": find_outline(img, markers, scale),
    }


def interesting(img, slack=0.8):
    """A mask (uint8, 255 = keep) of every place that may hold an icon, wall or outline, or None
    when the picture shows no map. Judged leniently, so it also works on a lossy copy of a
    screenshot, where the small one-off icons (detonator, player) score too low to count.
    """
    scale = pick_scale(img)
    markers = find_markers(img, scale)
    if not any(m["type"] == "remnant" for m in markers):
        return None
    mask = np.zeros(img.shape[:2], np.uint8)
    spots = [(m["x"], m["y"]) for m in markers]
    scaled = img if scale == 1.0 else cv2.resize(img, None, fx=1 / scale, fy=1 / scale, interpolation=cv2.INTER_AREA)
    matcher = Matcher(scaled)
    for name, (tmpl, _) in TEMPLATES.items():
        if name == "detonator":
            continue
        h, w = tmpl.shape[:2]
        hits = peaks(matcher.match(name), THRESHOLDS.get(name, DEFAULT_THRESHOLD) * slack)
        spots += [((x + w / 2) * scale, (y + h / 2) * scale) for x, y, _ in sorted(hits, key=lambda t: -t[2])[:150]]
    for s in (scale * f for f in (0.92, 0.96, 1.0, 1.04, 1.08)):   # as find_detonator, without the colour test
        sc = cv2.resize(img, None, fx=1 / s, fy=1 / s, interpolation=cv2.INTER_AREA if s > 1 else cv2.INTER_CUBIC)
        if min(sc.shape[:2]) < 64:
            continue
        hits = peaks(Matcher(sc).match("detonator"), THRESHOLDS["detonator"] * slack * 0.9)
        spots += [((x + 16) * s, (y + 17) * s) for x, y, _ in sorted(hits, key=lambda t: -t[2])[:60]]
    for x, y in spots:
        cv2.circle(mask, (int(x), int(y)), int(52 * scale), 255, -1)
    # The outline, walls and the dotted placement line are found by colour alone, so keeping every
    # pixel near that colour (a little wider, for what compression did to it) keeps them whole.
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    bluish = cv2.inRange(hsv, (88, 22, 70), (147, 175, 255))
    mask |= cv2.dilate(bluish, np.ones((9, 9), np.uint8))
    return mask


def detect_bytes(data, masked=False):
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("not a readable image")
    return detect(img, masked)


if __name__ == "__main__":
    import sys
    from collections import Counter

    src = sys.argv[1]
    image = cv2.imread(src)
    result = detect(image)
    print("scale", result["scale"], Counter(m["type"] for m in result["markers"]))
    if len(sys.argv) > 2:
        for poly in result["outline"]:
            cv2.polylines(image, [np.array(poly)], True, (0, 255, 0), 1)
        for m in result["markers"]:
            c = (int(m["x"]), int(m["y"]))
            cv2.circle(image, c, 15, (0, 0, 255), 1)
            cv2.putText(image, f'{m["type"]} {m["score"]:.2f}', (c[0] - 30, c[1] - 18),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.38, (255, 255, 255), 1)
        cv2.imwrite(sys.argv[2], image)
