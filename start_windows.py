"""Starts the planner on Windows (from launcher.py, see tools/build_windows.sh)."""
import ctypes
import os
import sys
import threading
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PORT = 8765

os.chdir(ROOT)     # the text reader gets a relative folder: it cannot open one with accented letters
os.environ["PATH"] = str(ROOT / "tesseract") + os.pathsep + os.environ["PATH"]
os.environ["TESSDATA_PREFIX"] = "tesseract\\tessdata"

import cv2          # noqa: E402
import numpy as np  # noqa: E402


# OpenCV cannot open files in a folder with accented letters on Windows (C:\Users\Ádám), Python can.
def imread(name, flags=cv2.IMREAD_COLOR):
    try:
        return cv2.imdecode(np.fromfile(name, np.uint8), flags)
    except (OSError, cv2.error):
        return None


def imwrite(name, img, params=()):
    ok, data = cv2.imencode(Path(name).suffix, img, list(params))
    if ok:
        data.tofile(name)
    return ok


cv2.imread, cv2.imwrite = imread, imwrite


def setpriority(*_):
    """live.py lowers its own thread so the game comes first; Windows has its own call for that."""
    k = ctypes.windll.kernel32
    k.GetCurrentThread.restype = ctypes.c_void_p
    k.SetThreadPriority(ctypes.c_void_p(k.GetCurrentThread()), -1)      # below normal


os.PRIO_PROCESS, os.setpriority = 0, setpriority


def ours(port):
    """True: the planner already runs there. False: something else does. None: the port is free."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=3) as r:
            return b"xpedition" in r.read(4000)
    except urllib.error.HTTPError:
        return False
    except OSError as e:
        return None if isinstance(getattr(e, "reason", e), (ConnectionRefusedError, TimeoutError)) else False


def main():
    show = "--no-browser" not in sys.argv
    port = PORT
    while (there := ours(port)) is not None:
        if there:
            print("The planner is already running, opening it.")
            return show and webbrowser.open(f"http://127.0.0.1:{port}")
        port += 1
    import live
    import server
    import updater
    live.FRAMES_MAX = 400_000_000
    server.UPDATER = updater.Updater()
    http = server.ThreadingHTTPServer(("127.0.0.1", port), server.Handler)
    updater.started()
    print(f"\n  Expedition planner {server.UPDATER.version} is running:  http://127.0.0.1:{port}\n\n  Keep this window open while you use it. Close it to stop the planner.\n", flush=True)
    # Messages go to a file: a click into this window would otherwise pause the planner at its next line.
    sys.stdout = sys.stderr = (ROOT / "data" / "planner.log").open("w", encoding="utf-8", buffering=1)
    if show:
        threading.Timer(0.5, webbrowser.open, [f"http://127.0.0.1:{port}"]).start()
    http.serve_forever()


if __name__ == "__main__":
    main()
