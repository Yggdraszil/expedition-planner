"""Is the whole overlay map in the picture?

The map's wall lines are thin and pale blue. Where one runs into the edge of the screen, the list
of map modifiers or the bar at the bottom, the map goes on out of sight there.
"""
import cv2
import numpy as np

PANEL = (1896, 255, 985)       # the modifier list: its left edge, top and bottom (2560x1440 picture)
LO, HI = (95, 25, 125), (145, 170, 255)
LONG = 45                      # shorter strokes are twigs, stones and icons
BUFFS = (720, 170)             # icons in the top left corner


def _covered(h, w):
    """{side: mask} of everything that hides the map or ends the picture."""
    def mask(*boxes):
        m = np.zeros((h, w), np.uint8)
        for x0, y0, x1, y1 in boxes:
            m[y0:y1, x0:x1] = 255
        return m
    return {"top": mask((0, 0, w, 3)), "left": mask((0, 0, 3, h)),
            "right": mask((w - 3, 0, w, h), (PANEL[0], PANEL[1], w, PANEL[2])),
            "bottom": mask((0, 1240, 700, h), (0, 1020, 330, h), (1690, 1215, 1815, h), (1815, 1240, w, h),
                           (2090, 1130, w, h), (0, 1408, w, h))}


def _strokes(img):
    line = cv2.inRange(cv2.cvtColor(img, cv2.COLOR_BGR2HSV), LO, HI)
    blue = img[:, :, 0]
    line[blue.astype(np.int16) - cv2.blur(blue, (25, 25)) < 18] = 0      # must stand out from the ground beside it
    line = cv2.morphologyEx(line, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    fat = cv2.morphologyEx(line, cv2.MORPH_OPEN, np.ones((10, 10), np.uint8))
    return line & ~cv2.dilate(fat, np.ones((9, 9), np.uint8))


def cut(img):
    """[(side, x, y)]: where the map's walls run out of sight. Empty when all of it can be seen."""
    covers = _covered(*img.shape[:2])
    lines = _strokes(img)
    for m in covers.values():
        lines[m > 0] = 0
    lines[:BUFFS[1], :BUFFS[0]] = 0
    _, lab, box, _ = cv2.connectedComponentsWithStats(lines)
    out = []
    for side, m in covers.items():
        ys, xs = np.nonzero((cv2.dilate(m, np.ones((9, 9), np.uint8)) > 0) & (lab > 0))
        ids = lab[ys, xs]
        for i in np.unique(ids):
            x, _, w, h, area = box[i]
            size = max(w, h)
            if size < LONG or area > 7 * size:
                continue
            if side == "right" and x >= PANEL[0] and size < 150:         # the texts above and below the list
                continue
            out.append((side, int(xs[ids == i].mean()), int(ys[ids == i].mean())))
    return out
