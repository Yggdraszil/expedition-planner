"""Finds out where Live goes wrong on a Windows PC. Run it with the planner's own Python while the planner is open:

    python\\python.exe -X utf8 diagnose.py

It changes nothing in the planner. It writes report.txt, and planner-check.zip with that and a few game pictures.
"""
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.request
import zipfile
from pathlib import Path

HOME = Path(sys.executable).resolve().parent.parent
APP = HOME / "app"
SECONDS = int(os.environ.get("CHECK_SECONDS", 45))
PORT = int(os.environ.get("CHECK_PORT", 8765))
OUT = Path(tempfile.gettempdir()) / "planner-check"
OUT.mkdir(exist_ok=True)
for f in OUT.iterdir():
    if f.is_file():
        f.unlink()
sys.path.insert(0, str(APP))
lines = []


def say(*a):
    t = " ".join(map(str, a)).replace(str(Path.home()), "~")
    lines.append(t)
    print(t, flush=True)
    (OUT / "report.txt").write_text("\n".join(lines), encoding="utf-8")


def step(name):
    def run(f):
        say(f"\n[{name}]")
        try:
            f()
        except Exception as e:
            say("FAILED:", repr(e))
            say(traceback.format_exc(limit=-3))
    return run


def tail(path, n):
    return path.read_text(encoding="utf-8", errors="replace").splitlines()[-n:] if path.exists() else ["(no such file)"]


@step("versions")
def _():
    say("planner", json.loads((APP / "version.json").read_text())["version"], "|", platform.platform(), "|", HOME)


@step("running planner")
def _():
    def get(p):
        return json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}{p}", timeout=25))
    try:
        d = get("/api/live?after=0")
        say("live on:", d["on"], "| seq", d["seq"])
        for e in d["events"][-12:]:
            say("  ", e["kind"], str({k: v for k, v in e.items() if k not in ("seq", "kind", "data")})[:200])
    except Exception as e:
        say("no answer on port", PORT, repr(e))
    say("planner.log:")
    for x in tail(APP / "data" / "planner.log", 400):
        if "live" in x and "/api/live" not in x or "Error" in x:
            say("  ", x[:300])
    live_dir = APP / "data" / "live"
    for d in sorted(live_dir.glob("2*"))[-4:]:
        kinds = {}
        for f in d.glob("*.jpg"):
            k = f.stem.split("-")[-1]
            kinds[k] = kinds.get(k, 0) + 1
        say("  session", d.name, kinds)
    if not live_dir.exists():
        say("  data/live does not exist: Live never started")


import start_windows  # noqa: E402,F401  (sets up the folders and the OpenCV workarounds)
import cv2  # noqa: E402
import numpy as np  # noqa: E402
import screen_win as sw  # noqa: E402


@step("text reader")
def _():
    r = subprocess.run(["tesseract", "--version"], capture_output=True, timeout=20)
    say("exit", r.returncode, (r.stdout + r.stderr).decode(errors="replace").splitlines()[:1])
    img = np.full((60, 200, 3), 255, np.uint8)
    cv2.putText(img, "15", (60, 45), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 0, 0), 3)
    r = subprocess.run(["tesseract", "stdin", "stdout", "--psm", "7", "-l", "eng"], input=cv2.imencode(".png", img)[1].tobytes(), capture_output=True, timeout=20)
    say("reads 15 as", repr(r.stdout.decode(errors="replace").strip()), r.stderr.decode(errors="replace").strip()[:300])


@step("game window")
def _():
    import ctypes
    u = sw.user
    text = u.GetWindowTextW
    text.argtypes = [sw.H, ctypes.c_wchar_p, ctypes.c_int]

    def look(h, _):
        b = ctypes.create_unicode_buffer(200)
        text(h, b, 200)
        if sw.IsWindowVisible(h) and "path of exile" in b.value.lower():
            say("  window", repr(b.value), "program:", (sw._exe(h) or Path("NOT READABLE (game runs as administrator?)")).name)
        return True
    sw.EnumWindows(sw.WNDENUMPROC(look), 0)
    w = sw.game_window()
    say("found:", w and {k: str(v) for k, v in w.items() if k != "hwnd"})
    say("screen", u.GetSystemMetrics(0), "x", u.GetSystemMetrics(1), "| all monitors", [u.GetSystemMetrics(i) for i in (76, 77, 78, 79)])


