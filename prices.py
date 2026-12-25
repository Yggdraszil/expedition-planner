"""Item prices in divines from poe.ninja's PoE2 economy pages, cached on disk for an hour."""
import json
import os
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SEED = ROOT / "data" / "prices_cache.json"
# On a read-only disk (the hosted planner) the cache lives in the temp folder, and the copy that
# was deployed is the fallback when poe.ninja cannot be reached.
CACHE = SEED if os.access(ROOT / "data", os.W_OK) else Path(tempfile.gettempdir()) / "expedition_prices_cache.json"
USER = ROOT / "data" / "user_prices.json"  # your own per-item prices; they win over poe.ninja
BASE = "https://poe.ninja/poe2/api"
TYPES = ["Currency", "Fragments", "Runes", "Essences", "UncutGems", "Expedition", "SoulCores", "Verisium",
         "Ritual", "Delirium", "Breach", "Abyss", "Idols", "LineageSupportGems"]
MAX_AGE = 3600


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "expedition-planner (local tool)"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())


def current_league():
    leagues = get(f"{BASE}/data/index-state")["economyLeagues"]
    for lg in leagues:
        if lg.get("indexed") and not lg.get("hardcore"):
            return lg["name"]
    return leagues[0]["name"]


def fetch():
    league = current_league()
    prices, rates = {}, {}
    for t in TYPES:
        q = urllib.parse.urlencode({"league": league, "type": t})
        d = get(f"{BASE}/economy/exchange/current/overview?{q}")
        lines = d.get("lines") or []
        if not lines:
            continue
        core = d["core"]
        rates = core.get("rates") or rates
        # Values are quoted in the page's primary currency; convert if that ever stops being divines.
        per_divine = 1.0
        if core.get("primary") != "divine":
            per_divine = next((l["primaryValue"] for l in lines if l["id"] == "divine"), None)
            if not per_divine:
                continue
        names = {i["id"]: i["name"] for i in d.get("items", [])}
        for l in lines:
            name = names.get(l["id"])
            if name and l.get("primaryValue") is not None:
                prices.setdefault(name.lower(), round(l["primaryValue"] / per_divine, 6))
    prices["divine orb"] = 1.0
    return {"league": league, "fetched": int(time.time()), "rates": rates, "prices": prices}


def user_prices():
    return json.loads(USER.read_text()) if USER.exists() else {}


def set_user_price(item, div):
    mine = user_prices()
    key = str(item).strip().lower()
    if not key:
        raise ValueError("no item name")
    if div is None or div == "":
        mine.pop(key, None)
    else:
        value = float(div)
        if value < 0:
            raise ValueError("price cannot be negative")
        mine[key] = value
    USER.write_text(json.dumps(mine, indent=1))


def load(force=False):
    """Cached prices, refreshed when older than an hour. Falls back to the old cache if poe.ninja fails."""
    source = CACHE if CACHE.exists() else SEED
    cached = json.loads(source.read_text()) if source.exists() else None
    out = cached
    if force or not cached or time.time() - cached["fetched"] > MAX_AGE:
        try:
            out = fetch()
            CACHE.write_text(json.dumps(out))
        except Exception as e:  # network down, API changed: keep working with what we have
            out = dict(cached or {"league": None, "fetched": 0, "rates": {}, "prices": {}}, error=str(e))
    return dict(out, user=user_prices())


if __name__ == "__main__":
    data = load(force=True)
    print(data["league"], len(data["prices"]), "prices", data.get("error", ""))
