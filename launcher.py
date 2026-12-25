"""Runs the planner on Windows, swaps in an update it has fetched, and undoes one that does not start.

It sits outside the "app" folder and is not replaced by updates, so it has to stay this simple.
updater.py leaves the new files in "staged" and ends the planner with code 42.
"""
import shutil
import subprocess
import sys
import time
from pathlib import Path

HOME = Path(__file__).resolve().parent
APP, NEW, OLD, PENDING = HOME / "app", HOME / "staged", HOME / "previous", HOME / "update.pending"


def copy(src, to):
    for wait in (0.3, 1, 3, None):       # a virus scanner may hold a new file for a moment
        try:
            to.parent.mkdir(parents=True, exist_ok=True)
            return shutil.copy2(src, to)
        except PermissionError:
            if wait is None:
                raise
            time.sleep(wait)


def files(folder):
    return [f.relative_to(folder) for f in folder.rglob("*") if f.is_file()]


def undo():
    print("\n  The new version did not start, going back to the previous one.\n", flush=True)
    for f in files(OLD):
        copy(OLD / f, APP / f)
    PENDING.replace(HOME / "update.failed")


args = sys.argv[1:]
while True:
    code = subprocess.call([sys.executable, "-X", "utf8", str(APP / "start_windows.py"), *args])
    if code == 42 and NEW.exists():
        try:
            shutil.rmtree(OLD, ignore_errors=True)
            for f in files(NEW):
                if (APP / f).exists():
                    copy(APP / f, OLD / f)
            for f in files(NEW):
                copy(NEW / f, APP / f)
        except OSError as e:
            print(e)
            undo()
        shutil.rmtree(NEW, ignore_errors=True)
    elif PENDING.exists() and code:
        undo()
    elif code != 42:
        sys.exit(code)
    args = [*sys.argv[1:], "--no-browser"]      # the open page reloads itself
