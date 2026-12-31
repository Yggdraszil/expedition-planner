# Expedition planner

Local web page that reads a Path of Exile 2 overlay-map screenshot, finds the
remnants, chests and map outline, and lets you note each remnant's rune
combinations.

    uv run python server.py        # http://127.0.0.1:8765

It normally runs as a systemd user service that starts at login
(`~/.config/systemd/user/expedition-planner.service`):

    systemctl --user restart expedition-planner     # after changing server code
    journalctl --user -u expedition-planner -f      # its log

Super+M (bound in `~/.config/hypr/hyprland.lua`) runs `tools/capture.py`, which screenshots
the game's monitor and sends it to the open page: an overlay map becomes the layout, a
Runeshape Combinations book fills the selected remnant. The reach and blast
of a charge come from the map's modifier list (`mods.py`): 152 px and 40 px, measured upright, times
the map's increased placement range and explosive radius. While an explosive is
ready to place, Live also measures the green blast circle itself (`ring.py`). The overlay map is drawn tilted, so one
pixel up or down counts as 1.25 (`TILT` in `static/routing.js` and `reach.py`).

- `detect.py`: template matching for icons, colour threshold for the outline.
- `templates/`: icon templates, cut from `samples/map1.png` by `tools/build_templates.py`.
- `static/index.html`: the page.
- `static/planner.js`: route, reward picks and reroll advice. Settings > Style switches between
  "Fubgun" (default: longest rewards, reroll short remnants) and highest estimated value.
- `data/verisium_rolls.json`: what Liquid Verisium really gave, read from videos. A reroll is
  valued at the average of these; add entries and the advice follows.

## Live mode (local and Windows copy)

The **Live** button makes the server watch the game window (`live.py`, about 3 grim pictures a
second; it never sends anything to the game). Open the overlay map once per map; after that:

- `bar.py` reads the rune bars floating over remnants. A partly filled bar gives the *possible*
  rewards (dotted pill: a superset, from the dictionary minus `data/never_offered.json`); a full
  bar is the reward picked in game while the Liquid Verisium icon is above it, and a reroll once
  that icon is gone (for a second, with the whole bar in view).
- `whole.py` checks that all of the overlay map can be seen: where its walls run into the screen
  edge, the modifier list or the bottom bar, the page asks to move the map to the middle, and takes
  it once nothing is cut off ("Use it anyway" skips this). What stays put while the map is dragged
  is scenery. A cut-off layout in use is replaced by the first whole picture, entries kept.
- `walls.py` reads the walls: thin lines, bluer than the ground beside them. In the game each is a
  closed curve, so loose ends (under an icon, a label, fire) are joined, and walls a later picture
  shows are added until the first charge is placed; a route in the reroll phase is planned again.
- The detonator (the route's start) is found by its plunger, or by its box and yellow X when the
  Checkpoint label covers the plunger. Without it only the way to the first remnant is not counted.
- An open Runeshape Combinations book replaces the possible rewards with the exact ones.
- The remnant is found by fitting the minimap's icons and walls (or the open overlay map) onto the
  layout, plus the bar's place on screen. When that is not certain the page asks, in large type.
- `area.py` reads the area from the game's own log (`LatestClient.txt`): pictures are only taken in
  Grand Expedition maps (`ExpeditionLogBook_*`), and the seed tells one map from the next. It also
  reads the number of charges left from the box above the explosive.
- Nothing is read while the pause menu is open (an open book pauses the game too, but is read).

A live map goes through phases, shown in the strip above the map. They move on by themselves:

1. **setup**: map, charges, and one charge's reach (from the map's modifier list).
   Opening a book or passing two remnants also ends it; without the list the base reach counts.
2. **read**: collects every remnant's rewards; no route yet.
3. **reroll**: the route is shown and planned again after each reroll. Remnants and reach are fixed;
   newly seen walls (or the detonator, if it was missing) still count.
4. **placing**: starts when the charge count drops. The route is locked (also over a page reload);
   later rerolls are noted, and only "Plan again" changes it.
5. **fight**: when the objective changes from "Place Explosives & Activate the Detonator" to
   "Map Completed" (that is the detonation), no more pictures are taken until the next map.

Frames it acted on or could not place are kept in `data/live/<start time>/` with `log.jsonl`
(at most 1.5 GB, oldest sessions deleted first) for tuning. It stops 90 s after the page is closed.

## Windows copy

