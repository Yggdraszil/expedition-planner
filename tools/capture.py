#!/usr/bin/env python3
"""Send a screenshot of the game window to the expedition planner.

Bound to a key (Super+M in ~/.config/hypr/hyprland.lua). The open planner page picks the
screenshot up and treats it like a pasted one: an overlay map becomes the layout, a Runeshape
Combinations book fills the selected remnant.

Needs grim and hyprctl (see screen.py); notify-send is used for the result if present.
"""
import json
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import screen  # noqa: E402

URL = "http://127.0.0.1:8765/api/capture"


def notify(text, urgent=False):
    print(text, file=sys.stderr)
    if shutil.which("notify-send"):
        subprocess.run(["notify-send", "-a", "Expedition planner", "-t", "2500", "-u", "critical" if urgent else "low",
                        "Expedition planner", text])


def main():
    try:
        png = screen.grab(fallback=True)
    except screen.GrabError as e:
        return notify(f"Could not take a screenshot: {e}", True)
    try:
        req = urllib.request.Request(URL, data=png, headers={"Content-Type": "image/png"})
        with urllib.request.urlopen(req, timeout=5) as r:
            got = json.load(r)
    except (urllib.error.URLError, OSError, ValueError) as e:
        return notify(f"The planner is not running ({e}). Start it: systemctl --user start expedition-planner", True)
    if got.get("listening"):
        notify("Screenshot sent.")
    else:
        notify("Screenshot taken, but no planner page is open: open http://127.0.0.1:8765 and press the key again.", True)


if __name__ == "__main__":
    main()
