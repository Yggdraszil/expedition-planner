#!/usr/bin/env bash
# Publish a new version of the Windows copy. Every running copy then offers it within ten minutes.
#   tools/release.sh 1.0.1 "What changed" "Another change"
# Commit the work first: this only adds the version bump, builds, pushes and makes the GitHub release.
set -euo pipefail
cd "$(dirname "$0")/.."
repo=Yggdraszil/expedition-planner
version=$1; shift
[[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ && $# -gt 0 ]] || { echo 'usage: tools/release.sh 1.0.1 "What changed" ...'; exit 1; }
[ -z "$(git status --porcelain)" ] || { echo "commit your changes first:"; git status --short; exit 1; }
[ -z "$(git tag -l "v$version")" ] || { echo "v$version exists already"; exit 1; }
python3 -I - "$version" "$@" <<'PY'
import json, pathlib, sys
p = pathlib.Path("changes.json"); h = json.loads(p.read_text()) if p.exists() else []
num = lambda v: tuple(map(int, v.split(".")))
if h and num(sys.argv[1]) <= num(h[0]["version"]): sys.exit("the version has to be higher than " + h[0]["version"])
p.write_text(json.dumps([{"version": sys.argv[1], "notes": sys.argv[2:]}, *h], indent=1, ensure_ascii=False) + "\n")
pathlib.Path("version.json").write_text(json.dumps({"version": sys.argv[1]}) + "\n")
PY
trap 'git checkout -q -- version.json changes.json 2>/dev/null || true' ERR
tools/build_windows.sh
python3 -I - <<'PY'
import hashlib, json, pathlib
d = pathlib.Path("windows-dist"); h = json.loads(pathlib.Path("changes.json").read_text())
(d / "latest.json").write_text(json.dumps({"version": h[0]["version"], "runtime": int((d / "Expedition planner/runtime.txt").read_text()),
    "sha256": hashlib.sha256((d / "update.zip").read_bytes()).hexdigest(), "history": h}, ensure_ascii=False))
(d / "notes.md").write_text("".join(f"- {n}\n" for n in h[0]["notes"]))
PY
cp "windows-dist/Expedition planner.zip" windows-dist/Expedition-planner.zip
git add version.json changes.json
git commit -qm "Release $version"
trap - ERR
git tag "v$version"
git push -q origin HEAD "v$version"
gh release create "v$version" -R "$repo" --title "$version" --notes-file windows-dist/notes.md \
  windows-dist/Expedition-planner.zip windows-dist/update.zip windows-dist/latest.json
