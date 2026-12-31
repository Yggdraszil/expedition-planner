#!/usr/bin/env bash
# Assemble the hosted copy of the planner in vercel-dist/ (see README, "Hosted copy").
# Only what the hosted copy needs goes in: no run log, no screenshots, no pyproject.
set -euo pipefail
cd "$(dirname "$0")/.."
out=vercel-dist
keep=$(mktemp -d)
[ -d "$out/.vercel" ] && cp -r "$out/.vercel" "$keep/"      # the link to the Vercel project
rm -rf "$out"
mkdir -p "$out/api" "$out/lib/data" "$out/public"
[ -d "$keep/.vercel" ] && cp -r "$keep/.vercel" "$out/"
rm -rf "$keep"

cp server.py detect.py walls.py mods.py reach.py book.py glyphs.py prices.py screen.py "$out/lib/"
cp -r templates "$out/lib/templates"
cp data/recipes.json data/glyphs.json data/verisium_rolls.json "$out/lib/data/"
for f in user_recipes.json prices_cache.json; do [ -f "data/$f" ] && cp "data/$f" "$out/lib/data/"; done
cp static/index.html static/planner.js static/routing.js static/inter.woff2 static/inter-LICENSE.txt "$out/public/"
cp samples/map1.png "$out/public/sample.png"

cat > "$out/api/index.py" <<'PY'
"""Vercel entry point: every /api/* request comes here (see vercel.json)."""
import os
import sys
from urllib.parse import parse_qsl, urlencode, urlsplit

os.environ.setdefault("EXPEDITION_HOSTED", "1")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))

from server import Handler  # noqa: E402


class handler(Handler):
    def _original_path(self):
        # The rewrite passes the requested path along as ?__p=..., in case the function is
        # handed its own path (/api/index) instead of the one the browser asked for.
        query = parse_qsl(urlsplit(self.path).query, keep_blank_values=True)
        asked = [v for k, v in query if k == "__p"]
        if asked:
            rest = [(k, v) for k, v in query if k != "__p"]
            self.path = "/api/" + asked[0] + ("?" + urlencode(rest) if rest else "")

    def do_GET(self):
        self._original_path()
        super().do_GET()

    def do_POST(self):
        self._original_path()
        super().do_POST()
PY

cat > "$out/vercel.json" <<'JSON'
{
  "$schema": "https://openapi.vercel.sh/vercel.json",
  "rewrites": [{ "source": "/api/(.*)", "destination": "/api/index?__p=$1" }],
  "regions": ["fra1"],
  "functions": { "api/index.py": { "maxDuration": 60, "includeFiles": "lib/**" } }
}
JSON
printf 'numpy==2.5.5\nopencv-python-headless==5.1.0.95\n' > "$out/requirements.txt"
echo 3.13 > "$out/.python-version"
echo "Built $out: $(du -sh "$out" | cut -f1)"
