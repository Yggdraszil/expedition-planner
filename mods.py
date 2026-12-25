"""The two map modifiers a route depends on, read from the list beside the open overlay map."""
import os
import re
import shutil
import subprocess

import cv2
import numpy as np


def read(img):
    """{"range": %, "radius": %}: increased Explosive Placement Range and Explosive Radius (0 when the
    list has no such line), or None when there is no list to read."""
    if not shutil.which("tesseract") or abs(img.shape[1] / img.shape[0] - 16 / 9) > 0.02:
        return None
    if img.shape[0] != 1440:
        img = cv2.resize(img, (2560, 1440), interpolation=cv2.INTER_AREA)
    part = img[262:1000, 1890:2560].astype(np.int16)
    text = np.clip((part[:, :, 0] - 60) * 1.6, 0, 255).astype(np.uint8)
    text[part[:, :, 0] - part[:, :, 2] < 18] = 0                      # the list is lavender
    lines = cv2.morphologyEx((text > 90).astype(np.uint8), cv2.MORPH_OPEN, np.ones((1, 28), np.uint8))
    text[cv2.dilate(lines, np.ones((3, 3), np.uint8)) > 0] = 0         # underlined words
    big = cv2.resize(255 - text, None, fx=2.5, fy=2.5, interpolation=cv2.INTER_CUBIC)
    big = cv2.copyMakeBorder(big, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
    try:
        out = subprocess.run(["tesseract", "stdin", "stdout", "--psm", "6", "-l", "eng"], input=cv2.imencode(".png", big)[1].tobytes(),
                             capture_output=True, timeout=15, env={**os.environ, "OMP_THREAD_LIMIT": "1"}).stdout.decode(errors="replace")
    except (OSError, subprocess.SubprocessError):
        return None
    if len(re.findall(r"(?i)increased|monsters|players|area", out)) < 5:
        return None
    found = {"range": 0, "radius": 0}
    for line in out.splitlines():
        m = re.search(r"(?i)(\d{1,3})\s*%\s*increased\s+exped\w*\s+explos\w*\s+(placement|radius)", line)
        if m:
            found["range" if m.group(2).lower() == "placement" else "radius"] += int(m.group(1))
    return found