@step("game log")
def _():
    import area
    log = area.find_log()
    say("file:", log)
    if log:
        say("size", log.stat().st_size, "| last written", round(time.time() - log.stat().st_mtime), "s ago")
        for m in list(area.LINE.finditer(log.read_bytes()))[-5:]:
            say("  level", m[1].decode(), m[2].decode(), "seed", m[3].decode())
        say("planner reads:", area.Area().read())
        other = log.with_name("Client.txt")
        if other.exists():
            say("Client.txt last written", round(time.time() - other.stat().st_mtime), "s ago")


@step("game settings")
def _():
    want = ("resolution", "fullscreen", "borderless", "hdr", "language", "gamma", "brightness", "ui_scale", "map_", "minimap", "landscape", "colour", "color", "renderer_type", "upscale")
    for f in (Path.home() / "Documents/My Games/Path of Exile 2").glob("*.ini"):
        for x in f.read_text(encoding="utf-8", errors="replace").splitlines():
            if x.split("=")[0].lower().strip().startswith(want):
                say("  ", x.strip()[:120])


@step("recognition of a saved picture (39 icons is right)")
def _():
    import detect
    img = cv2.imread(str(APP / "samples" / "map1.png"))
    if img is None:
        return say("no sample picture here")
    t = time.time()
    found = detect.detect(img)
    say(len(found["markers"]), "icons in", round(time.time() - t, 1), "s")


@step(f"watching the game for {SECONDS} s: open the overlay map in the Grand Expedition NOW and keep it open")
def _():
    import glyphs
    import live
    import server
    glyphs.learn = lambda *a, **k: None
    live.FRAMES = OUT            # nothing goes into the planner's own folder
    cv2.setNumThreads(2)
    events, layout = [], []

    def emit(kind, **d):
        events.append(kind)
        if kind == "layout":
            layout.append(d["data"])
        say(f"  {time.time() - t0:5.1f}s  ->", kind, str({k: v for k, v in d.items() if k != "data"})[:160])
    eye = live.Watcher(server.match_rows, server.load_recipes, emit, lambda *a: None)
    eye.set_layout(None)
    t0, last, best, before, img, n = time.time(), "", (-1, None), None, None, 0
    while time.time() - t0 < SECONDS and not layout:
        t = time.time()
        try:
            img = cv2.imdecode(np.frombuffer(sw.grab(kind="ppm"), np.uint8), cv2.IMREAD_COLOR)
        except sw.GrabError as e:
            if str(e) != last:
                say(f"  {time.time() - t0:5.1f}s  no picture:", e)
                last = str(e)
            time.sleep(1)
            continue
        took, n = time.time() - t, n + 1
        small = cv2.resize(img, (320, 180), interpolation=cv2.INTER_AREA).astype(int)
        moved = -1 if before is None else round(float(np.abs(small - before).mean()), 1)
        before = small
        pic = live.normal(img)
        icons = len(eye.overlay_icons(pic))
        if icons > best[0]:
            best = (icons, img)
        if n == 1:
            cv2.imwrite(str(OUT / "first.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 92])
        state = f"{img.shape[1]}x{img.shape[0]} remnants={icons} menu={live.paused(pic, 'menu')} banner={live.paused(pic, 'banner')} goal={live.goal(pic)}"
        try:
            seen = eye.frame(img)
            state += f" book={seen['book']} bars={seen['bars']}"
        except Exception as e:
            state += " ERROR " + repr(e)
            if state != last:
                say(traceback.format_exc(limit=-3))
        if state != last:
            say(f"  {time.time() - t0:5.1f}s ", state, f"| light={small.mean():.0f} moved={moved} grab={took * 1000:.0f}ms all={time.time() - t:.1f}s")
            last = state
        time.sleep(0.3)
    say("frames:", n, "| most remnants on one:", best[0], "| map read:", bool(layout))
    if img is not None:
        cv2.imwrite(str(OUT / "last.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 92])
        cv2.imwrite(str(OUT / "best.jpg"), best[1], [cv2.IMWRITE_JPEG_QUALITY, 95])
        import detect
        kinds = {}
        found = detect.detect(live.normal(best[1]))
        for m in found["markers"]:
            kinds[m["type"]] = kinds.get(m["type"], 0) + 1
        say("icons on the best picture:", kinds, "| scale", found.get("scale"))


say("\nDone.")
with zipfile.ZipFile(OUT / "planner-check.zip", "w", zipfile.ZIP_DEFLATED) as z:
    for f in OUT.iterdir():
        if f.suffix in (".txt", ".jpg"):
            z.write(f, f.name)
