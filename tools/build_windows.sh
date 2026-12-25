#!/usr/bin/env bash
# Pack the planner for Windows as a zip that needs no installation (see README, "Windows copy").
# Downloads are kept in build-cache/. Needs: curl, uvx, 7z, zip, and tesseract's eng.traineddata.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=3.13.14
TESS=5.5.6.20261219
cache=build-cache; out=windows-dist/"Expedition planner"
mkdir -p "$cache"
[ -f "$cache/py-$PY.zip" ] || curl -fL -o "$cache/py-$PY.zip" "https://www.python.org/ftp/python/$PY/python-$PY-embed-amd64.zip"
[ -f "$cache/tess-$TESS.exe" ] || curl -fL -o "$cache/tess-$TESS.exe" "https://github.com/tesseract-ocr/tesseract/releases/download/${TESS%.*}/tesseract-ocr-w64-setup-$TESS.exe"
[ -d "$cache/wheels" ] || uvx pip download -q --only-binary=:all: --platform win_amd64 --python-version 3.13 --no-deps -d "$cache/wheels" numpy==2.5.5 opencv-python-headless==5.1.0.95

rm -rf windows-dist
mkdir -p "$out/python/site-packages" "$out/app/data" "$out/app/tesseract/tessdata" "$out/app/samples"
7z x -y -o"$out/python" "$cache/py-$PY.zip" > /dev/null
for w in "$cache"/wheels/*.whl; do 7z x -y -o"$out/python/site-packages" "$w" > /dev/null; done
printf 'python313.zip\n.\nsite-packages\n..\\app\n' > "$out/python/python313._pth"
7z x -y -o"$out/app/tesseract" "$cache/tess-$TESS.exe" tesseract.exe '*.dll' tessdata/configs > /dev/null
rm -rf "$out/app/tesseract/\$PLUGINSDIR"
cp /usr/share/tessdata/eng.traineddata "$out/app/tesseract/tessdata/"

cp server.py detect.py walls.py whole.py mods.py reach.py ring.py book.py bar.py area.py glyphs.py prices.py live.py \
   screen.py screen_win.py start_windows.py updater.py version.json "$out/app/"
cp -r templates static "$out/app/"
cp samples/map1.png samples/book1.png "$out/app/samples/"
# Only the dictionaries go along: no run log, live frames, screenshots or own prices.
for f in recipes glyphs verisium_rolls never_offered prices_cache; do
  [ -f "data/$f.json" ] && cp "data/$f.json" "$out/app/data/"
done
# Recipes added in the page here become part of the dictionary there, so his own stay his own.
.venv/bin/python - "$out/app/data/recipes.json" <<'PY'
import json, sys
import server
book = json.loads(server.RECIPES.read_text())
book["recipes"] = [{k: v for k, v in r.items() if k != "user"} for r in server.load_recipes()]
open(sys.argv[1], "w").write(json.dumps(book))
PY
cp launcher.py "$out/"
echo 1 > "$out/runtime.txt"      # raise it when python or tesseract changes: updates cannot carry those
printf '%s\r\n' '@echo off' 'title Expedition planner' 'cd /d "%~dp0"' \
  'if not exist "python\python.exe" (' '  echo Unpack the whole zip first, then start this file from the unpacked folder.' '  pause' '  exit /b' ')' \
  '"python\python.exe" -X utf8 launcher.py' 'if errorlevel 1 pause' > "$out/Start planner.bat"
(cd "$out/app" && zip -qr ../../update.zip . -x "tesseract/*" "samples/*" "data/prices_cache.json")
(cd windows-dist && zip -qr "Expedition planner.zip" "Expedition planner")
du -sh "$out" "windows-dist/Expedition planner.zip"
