"""Find the dotted line the game draws between explosives, and measure it.

The dots are evenly spaced, so their spacing in pixels gives the scale of a screenshot and the
number of dots is a reach that does not depend on that scale.

The map is drawn tilted: what looks one pixel up is TILT pixels long. Measured upright, a line pulled
out to full length is the same in every direction: 152 px on a map without placement range.
"""
import sys

import cv2
import numpy as np


TILT = 1.25


def _dots(img):
    """Centres of the small blue-grey discs."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (96, 60, 85), (108, 150, 215))
    n, _, stats, cents = cv2.connectedComponentsWithStats(mask)
    out = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if 4 <= w <= 12 and 4 <= h <= 12 and abs(w - h) <= 3 and area >= 0.5 * w * h:
            out.append((float(cents[i][0]), float(cents[i][1])))
    return out


def measure(img):
    """Longest chain of evenly spaced dots: {"spacing": px, "dots": n, "points": [...]}, or None."""
    pts = _dots(img)
    best = []
    for i, a in enumerate(pts):
        for j, b in enumerate(pts):
            if i == j:
                continue
            step = (b[0] - a[0], b[1] - a[1])
            d = float(np.hypot(*step))
            if not 10 <= d <= 40:
                continue
            chain, cur = [a, b], b
            while True:
                # The line may bend a little around walls, so follow the last step.
                want = (cur[0] + step[0], cur[1] + step[1])
                near = [p for p in pts if p not in chain and np.hypot(p[0] - want[0], p[1] - want[1]) <= 0.3 * d]
                if not near:
                    break
                nxt = min(near, key=lambda p: np.hypot(p[0] - want[0], p[1] - want[1]))
                step = (nxt[0] - cur[0], nxt[1] - cur[1])
                chain.append(nxt)
                cur = nxt
            if len(chain) > len(best):
                best = chain
    if len(best) < 4:
        return None
    gaps = [float(np.hypot(q[0] - p[0], q[1] - p[1])) for p, q in zip(best, best[1:])]
    upright = sum(float(np.hypot(q[0] - p[0], TILT * (q[1] - p[1]))) for p, q in zip(best, best[1:]))
    # From explosive to explosive: one more gap at each end than there are between the dots.
    return {"length": round(upright * (len(best) + 1) / (len(best) - 1), 1), "spacing": round(float(np.median(gaps)), 1), "dots": len(best), "points": [[round(x), round(y)] for x, y in best]}


if __name__ == "__main__":
    print(measure(cv2.imread(sys.argv[1])))
