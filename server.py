"""Local web app: upload an overlay-map screenshot, get the detected layout back.

Run:  uv run python server.py   then open http://127.0.0.1:8765
"""
import base64
import json
import os
import shutil
import threading
import time
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import difflib
import re

import cv2
import numpy as np

import reach
import book
import screen
import detect
import glyphs
import mods
import prices

ROOT = Path(__file__).resolve().parent
FILES = {
    "/": (ROOT / "static" / "index.html", "text/html; charset=utf-8"),
    "/sample.png": (ROOT / "samples" / "map1.png", "image/png"),
    "/sample-book.png": (ROOT / "samples" / "book1.png", "image/png"),
    "/planner.js": (ROOT / "static" / "planner.js", "text/javascript; charset=utf-8"),
    "/inter.woff2": (ROOT / "static" / "inter.woff2", "font/woff2"),
    "/routing.js": (ROOT / "static" / "routing.js", "text/javascript; charset=utf-8"),
}
MAX_UPLOAD = 40 * 1024 * 1024
# The hosted copy (Vercel) has a read-only disk, no game window to photograph and no tesseract:
# nothing is saved there, and the page reads the book's text itself (tesseract.js).
HOSTED = bool(os.environ.get("VERCEL") or os.environ.get("EXPEDITION_HOSTED"))
CLIENT_OCR = HOSTED or not shutil.which("tesseract")
NOT_HOSTED = "not available on the hosted planner"
RECIPES = ROOT / "data" / "recipes.json"
ROLLS = ROOT / "data" / "verisium_rolls.json"  # what Liquid Verisium gave, read from videos
USER_RECIPES = ROOT / "data" / "user_recipes.json"  # recipes you add or correct in the page


def recipe_key(r):
    return (r["qty"], r["item"].lower(), tuple(x.lower() for x in r["runes"]))


def load_recipes():
    """Built-in list plus your own. Your entry for an item replaces the built-in ones for it."""
    base = json.loads(RECIPES.read_text())["recipes"]
    user = json.loads(USER_RECIPES.read_text()) if USER_RECIPES.exists() else []
    mine = {(r["qty"], r["item"].lower()) for r in user}
    out = [r for r in base if (r["qty"], r["item"].lower()) not in mine]
    return out + [dict(r, user=True) for r in user]


def add_user_recipe(r):
    qty, item = int(r["qty"]), str(r["item"]).strip()
    runes = [str(x).strip().capitalize() for x in r["runes"] if str(x).strip()]
    if not item or not runes or qty < 1:
        raise ValueError("need qty, item and at least one rune")
    user = json.loads(USER_RECIPES.read_text()) if USER_RECIPES.exists() else []
    user = [u for u in user if (u["qty"], u["item"].lower()) != (qty, item.lower())]
    user.append({"qty": qty, "item": item, "runes": runes})
    USER_RECIPES.write_text(json.dumps(user, indent=1))


def _plain(name):
    return re.sub(r"[^a-z0-9 ]+", "", name.lower().replace("\u2019", "'").replace("'", "")).strip()


def read_book(data):
    """Rewards shown in a Runeshape Combinations screenshot, looked up in the recipe dictionary.

    A reward is matched on its name; among same-named recipes the one with the rune count the
    screenshot shows wins. Rewards with no such recipe are read glyph by glyph when the glyphs
    are known, and otherwise come back without runes for you to fill in.
    """
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("not an image")
    if not HOSTED:
        # Kept so a misread can be looked at afterwards; overwritten by the next read.
        (ROOT / "data" / "last_book.png").write_bytes(data)
    found = book.read(img, ocr=False)["rows"] if CLIENT_OCR else book.read_well(img, match_rows)
    if CLIENT_OCR:
        # The page reads each row's text line and sends the rows back to /api/book/finish.
        return {"pending": [{"image": base64.b64encode(r["ocrPng"]).decode() if r["ocrPng"] else None, "runes": r["runes"],
                             "carry": r["carry"], "shared": r["shared"],
                             "glyphs": [None if g is None else glyphs._pack(g) for g in r["glyphs"]]} for r in found]}
    return match_rows(found)


def finish_book(body):
    """Rows from read_book's "pending", with the "text" the page read for each."""
    found = []
    for r in body["pending"]:
        text = str(r.get("text") or "").strip()[:200]
        qty, item = book.parse_text(text)
        found.append({"text": text, "qty": qty, "item": item, "runes": int(r["runes"]),
                      "carry": [int(k) for k in r["carry"]], "shared": [int(k) for k in r["shared"]],
                      "glyphs": [None if g is None else glyphs._unpack(g, book.GLYPH) for g in r["glyphs"]]})
    return match_rows(found)


