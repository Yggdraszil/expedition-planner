"""Cut icon templates out of a reference screenshot.

Each icon type lists the approximate centres of its instances in the sample.
Instances are aligned to the first one, the template is their per-pixel median,
and the alpha channel marks the pixels that stay the same across instances
(the icon itself, as opposed to the terrain showing through around it).

Run from the project root:  uv run python tools/build_templates.py
"""
import json
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
HALF = 16  # templates are 32x32 at the reference scale

SEEDS = {
    "remnant": [(795, 292), (912, 254), (1071, 244), (1326, 305), (617, 440),
                (657, 639), (1027, 588), (1101, 738)],
    "flag": [(885, 278), (1273, 420), (1231, 601), (879, 639)],
    "chest_gold": [(199, 702), (770, 665), (978, 527)],
    "chest_ring": [(255, 527)],
    "chest": [(265, 628), (622, 581), (908, 435), (770, 755), (484, 782), (1194, 682)],
    "chest_unknown": [(541, 682), (289, 773), (427, 811), (1057, 607)],
    "chest_red": [(975, 96), (1343, 279), (1457, 387), (850, 535), (1068, 634)],
    "chest_star": [(1113, 225), (437, 783)],
    "orb": [(567, 741)],
    "player": [(647, 718)],
    "detonator": [(383, 688)],  # plunger box left of the "Checkpoint" label; the label covers its right side
}
SINGLE_RADIUS = {"chest_ring": 12, "orb": 11, "player": 6, "detonator": 9}


def crop(img, x, y, half=HALF):
    return img[y - half:y + half, x - half:x + half]


def align(img, ref, x, y):
    """Shift (x, y) by up to 8 px so the crop lines up with ref's centre."""
    core = ref[5:-5, 5:-5]
    pad = 8
    area = img[y - HALF - pad + 5:y + HALF + pad - 5, x - HALF - pad + 5:x + HALF + pad - 5]
    res = cv2.matchTemplate(area, core, cv2.TM_CCOEFF_NORMED)
    _, _, _, loc = cv2.minMaxLoc(res)
    return x + loc[0] - pad, y + loc[1] - pad


def build(img, name, seeds):
    x0, y0 = seeds[0]
    ref = crop(img, x0, y0)
    crops = [ref] + [crop(img, *align(img, ref, x, y)) for x, y in seeds[1:]]
    stack = np.stack(crops).astype(np.float32)
    disc = np.zeros((2 * HALF, 2 * HALF), np.uint8)
    cv2.circle(disc, (HALF, HALF), SINGLE_RADIUS.get(name, 13), 255, -1)
    mask = disc
    if len(crops) >= 3:
        spread = stack.std(axis=0).max(axis=2)
        stable = ((spread < 22).astype(np.uint8) * 255) & disc
        stable = cv2.morphologyEx(stable, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        stable = cv2.morphologyEx(stable, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        n, labels, stats, _ = cv2.connectedComponentsWithStats(stable)
        if n > 1:
            biggest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
            blob = (labels == biggest).astype(np.uint8) * 255
            if int((blob > 0).sum()) >= 150:
                mask = blob
    # Use the sharpest real instance (closest to the median), not the blurry median.
    median = np.median(stack, axis=0)
    sel = mask > 0
    best = min(range(len(crops)), key=lambda i: float(np.abs(stack[i] - median)[sel].mean()))
    tmpl = crops[best]
    return np.dstack([tmpl, mask]), int((mask > 0).sum())


def main():
    img = cv2.imread(str(ROOT / "samples" / "map1.png"))
    out = ROOT / "templates"
    out.mkdir(exist_ok=True)
    for name, seeds in SEEDS.items():
        rgba, n = build(img, name, seeds)
        cv2.imwrite(str(out / f"{name}.png"), rgba)
        print(f"{name:14s} {len(seeds)} instances, {n} mask px")
    (out / "meta.json").write_text(json.dumps({"reference_height": img.shape[0]}))


if __name__ == "__main__":
    main()
