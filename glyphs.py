"""What each rune's glyph looks like, learnt from book rows whose reward was in the dictionary.

data/glyphs.json maps a rune name to a few 24x24 glyph bitmaps (as hex). With enough of them
learnt, a reward that is not in the dictionary can still be read rune by rune.
"""
import json
from pathlib import Path

import cv2
import numpy as np

STORE = Path(__file__).resolve().parent / "data" / "glyphs.json"
KEEP = 5       # samples kept per rune
SURE = 0.62    # a match at or above this is trusted


def _load():
    return json.loads(STORE.read_text()) if STORE.exists() else {}


def _pack(glyph):
    return np.packbits(glyph > 127).tobytes().hex()


def _unpack(text, side):
    bits = np.unpackbits(np.frombuffer(bytes.fromhex(text), np.uint8))[:side * side]
    return (bits.reshape(side, side) * 255).astype(np.uint8)


def _score(a, b):
    """Best normalised correlation of two glyphs over shifts of up to 2 px."""
    padded = cv2.copyMakeBorder(a, 2, 2, 2, 2, cv2.BORDER_CONSTANT, value=0)
    return float(cv2.matchTemplate(padded, b, cv2.TM_CCOEFF_NORMED).max())


def classify(glyph, store=None):
    """-> (rune name or None, score, runner-up score)"""
    store = _load() if store is None else store
    side = glyph.shape[0]
    ranked = sorted(((max(_score(glyph, _unpack(s, side)) for s in samples), name)
                     for name, samples in store.items() if samples), reverse=True)
    if not ranked:
        return None, 0.0, 0.0
    return ranked[0][1], ranked[0][0], ranked[1][0] if len(ranked) > 1 else 0.0


def read_runes(glyph_list):
    """Rune names for a row, or None when any glyph is unknown or ambiguous."""
    store = _load()
    names = []
    for glyph in glyph_list:
        if glyph is None:
            return None
        name, score, second = classify(glyph, store)
        if name is None or score < SURE or score - second < 0.05:
            return None
        names.append(name)
    return names


def learn(glyph_list, runes):
    """Remember these glyphs as these runes. Skipped when a glyph already clearly reads as
    another rune, so one outdated dictionary entry cannot poison the store."""
    store = _load()
    for glyph, rune in zip(glyph_list, runes):
        if glyph is None:
            return False
        name, score, _ = classify(glyph, store)
        if name is not None and name != rune and score >= 0.8:
            return False
    changed = False
    for glyph, rune in zip(glyph_list, runes):
        samples = store.setdefault(rune, [])
        packed = _pack(glyph)
        if packed in samples:
            continue
        if samples and max(_score(glyph, _unpack(s, glyph.shape[0])) for s in samples) > 0.93:
            continue  # nothing new to learn from a near-identical sample
        if len(samples) < KEEP:
            samples.append(packed)
            changed = True
    if changed:
        try:
            STORE.write_text(json.dumps(store, indent=0, sort_keys=True))
        except OSError:
            pass  # read-only disk (the hosted planner): nothing is learnt there
    return True
