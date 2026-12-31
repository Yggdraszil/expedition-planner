"""Read the Runeshape Combinations book from a game screenshot.

Each reward is a light parchment strip: rune boxes on the left, "3x Reward Name" on the right.
Returns, per strip, the reward text (tesseract), how many runes it shows, which slots have the
gold "carries on" frame and which the blue "shared" frame, and a small glyph image per rune.
Rune names are not read here: the caller looks the reward up in the recipe dictionary, and
glyphs.py learns what each glyph looks like from the rewards that matched.
"""
import re
import subprocess
import sys

import cv2
import numpy as np

GLYPH = 24  # side of a normalised glyph image
LINE_ASPECT = 12.4  # a strip is this many times wider than one of its lines is tall


def _strips(img):
    """Bounding boxes (x, y, w, h) of the reward strips, top to bottom."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    light = cv2.inRange(hsv, (5, 5, 158), (40, 110, 255))
    light = cv2.morphologyEx(light, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (25, 5)))
    light = cv2.morphologyEx(light, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (41, 9)))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(light)
    boxes = []
    for i in range(1, count):
        x, y, w, h, area = stats[i]
        if w > 4.5 * h and h >= 18 and w >= img.shape[1] * 0.12 and area > 0.7 * w * h:
            # Keep only the columns that are light most of the way down: page decoration that
            # touches the strip's end does not stretch it.
            cover = (labels[y:y + h, x:x + w] == i).mean(axis=0) > 0.6
            cols = np.nonzero(cover)[0]
            if len(cols):
                boxes.append((int(x + cols[0]), int(y), int(cols[-1] - cols[0] + 1), int(h)))
    if not boxes:
        return []
    # The book's strips share a left edge, width and height; drop anything else that looked alike.
    # A strip is one line tall, or two when the runes need the whole width (text goes below).
    # The reference comes from the widest boxes only: the strips are the widest light things on the
    # page. A plain median failed on a one-reward book, where the narrower title banner (which
    # passes the test in JPEG copies) was the other half of the vote and moved the left edge.
    widest = max(b[2] for b in boxes)
    ref = [b for b in boxes if b[2] >= 0.8 * widest]
    ws = sorted(b[2] for b in ref)
    w0 = ws[len(ws) // 2]
    xs = sorted(b[0] for b in ref)
    x0 = xs[len(xs) // 2]
    unit = w0 / LINE_ASPECT
    boxes = [b for b in boxes if abs(b[2] - w0) <= 0.08 * w0 and abs(b[0] - x0) <= unit
             and round(b[3] / unit) in (1, 2) and abs(b[3] / unit - round(b[3] / unit)) < 0.3]
    return sorted(boxes, key=lambda b: b[1])


def _ocr_image(gray):
    """The reward text of one strip as a clean black-on-white PNG for an OCR engine, or None."""
    big = cv2.resize(gray, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    # The text is near-black ink; the page's stains and faint blue watermark are much lighter,
    # so a fixed cut-off keeps them out where an automatic one lets them in.
    _, binary = cv2.threshold(big, 105, 255, cv2.THRESH_BINARY)
    # The reward is right-aligned on a mostly empty line, which tesseract reads badly. Cut the
    # line down to the text: walk left from the right edge until a gap wider than a few letters.
    inked = np.nonzero((binary == 0).sum(axis=0) >= 2)[0]
    if len(inked) == 0:
        return None
    gap = int(binary.shape[0] * 1.6)
    left = inked[-1]
    for col in inked[::-1]:
        if left - col > gap:
            break
        left = col
    binary = binary[:, max(left - 4, 0):inked[-1] + 5]
    ok, png = cv2.imencode(".png", cv2.copyMakeBorder(binary, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255))
    return png.tobytes()


def _ocr(gray):
    png = _ocr_image(gray)
    if png is None:
        return ""
    out = subprocess.run(["tesseract", "stdin", "stdout", "--psm", "7", "-l", "eng"],
                         input=png, capture_output=True, timeout=20)
    return out.stdout.decode("utf-8", "replace").strip()


def parse_text(text):
    """"3x Reward Name" -> (3, "Reward Name"); a line without a count is one of that reward."""
    match = re.search(r"(\d+)\s*[xX×]+\s*(\S.*)$", text)
    return (int(match.group(1)) if match else 1), (match.group(2) if match else text).strip()


def _ink(cell):
    """Glyph strokes: whatever differs clearly from the box's own background. Glyphs are dark,
    blue, purple, yellow or white depending on the rune, and the box can be pale or dark."""
    pixels = cell.reshape(-1, 3).astype(np.int32)
    paper = np.median(pixels, axis=0)
    diff = np.abs(cell.astype(np.int32) - paper).sum(axis=2)
    ink = diff > 85
    hsv = cv2.cvtColor(cell, cv2.COLOR_BGR2HSV)
    blue = ink & (hsv[:, :, 0] > 100) & (hsv[:, :, 0] < 135) & (hsv[:, :, 1] > 70)
    return ink, bool(blue.sum() * 2 > ink.sum())


def _glyph(mask):
    ys, xs = np.nonzero(mask)
    if len(xs) < 8:
        return None
    crop = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1].astype(np.uint8) * 255
    side = max(crop.shape)
    square = np.zeros((side, side), np.uint8)
    oy, ox = (side - crop.shape[0]) // 2, (side - crop.shape[1]) // 2
    square[oy:oy + crop.shape[0], ox:ox + crop.shape[1]] = crop
    return cv2.resize(square, (GLYPH, GLYPH), interpolation=cv2.INTER_AREA)


def read(img, ocr=True):
    """-> {"rows": [{text, qty, item, runes: n, carry: [slots], shared: [slots], glyphs: [...]}]}

    With ocr=False the text is not read (no tesseract needed): each row carries "ocrPng", the
    picture of its text line, for the caller to read and pass through parse_text.
    """
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    empty = lambda: {"text": "", "ocrPng": None, "qty": 1, "item": "", "runes": 0, "carry": [], "shared": [], "glyphs": [], "blueInk": [], "debug": []}

    def one(x, y, w, strip_h, grid=None):
        """One strip -> (row, (first box's left edge, box size)). `grid` forces where the boxes are."""
        lines = max(1, round(strip_h / (w / LINE_ASPECT)))
        h = strip_h / lines       # the top line holds the rune boxes
        # Column brightness through the middle of the box line, as the median down each column:
        # a border line is dark all the way down, a glyph stroke is not. A rune box shows as a
        # dark line, a bright interior, and another dark line one box width further on.
        band = np.median(hsv[y + int(h * 0.2):y + int(h * 0.8), :, 2].astype(np.float32), axis=0)
        strip_v = float(np.median(band[x:x + w]))
        width = img.shape[1]

        def at(i):
            return float(band[i]) if 0 <= i < width else 255.0

        def box_at(left, slack, side, strict=False):
            """(score, left edge) of a rune box of this width near `left`, or None. Lower is better."""
            best = None
            for o in range(left - slack, left + slack + 1):
                right = min(at(o + side - 1), at(o + side), at(o + side + 1))
                if strict:
                    inside = np.mean([at(o + j) for j in (2, 3, 4)]), np.mean([at(o + side - j) for j in (3, 4, 5)])
                    if min(inside) < 0.82 * strip_v:
                        continue
                elif at(o) > 0.8 * strip_v or right > 0.8 * strip_v:
                    continue
                score = at(o) + right
                if score < 1.56 * strip_v and (best is None or score < best[0]):
                    best = (score, o)
            return best

        # Neither the box size nor where the first box sits can be taken from the strip alone
        # (its measured edges move with how sharp the capture is), so search for both.
        def run(o, sd):
            """How many plain boxes line up from a first box at o, stepping one pitch at a time.
            A framed box has no dark border, so single gaps are allowed."""
            n, misses, k = 0, 0, 0
            while misses < 2 and k < 12:
                if box_at(int(round(o + k * sd * 1.2)), 2, sd) is not None:
                    n, misses = n + 1, 0
                else:
                    misses += 1
                k += 1
            return n

        found = []
        for sd in range(int(h * 0.76), int(h * 0.98) + 1):
            for o in range(int(x - h * 0.45), int(x + h * 0.45) + 1):
                hit = box_at(o, 0, sd, strict=True)
                if hit:
                    found.append((-run(o, sd), hit[0], o, sd))
        if not found and grid is None:
            return empty(), None
        _, _, first, side = min(found) if found else (0, 0, grid[0], grid[1])
        box = float(side)
        pitch = side * 1.2        # measured: boxes 45 px wide, 54 px apart
        while first - pitch > 0:  # a pale box can fall outside the strip that was found
            left = box_at(int(round(first - pitch)), 3, side, strict=True)
            if left is None:
                break
            first = left[1]
        if grid is not None:
            first, side = grid
            box, pitch = float(side), side * 1.2
        used = (first, side)
        # The box's top border, from the rows of the first box.
        rows_v = np.median(hsv[max(y - 4, 0):y + int(h * 0.4), first + 4:first + side - 4, 2].astype(np.float32), axis=1)
        cy0 = max(y - 4, 0) + int(np.argmin(rows_v))
        m = int(side * 0.20)      # the inner part holds the glyph; the outer ring holds the frame
        pad = max(3, int(side * 0.10))
        ring_px = 4 * box * box * 0.2  # rough size of the frame region
        cells = []
        expect = first
        while expect is not None and len(cells) < 12 and expect + side <= x + w:
            hit = box_at(int(round(expect)), 3, side)
            found = hit[1] if hit else None
            cx0 = found if found is not None else int(round(expect))
            inner = img[cy0 + m:cy0 + side - m, cx0 + m:cx0 + side - m]
            ink, blue_ink = _ink(inner)
            ring = hsv[max(cy0 - pad, 0):cy0 + side + pad, max(cx0 - pad, 0):cx0 + side + pad].copy()
            ring[pad + m:-(pad + m), pad + m:-(pad + m)] = 0
            is_gold = (ring[:, :, 0] >= 13) & (ring[:, :, 0] <= 29) & (ring[:, :, 1] > 105) & (ring[:, :, 2] > 160)
            # The gold frame wraps the outside of the box, so count gold only beyond the box's own
            # edge: that leaves out the red-brown border and any yellow glyph inside.
            is_gold[pad + 1:-(pad + 1), pad + 1:-(pad + 1)] = False
            half = ring.shape[1] // 2
            # A real frame shows on both sides of the box; a neighbour's frame only on one.
            gold = min(int(is_gold[:, :half].sum()), int(is_gold[:, half:].sum())) * 2
            blue = int(((ring[:, :, 0] > 85) & (ring[:, :, 0] < 130) & (ring[:, :, 1] > 50) & (ring[:, :, 2] > 70)).sum())
            # A framed box has a gold or blue frame where a plain box has its dark border line.
            framed = gold > 0.008 * ring_px or blue > 0.048 * ring_px
            if ink.mean() < 0.04 or (found is None and not framed):
                break
            cells.append({"gold": gold, "blue": blue, "glyph": _glyph(ink), "blueInk": blue_ink, "x": cx0})
            # Step on from a plain box's measured edge so nothing drifts; a framed box hides its edge.
            expect = (cx0 if found is not None and not framed else expect) + pitch
        if not cells:
            return empty(), None
        first = cells[0]["x"]
        if lines > 1:   # the reward text has the lower line to itself
            text_img = img[int(y + h + h * 0.08):int(y + strip_h - h * 0.08), x + int(h * 0.1):x + w - int(h * 0.1)]
        else:
            text_img = img[y + int(h * 0.12):y + int(h * 0.90), int(round(cells[-1]["x"] + pitch)):x + w - int(h * 0.1)]
        text_gray = cv2.cvtColor(text_img, cv2.COLOR_BGR2GRAY)
        text = _ocr(text_gray) if ocr else ""
        qty, item = parse_text(text)
        return {
            "text": text,
            "ocrPng": None if ocr else _ocr_image(text_gray),
            "qty": qty,
            "item": item,
            "runes": len(cells),
            "carry": [k for k, c in enumerate(cells) if c["gold"] > 0.008 * ring_px],
            "shared": [k for k, c in enumerate(cells) if c["blue"] > 0.048 * ring_px],
            "glyphs": [c["glyph"] for c in cells],
            "blueInk": [c["blueInk"] for c in cells],
            "debug": [(c["gold"], c["blue"]) for c in cells],
        }, used

    strips = _strips(img)
    out = [one(*st) for st in strips]
    # Every row of the book has its boxes in the same columns. A row whose boxes were found
    # somewhere else was misread (a busy glyph can pass for a box edge), so read it again on
    # the grid the other rows agree on.
    grids = [g for _, g in out if g]
    if len(grids) >= 3:
        grid = (int(np.median([g[0] for g in grids])), int(np.median([g[1] for g in grids])))
        for i, (row, g) in enumerate(out):
            if g is None or abs(g[0] - grid[0]) > 4:
                again = one(*strips[i], grid=grid)
                if again[1] is not None and again[0]["runes"] >= row["runes"]:
                    out[i] = again
    rows = [row for row, _ in out]
    # A yellow glyph spills a little gold too, but nothing near what a real frame shows.
    most = max((d[0] for r in rows for d in r["debug"]), default=0)
    for r in rows:
        r["carry"] = [k for k in r["carry"] if r["debug"][k][0] >= 0.25 * most]
    # The frames sit on the same slots in every row, so let the rows vote: a frame that is cut off
    # or badly compressed in one row is still found, and a stray reading in one row is dropped.
    for key in ("carry", "shared"):
        slots = set()
        for k in range(max((r["runes"] for r in rows), default=0)):
            have = [r for r in rows if r["runes"] > k]
            if have and sum(k in r[key] for r in have) * 2 >= len(have):
                slots.add(k)
        for r in rows:
            r[key] = [k for k in sorted(slots) if k < r["runes"]]
    return {"rows": rows}


def read_well(img, match):
    """The rows of read(), for pictures of any height. match looks rows up in the recipe dictionary.

    On a screen lower than 1440 px the borders of the rune boxes are about one pixel wide, and now and
    then one gets lost. Then the enlarged picture is read too, and each row is taken from the reading
    whose rune count the dictionary knows for that reward.
    """
    rows = read(img)["rows"]
    if img.shape[0] >= 1440 or not rows:
        return rows

    def known(row):
        return bool(row["runes"]) and match([row])["rows"][0]["source"] == "dictionary"

    good = [known(r) for r in rows]
    if all(good):
        return rows
    k = 1440 / img.shape[0]
    other = read(cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_LANCZOS4))["rows"]
    if len(other) != len(rows):
        return max(rows, other, key=lambda rs: sum(known(r) for r in rs))
    return [a if ok or not (known(b) or b["runes"] > a["runes"]) else b for a, b, ok in zip(rows, other, good)]


if __name__ == "__main__":
    result = read(cv2.imread(sys.argv[1]))
    for row in result["rows"]:
        print(row["qty"], repr(row["item"]), "runes", row["runes"], "carry", row["carry"], "shared", row["shared"], row["debug"])
