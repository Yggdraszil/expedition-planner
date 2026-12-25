"""Take a picture of the Path of Exile 2 window, without asking which window to share.

Hyprland knows where every window is (hyprctl) and grim can photograph any rectangle of the
desktop, so the game's window is found by its title or Steam app id and captured directly.
"""
import json
import os
import subprocess
import sys
from pathlib import Path


class GrabError(Exception):
    pass


def _session():
    """The environment hyprctl and grim need, pointing at the Hyprland that is running now.

    The planner's service starts at login before Hyprland does, so its own environment does not
    name the session (and would name a dead one after Hyprland restarts). Each running Hyprland
    keeps a hyprland.lock holding its pid and its Wayland display; the newest live one is used.
    """
    env = dict(os.environ)
    root = Path(env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    found = []
    for lock in (root / "hypr").glob("*/hyprland.lock"):
        try:
            pid, display = lock.read_text().split()[:2]
            if Path("/proc", pid).exists():
                found.append((lock.stat().st_mtime, lock.parent.name, display))
        except (OSError, ValueError):
            continue
    if found:
        _, env["HYPRLAND_INSTANCE_SIGNATURE"], env["WAYLAND_DISPLAY"] = max(found)
        env["XDG_RUNTIME_DIR"] = str(root)
    return env


def _hypr(what):
    try:
        run = subprocess.run(["hyprctl", what, "-j"], capture_output=True, text=True, timeout=2, env=_session())
    except (OSError, subprocess.TimeoutExpired) as e:
        raise GrabError(f"could not ask Hyprland for its {what}: {e}")
    try:
        return json.loads(run.stdout)
    except ValueError:
        said = (run.stdout + run.stderr).strip() or "no answer"
        raise GrabError(f"could not ask Hyprland for its {what}: {said}")


def game_window():
    """The PoE2 window as Hyprland describes it, or None when the game is not running."""
    for c in _hypr("clients"):
        title, cls = (c.get("title") or "").lower(), (c.get("class") or "").lower()
        if "path of exile" in title or "2694490" in cls or "pathofexile" in cls:
            return c
    return None


def grab(fallback=False, kind="png"):
    """The game window as PNG bytes (or kind="ppm": uncompressed, 30 ms instead of 800).

    With fallback, a missing game window gives the focused monitor instead (for looking at a
    saved screenshot or a video of the game); without it that is an error.
    """
    win, monitors = game_window(), _hypr("monitors")
    if win:
        shown = {m["activeWorkspace"]["id"] for m in monitors} | {m.get("specialWorkspace", {}).get("id") for m in monitors}
        if win["workspace"]["id"] not in shown:
            raise GrabError("the game is on a workspace that is not on screen right now")
        (x, y), (w, h) = win["at"], win["size"]
        target = ["-g", f"{x},{y} {w}x{h}"]
    elif fallback:
        name = next((m["name"] for m in monitors if m.get("focused")), None)
        target = ["-o", name] if name else []
    else:
        raise GrabError("no Path of Exile 2 window found: is the game running?")
    try:
        shot = subprocess.run(["grim", "-t", kind, *target, "-"], capture_output=True, timeout=10, env=_session())
    except (OSError, subprocess.TimeoutExpired) as e:
        raise GrabError(f"could not run grim: {e}")
    if shot.returncode or not shot.stdout:
        raise GrabError("grim failed: " + shot.stderr.decode(errors="replace").strip())
    return shot.stdout


if sys.platform == "win32":
    from screen_win import GrabError, game_window, grab  # noqa: F401,F811

if __name__ == "__main__":
    sys.stdout.buffer.write(grab(fallback=True))
