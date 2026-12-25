"""The game window on Windows: screen.py uses this there instead of hyprctl and grim.

It copies what the monitor shows where the game's picture is, the way any screenshot tool does.
It never touches the game itself.
"""
import ctypes
import struct
from ctypes import wintypes as w
from pathlib import Path

import cv2
import numpy as np

user, gdi, kernel = (ctypes.WinDLL(n, use_last_error=True) for n in ("user32", "gdi32", "kernel32"))
H = ctypes.c_void_p
WNDENUMPROC = ctypes.WINFUNCTYPE(w.BOOL, H, w.LPARAM)


def _f(dll, name, result, *args):
    f = getattr(dll, name)
    f.restype, f.argtypes = result, args
    return f


EnumWindows = _f(user, "EnumWindows", w.BOOL, WNDENUMPROC, w.LPARAM)
IsWindowVisible = _f(user, "IsWindowVisible", w.BOOL, H)
IsIconic = _f(user, "IsIconic", w.BOOL, H)
GetWindowThreadProcessId = _f(user, "GetWindowThreadProcessId", w.DWORD, H, ctypes.POINTER(w.DWORD))
GetClientRect = _f(user, "GetClientRect", w.BOOL, H, ctypes.POINTER(w.RECT))
ClientToScreen = _f(user, "ClientToScreen", w.BOOL, H, ctypes.POINTER(w.POINT))
GetDC = _f(user, "GetDC", H, H)
ReleaseDC = _f(user, "ReleaseDC", ctypes.c_int, H, H)
CreateCompatibleDC = _f(gdi, "CreateCompatibleDC", H, H)
CreateDIBSection = _f(gdi, "CreateDIBSection", H, H, H, w.UINT, ctypes.POINTER(H), H, w.DWORD)
SelectObject = _f(gdi, "SelectObject", H, H, H)
BitBlt = _f(gdi, "BitBlt", w.BOOL, H, *[ctypes.c_int] * 4, H, ctypes.c_int, ctypes.c_int, w.DWORD)
GdiFlush = _f(gdi, "GdiFlush", w.BOOL)
DeleteObject = _f(gdi, "DeleteObject", w.BOOL, H)
DeleteDC = _f(gdi, "DeleteDC", w.BOOL, H)
OpenProcess = _f(kernel, "OpenProcess", H, w.DWORD, w.BOOL, w.DWORD)
CloseHandle = _f(kernel, "CloseHandle", w.BOOL, H)
QueryFullProcessImageNameW = _f(kernel, "QueryFullProcessImageNameW", w.BOOL, H, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD))

try:   # real pixels, also with display scaling
    _f(user, "SetProcessDpiAwarenessContext", w.BOOL, H)(H(-4))
except AttributeError:
    user.SetProcessDPIAware()


class GrabError(RuntimeError):
    pass


def _exe(hwnd):
    """The program a window belongs to, or None."""
    pid = w.DWORD()
    GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    p = OpenProcess(0x1000, False, pid.value)      # PROCESS_QUERY_LIMITED_INFORMATION
    if not p:
        return None
    try:
        size = w.DWORD(1024)
        name = ctypes.create_unicode_buffer(size.value)
        return Path(name.value) if QueryFullProcessImageNameW(p, 0, name, ctypes.byref(size)) else None
    finally:
        CloseHandle(p)


def game_window():
    """{"hwnd", "exe", "at", "size", "minimized"} of the PoE2 window, or None when it is not running."""
    found = []

    def look(hwnd, _):
        if IsWindowVisible(hwnd):
            exe = _exe(hwnd)
            if exe and exe.name.lower().startswith("pathofexile"):
                r, p = w.RECT(), w.POINT(0, 0)
                GetClientRect(hwnd, ctypes.byref(r))
                ClientToScreen(hwnd, ctypes.byref(p))
                found.append({"hwnd": hwnd, "exe": exe, "at": (p.x, p.y), "size": (r.right, r.bottom), "minimized": bool(IsIconic(hwnd))})
        return True

    EnumWindows(WNDENUMPROC(look), 0)
    return max(found, key=lambda f: f["size"][0] * f["size"][1], default=None)


def _copy(x, y, width, height):
    """What the monitors show in that rectangle, as a BGRA array."""
    head = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
    bits, screen = H(), GetDC(None)
    dc = CreateCompatibleDC(screen)
    bmp = CreateDIBSection(dc, ctypes.create_string_buffer(head, 40), 0, ctypes.byref(bits), None, 0)
    try:
        if not bmp:
            raise GrabError("Windows gave no memory for a screenshot")
        old = SelectObject(dc, bmp)
        ok = BitBlt(dc, 0, 0, width, height, screen, x, y, 0x00CC0020)      # SRCCOPY
        GdiFlush()
        img = np.frombuffer((ctypes.c_ubyte * (width * height * 4)).from_address(bits.value), np.uint8).reshape(height, width, 4).copy()
        SelectObject(dc, old)
        if not ok:
            raise GrabError("Windows refused the screenshot (is the PC locked?)")
        return img
    finally:
        if bmp:
            DeleteObject(bmp)
        DeleteDC(dc)
        ReleaseDC(None, screen)


def grab(fallback=False, kind="png"):
    """The game window as PNG bytes (kind="ppm": as an uncompressed picture, much faster).

    With fallback, a missing game window gives the main monitor instead.
    """
    win = game_window()
    if win and win["minimized"]:
        raise GrabError("the game is minimized")
    if win and win["size"][0] >= 200:
        img = _copy(*win["at"], *win["size"])
    elif fallback:
        img = _copy(0, 0, user.GetSystemMetrics(0), user.GetSystemMetrics(1))
    else:
        raise GrabError("no Path of Exile 2 window found: is the game running?")
    if not img[::16, ::16, :3].any():
        raise GrabError("the game's picture comes out black: set the game to Windowed Fullscreen")
    img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
    return cv2.imencode(".png" if kind == "png" else ".bmp", img, [cv2.IMWRITE_PNG_COMPRESSION, 1] if kind == "png" else [])[1].tobytes()


def game_log():
    """The running game's LatestClient.txt, or the one in Steam's usual folder, or None."""
    win = game_window()
    folders = [win["exe"].parent] if win else []
    folders.append(Path(r"C:\Program Files (x86)\Steam\steamapps\common\Path of Exile 2"))
    return next((f / "logs" / "LatestClient.txt" for f in folders if (f / "logs" / "LatestClient.txt").exists()), None)
