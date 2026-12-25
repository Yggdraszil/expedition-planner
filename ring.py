"""The blast radius of an explosive, measured from the green circle the game draws on the ground."""
import cv2
import numpy as np

# The game's camera, fitted so that the circle is round, and equally big wherever it is drawn, in 13
# pictures of 5 maps: UNIT screen pixels at the middle of a 2560x1440 picture are one overlay map pixel.
UNIT, SLOPE, DEPTH = 11.6, 0.75, 0.00275
SMALL, LARGE = 34, 110          # radii worth believing; without modifiers it is 40


def _ground(p):
    """Points on the screen as upright overlay map pixels from the middle of the picture."""
    v = (720 - p[:, 1]) / (UNIT * SLOPE)
    y = v / (1 - DEPTH * v)
    return np.c_[(p[:, 0] - 1280) / UNIT * (1 + DEPTH * y), y]


def _circles(a, b, c):
    """Centres and radii of the circles through three points each."""
    d = 2 * (a[:, 0] * (b[:, 1] - c[:, 1]) + b[:, 0] * (c[:, 1] - a[:, 1]) + c[:, 0] * (a[:, 1] - b[:, 1]))
    d[np.abs(d) < 1e-6] = np.nan
    A, B, C = (a ** 2).sum(1), (b ** 2).sum(1), (c ** 2).sum(1)
    x = (A * (b[:, 1] - c[:, 1]) + B * (c[:, 1] - a[:, 1]) + C * (a[:, 1] - b[:, 1])) / d
    y = (A * (c[:, 0] - b[:, 0]) + B * (a[:, 0] - c[:, 0]) + C * (b[:, 0] - a[:, 0])) / d
    return np.c_[x, y], np.hypot(a[:, 0] - x, a[:, 1] - y)


def measure(img):
    """Blast radius in upright pixels of the overlay map, or None when no clear circle is on screen."""
    if img.shape[:2] != (1440, 2560):
        return None
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (42, 90, 90), (82, 255, 255))
    m[1210:] = 0; m[:380, 2150:] = 0; m[:120, :720] = 0; m[960:, 1640:] = 0      # the game's own panels
    fat = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((13, 13), np.uint8))       # the beam in the middle
    m &= ~cv2.dilate(fat, np.ones((25, 25), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(cv2.dilate(m, np.ones((3, 3), np.uint8)))
    long = np.maximum(st[:, 2], st[:, 3]) >= 40
    long[0] = False
    ys, xs = np.nonzero(long[lab] & (m > 0))
    if len(xs) < 400:
        return None
    rng = np.random.default_rng(1)
    p = _ground(np.c_[xs, ys].astype(float)[rng.choice(len(xs), min(len(xs), 1500), replace=False)])
    c, r = _circles(*(p[rng.integers(0, len(p), 1500)] for _ in range(3)))
    ok = (r > SMALL) & (r < LARGE)
    if not ok.any():
        return None
    c, r = c[ok], r[ok]
    hits = np.array([(np.abs(np.hypot(p[:, 0] - x, p[:, 1] - y) - q) < 0.6).sum() for (x, y), q in zip(c, r)])
    i = hits.argmax()
    on = p[np.abs(np.hypot(p[:, 0] - c[i, 0], p[:, 1] - c[i, 1]) - r[i]) < 0.8]
    fit = np.linalg.lstsq(np.c_[on, np.ones(len(on))], (on ** 2).sum(1), rcond=None)[0]
    mid = fit[:2] / 2
    size = float(np.sqrt(fit[2] + mid @ mid))
    # Enough of the way round, and most of the green on it: otherwise it is something else that glows.
    turn = np.degrees(np.arctan2(on[:, 1] - mid[1], on[:, 0] - mid[0])) // 15
    if len(np.unique(turn)) < 13 or len(on) < 0.45 * len(p) or not SMALL < size < LARGE:
        return None
    return round(size, 1)