`tools/build_windows.sh` packs the full local version, Live included, as `windows-dist/Expedition planner.zip`:
unpack it and double-click `Start planner.bat`, nothing gets installed (it brings its own Python and tesseract).
`tools/install.ps1` does that in one line of PowerShell (its first lines have the command) and adds a desktop shortcut.

- `screen_win.py` replaces hyprctl and grim: it finds the game by its program name and copies that part of the
  screen. The game has to run in Windowed Fullscreen (or windowed), not covered by another window.
- `start_windows.py` starts the server on port 8765 and opens the page. It also works around OpenCV and
  tesseract not opening files in folders with accented letters. Messages go to `app/data/planner.log`.
- Live frames are kept in `app/data/live/`, at most 400 MB. That folder and the log are what to ask for when
  something goes wrong.
- Updates: `updater.py` looks at the newest GitHub release every ten minutes and the page shows a strip with
  the changes and **Update now**. The new files are checked, `launcher.py` swaps them in and restarts the planner,
  and puts the old ones back if the new version does not start. Own prices, recipes and learnt glyphs stay.
- To publish a version: commit, then `tools/release.sh 1.0.1 "What changed"`. A new Python or tesseract does
  not fit in an update: raise the number in `runtime.txt` (in `tools/build_windows.sh`) and the page links the whole zip.
- Live works at any Map Zoom, but needs the game's Map Transparency at 100%;
  `tools/map_settings.ps1` sets it (and Map Zoom 100%) while the game is closed.
- When Live does not work there: `tools/diagnose.ps1` (its first lines have the command to paste) checks every step.
- Tested under Wine only (saved frames give the same results as on Linux).
- Live works on 2560x1440 and 1920x1080 (other pictures are scaled to 1440 px tall). At 1080p the books are read from the
  picture as it is and, where a row does not fit the dictionary, enlarged as well (`book.read_well`); some letters are not
  scaled copies of the larger ones (`goal_place_1080.png`, the "GAME PAUSED" strip). Checked on 15 screenshots of a friend's
  game (`samples/friend1080/`, not in git), all with the overlay map open. Not checked at 1080p: the corner minimap,
  "Map Completed", the pause menu, the blast circle.

## Hosted copy

`tools/build_vercel.sh` assembles a copy for Vercel in `vercel-dist/` (deploy from that folder
with `npx vercel deploy --prod`). It is the same code in "hosted" mode (`VERCEL` or
`EXPEDITION_HOSTED` set, and in the page any address that is not this PC, or `?hosted=1`):

- Nothing is saved on the server: recipes and prices people add stay in their browser, and
  there is no run log, capture key or game-window grab. "Read book from screen" uses the
  browser's screen sharing instead.
- No tesseract there, so `/api/book` returns the rows' text lines as pictures, the page reads
  them with tesseract.js, and `/api/book/finish` looks the rewards up.
- Uploads over 4 MB (Vercel's limit is 4.5 MB) go in two steps: a lossy copy to `/api/locate`,
  which answers with a mask of the parts that matter, then the original with the rest painted
  black (`/api/detect?masked=1`). A lossy copy alone loses the detonator.

## Calibration (2026-12-28, five timed maps)
From the detonator to leaving with the loot, and the Divine Orbs picked up (layouts in `~/Documents/expedition-maps/`):

| map | remnants | waves | time | Divine Orbs | of these planned as rewards |
|---|---|---|---|---|---|
| 1 | 9 | 43 | 4:44 | 4 | 0 |
| 2 (route rebuilt) | 6 | 30 | 3:41 | 3 | 1 |
| 3 | 8 | 38 | 4:28 | 4 | 0 |
| 4 | 9 | 44 | 4:19 | 3 | 2 |
| 5 | 7 | 34 | 3:37 | 1 | 0 |

- `waveSec` 20 -> 4: time = 92 s + 4.2 s (+-1.6) per wave.
- `divPerHour` 3 -> 20: 3 raw divines per map, about 9 minutes per map from the game's log. Entry costs and other loot are left out.
- `mapLootDiv` 4 -> 4.7: monsters dropped 2.4 divines and about 0.9 div of other currency (inventory pictures of maps 2 to 5) per map,
  where the plans at 4 said 2.8. With 12 orbs in all this is good to about +-30%.
- Not changed: every map is taken to hold the same monster loot. A fixed value per loot unit fitted these five maps a little
  better, but five maps cannot settle it.