def match_rows(found):
    """Look the rows of a book up in the recipe dictionary (see read_book)."""
    rows = [r for r in found if r["runes"]]
    recipes = load_recipes()
    plain = [(_plain(r["item"]), r) for r in recipes]
    out = []
    for row in rows:
        name = _plain(row["item"])
        scored = [(difflib.SequenceMatcher(None, name, pn).ratio(), r) for pn, r in plain]
        close = [(sc, r) for sc, r in scored if sc >= 0.84]
        if not close and scored:
            # A badly read name still counts when one dictionary name is clearly the nearest.
            top = max(scored, key=lambda t: t[0])
            rest = max((sc for sc, r in scored if r["item"] != top[1]["item"]), default=0)
            if top[0] >= 0.7 and top[0] - rest >= 0.08:
                close = [(sc, r) for sc, r in scored if r["item"] == top[1]["item"]]
        fits = [(sc, r) for sc, r in close if len(r["runes"]) == row["runes"]]
        entry = {"text": row["text"], "qty": row["qty"], "item": row["item"], "count": row["runes"], "runes": [], "source": "unknown"}
        if fits:
            best = max(fits, key=lambda t: (t[1]["qty"] == row["qty"], t[0]))[1]
            entry.update(item=best["item"], runes=best["runes"], source="dictionary")
            # A stray mark before the count reads as an extra digit ("71x"): trust the dictionary's
            # count when the one read is not a count this reward comes in but ends in one that is.
            known = {r["qty"] for sc, r in fits if r["item"] == best["item"]}
            if row["qty"] not in known and row["qty"] >= 10:
                tail = [q for q in known if str(row["qty"]).endswith(str(q))]
                if tail:
                    entry["qty"] = max(tail)
            glyphs.learn(row["glyphs"], best["runes"])
        else:
            seen = glyphs.read_runes(row["glyphs"])
            if close:  # the name is known, so keep the dictionary's spelling of it
                entry["item"] = max(close, key=lambda t: t[0])[1]["item"]
                entry["dictionaryRunes"] = max(close, key=lambda t: t[0])[1]["runes"]
            if seen:
                entry.update(runes=seen, source="glyphs")
        out.append(entry)
    unread = len(found) - len(rows)
    return {"unread": unread, "rows": out, "carry": rows[0]["carry"] if rows else [], "shared": rows[0]["shared"] if rows else [],
            "carryAll": sorted({k for r in rows for k in r["carry"]})}


def locate(data, what):
    """Which parts of a picture matter for reading the book or the map: {"mask": png or None}.

    The hosted copy cannot take uploads over 4.5 MB, and a lossy copy loses the small icons. So
    for a large screenshot the page first sends a lossy copy here, gets back a coarse mask (a
    small PNG whose opaque pixels mean "keep"), and then sends the original with everything else
    painted black: that compresses to little and is exact where it matters.
    """
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("not an image")
    h, w = img.shape[:2]
    if what == "book":
        strips = book._strips(img)
        # One strip is a whole book too: a remnant with a single combination (a Divine Orb, say).
        # Requiring two made every large screenshot of such a book come back as "no book".
        if not strips:
            return {"mask": None}
        pad = 3 * max(s[3] for s in strips)
        mask = np.zeros((h, w), np.uint8)
        cv2.rectangle(mask, (max(0, min(s[0] for s in strips) - pad), max(0, strips[0][1] - pad)),
                      (max(s[0] + s[2] for s in strips) + pad, strips[-1][1] + strips[-1][3] + pad), 255, -1)
    else:
        mask = detect.interesting(img)
        if mask is None:
            return {"mask": None}
    k = 4  # the mask travels at 1/4 size; growing it first means shrinking cannot lose anything
    grown = cv2.dilate(mask, np.ones((2 * k + 1, 2 * k + 1), np.uint8))
    small = cv2.resize(grown, ((w + k - 1) // k, (h + k - 1) // k), interpolation=cv2.INTER_AREA)
    rgba = np.zeros((*small.shape, 4), np.uint8)
    rgba[:, :, 3] = np.where(small > 0, 255, 0)
    return {"mask": base64.b64encode(cv2.imencode(".png", rgba)[1].tobytes()).decode()}


RUNS = ROOT / "data" / "runs"


def save_run(run):
    """One finished map: a JSON file, and beside it the screenshot of the inventory if one came."""
    RUNS.mkdir(parents=True, exist_ok=True)
    name = time.strftime("%Y%m%d-%H%M%S")
    shot = run.pop("screenshot", None)
    if shot:
        (RUNS / f"{name}.png").write_bytes(base64.b64decode(shot))
        run["screenshotFile"] = f"{name}.png"
    run["savedAt"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    (RUNS / f"{name}.json").write_text(json.dumps(run))
    return {"name": name, "count": len(list(RUNS.glob("*.json")))}


# The newest screenshot sent by the capture hotkey (tools/capture.py). An open page waits on
# GET /api/capture for the next one, so a key press in game lands in the page without a paste.
SHOT = {"seq": 0, "data": None, "waiting": 0, "polled": 0.0}
SHOT_NEW = threading.Condition()


def put_shot(data):
    if cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR) is None:
        raise ValueError("not an image")
    with SHOT_NEW:
        SHOT["seq"] += 1
        SHOT["data"] = data
        # A page counts as open while it waits, or just after it fetched the last screenshot.
        listening = SHOT["waiting"] > 0 or time.time() - SHOT["polled"] < 5
        SHOT_NEW.notify_all()
    return {"seq": SHOT["seq"], "listening": listening}


def next_shot(after, wait=25):
    """(seq, image) once a screenshot newer than `after` exists, else (seq, None) after `wait` s.

    A page that has seen nothing yet asks with after=-1 and only learns the current number, so
    an old screenshot is never replayed into a freshly opened page.
    """
    with SHOT_NEW:
        SHOT["polled"] = time.time()
        # after > seq: the page counted screenshots of a server that has since restarted.
        if after < 0 or after > SHOT["seq"]:
            return SHOT["seq"], None
        SHOT["waiting"] += 1
        try:
            SHOT_NEW.wait_for(lambda: SHOT["seq"] > after, timeout=wait)
        finally:
            SHOT["waiting"] -= 1
            SHOT["polled"] = time.time()
        return SHOT["seq"], SHOT["data"] if SHOT["seq"] > after else None


if HOSTED:
    LIVE = None
else:
    import live   # watches the game window; the hosted copy has none
    LIVE = live.Live(match_rows, load_recipes)


UPDATER = None      # start_windows.py sets it; every other copy is updated by hand


class Handler(BaseHTTPRequestHandler):
    def send(self, status, body, ctype):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status, obj):
        self.send(status, json.dumps(obj).encode(), "application/json")

    def do_GET(self):
        if self.path.split("?")[0] == "/api/capture":
            if HOSTED:
                return self.send_json(501, {"error": NOT_HOSTED})
            m = re.search(r"after=(-?\d+)", self.path)
            seq, data = next_shot(int(m.group(1)) if m else -1)
            self.send_response(200 if data else 204)
            self.send_header("X-Seq", str(seq))
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(data) if data else 0))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if data:
                self.wfile.write(data)
            return
        if self.path.split("?")[0] == "/api/live/map" and not HOSTED and LIVE.picture:
            return self.send(200, LIVE.picture, "image/jpeg")
        if self.path.split("?")[0] == "/api/live":
            if HOSTED:
                return self.send_json(501, {"error": NOT_HOSTED})
            m = re.search(r"after=(-?\d+)", self.path)
            return self.send_json(200, LIVE.wait(int(m.group(1)) if m else -1))
        if self.path.split("?")[0] == "/api/update":
            return self.send_json(200, UPDATER.status(force="force=1" in self.path) if UPDATER else {"version": None})
        if self.path.split("?")[0] == "/api/grab":
            # A picture of the game window, for the page's "read from screen" buttons.
            if HOSTED:
                return self.send_json(501, {"error": NOT_HOSTED})
            try:
                return self.send(200, screen.grab(), "image/png")
            except screen.GrabError as e:
                return self.send_json(503, {"error": str(e)})
        if self.path.split("?")[0] == "/api/recipes":
            return self.send_json(200, load_recipes())
        if self.path.split("?")[0] == "/api/rolls":
            return self.send_json(200, json.loads(ROLLS.read_text())["rolls"] if ROLLS.exists() else [])
        if self.path.split("?")[0] == "/api/prices":
            return self.send_json(200, prices.load(force="refresh=1" in self.path))
        entry = FILES.get(self.path.split("?")[0])
        if not entry or not entry[0].exists():
            return self.send_json(404, {"error": "not found"})
        self.send(200, entry[0].read_bytes(), entry[1])

    def do_POST(self):
        path = self.path.split("?")[0]
        if path == "/api/update" and UPDATER:
            # Only the planner's own page may ask for this, not some other site open in the browser.
            if self.headers.get("Origin", "") not in (f"http://{h}:{self.server.server_port}" for h in ("127.0.0.1", "localhost")):
                return self.send_json(403, {"error": "not allowed"})
            try:
                UPDATER.install()
            except Exception as e:
                return self.send_json(400, {"error": str(e)})
            self.send_json(200, {"restarting": True})
            threading.Timer(0.5, os._exit, [42]).start()
            return
        if path not in ("/api/detect", "/api/recipes", "/api/prices", "/api/book", "/api/book/finish", "/api/locate",
                        "/api/reach", "/api/run", "/api/capture", "/api/live"):
            return self.send_json(404, {"error": "not found"})
        if HOSTED and path in ("/api/recipes", "/api/prices", "/api/run", "/api/capture", "/api/live"):
            return self.send_json(501, {"error": NOT_HOSTED})
        length = int(self.headers.get("Content-Length", 0))
        if not 0 < length <= MAX_UPLOAD:
            return self.send_json(400, {"error": "empty or oversized upload"})
        if self.path == "/api/capture":
            try:
                return self.send_json(200, put_shot(self.rfile.read(length)))
            except ValueError as e:
                return self.send_json(400, {"error": str(e)})
        if self.path == "/api/live":
            try:
                body = json.loads(self.rfile.read(length))
                if "layout" in body:
                    LIVE.set_layout(body["layout"])
                if body.get("anyway"):
                    LIVE.take_anyway()
                if "on" in body:
                    LIVE.start() if body["on"] else LIVE.stop()
            except (ValueError, KeyError, TypeError) as e:
                return self.send_json(400, {"error": str(e)})
            return self.send_json(200, {"on": LIVE.running(), "seq": LIVE.seq})
        if self.path == "/api/prices":
            try:
                body = json.loads(self.rfile.read(length))
                prices.set_user_price(body["item"], body.get("div"))
            except (ValueError, KeyError, TypeError) as e:
                return self.send_json(400, {"error": str(e)})
            return self.send_json(200, prices.load())
        if self.path == "/api/recipes":
            try:
                add_user_recipe(json.loads(self.rfile.read(length)))
            except (ValueError, KeyError, TypeError) as e:
                return self.send_json(400, {"error": str(e)})
            return self.send_json(200, load_recipes())
        if self.path == "/api/run":
            try:
                return self.send_json(200, save_run(json.loads(self.rfile.read(length))))
            except (ValueError, KeyError, TypeError, OSError) as e:
                return self.send_json(400, {"error": str(e)})
        if self.path == "/api/book":
            try:
                return self.send_json(200, read_book(self.rfile.read(length)))
            except (ValueError, OSError) as e:
                return self.send_json(400, {"error": str(e)})
        if path == "/api/book/finish":
            try:
                return self.send_json(200, finish_book(json.loads(self.rfile.read(length))))
            except (ValueError, KeyError, TypeError) as e:
                return self.send_json(400, {"error": str(e)})
        if path == "/api/locate":
            try:
                return self.send_json(200, locate(self.rfile.read(length), "book" if "for=book" in self.path else "map"))
            except ValueError as e:
                return self.send_json(400, {"error": str(e)})
        data = self.rfile.read(length)
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            return self.send_json(400, {"error": "not an image"})
        # The dotted line between explosives, if the screenshot shows one: its dot spacing is
        # the scale of the screenshot, its dot count a reach.
        line = reach.measure(img)
        if self.path == "/api/reach":
            return self.send_json(200, {"width": img.shape[1], "height": img.shape[0], "reach": line})
        try:
            self.send_json(200, {**detect.detect_bytes(data, masked="masked=1" in self.path), "reach": line, "mods": mods.read(img)})
        except ValueError as e:
            self.send_json(400, {"error": str(e)})

    def log_message(self, fmt, *args):
        if self.path.startswith(("/api/capture", "/api/live")) and self.command == "GET":
            return  # the page asks again every 25 s; not worth a log line each
        sys.stderr.write("%s\n" % (fmt % args))


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    print(f"Expedition planner on http://127.0.0.1:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
