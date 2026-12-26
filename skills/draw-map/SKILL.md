---
name: draw-map
description: Draw a map film of a real drive from one place to another - an illustrated 3D map with true roads, true turns, turn-by-turn cards, and live distance and minutes, ending on the whole route. Use whenever any video, reel or presentation needs a map, directions, a route, "how to get there", "X minutes from Y", a location or connectivity shot, or nearby places, including when another skill (viral-property-reel, standalone-video-editor, youtube-longform-editor, davinci-resolve-editor) reaches a map moment. Also use when the user says draw map.
---

# Draw map

One small settings file in, one finished clip out. Roads, buildings, water and the driving route are real (OpenStreetMap and
the OSRM router). The look is illustrated. Distance and minutes are the figures you read on Google Maps, because its traffic data is better.

Needs Blender 4.2 or later, ffmpeg and uv. Tested on Blender 5.3 on a Mac.

## Steps

`M` below is `uv run --no-project skills/draw-map/scripts/map.py`. Work in `.cache/edits/map-NAME/`.

**1. Pin the two ends.** Find each place on Google Maps in the browser and take latitude and longitude. The end is the door
a visitor uses, not the general pin: a pin for an airport or a mall often lands on the road outside, and the honest drive can be twice as long.

**2. Read the real figures.** Directions, by car, door to door. Note the distance, the minutes, the day and the time. Also set
"Depart at" to an ordinary weekday and note the range. If the user's script claims a shorter time, tell them, with both figures.

**3. Write `map.json`.**

```json
{"title": "D’Evia to Subang Airport",
 "from": {"name": "D’Evia Residences", "sub": "Kwasa Damansara", "at": [3.1665839, 101.5666978], "floors": 31},
 "to":   {"name": "Subang Airport", "sub": "Subang Skypark Terminal", "at": [3.1330527, 101.5532748], "kind": "airport"},
 "show": {"km": 9.9, "min": 19},
 "source": ["By car, Google Maps, 25 Dec 2026 around 5 pm.", "Usually 12 to 26 min at 10 am on a weekday. Traffic varies."]}
```

| Optional | Does |
|---|---|
| `from.floors`, `from.facing` | Draws an illustrative tower on the site, turned by that many degrees. Leave out for no tower |
| `to.kind: "airport"` | An aircraft takes off from the real runway at the end |
| `via: [[lat, lon]]` | Makes the drawn route follow Google's when they differ |
| `places: [{"name", "at"}]` | Names shown as the car passes, and at the end. Four at most |
| `turns: {"3": {"small": "..."}, "4": false}` | Rewords or drops a turn, by the number `check` prints |
| `canvas`, `fps`, `drive_seconds` | [1080, 1920], 60, and automatic. Wide screens put the panels on the left |
| `accent`, `building`, `fonts` | Route colour, building colour, and `bold`, `text`, `figures` font names |

**4. `M check map.json`.** Fetches the map once and lists every turn. Compare the list with Google's directions, turn by turn.
It stops if the drawn route and the shown distance differ by more than 6 percent: the two are then different drives.

**5. `M look map.json`.** One picture with every turn, the arrival and the close. Look at it properly: is the car visible, does
any label cover the building or the car, is each arrow the way the road really bends? Use `--at 4.2 6` for other moments.

**6. `M render map.json --draft`**, then `M verify map.json --draft`. Half size, half the frames. Watch it. Then render and
verify without `--draft`: about 8 to 10 minutes for 13 seconds. A stopped render carries on where it left off, and changing
only words or figures redraws nothing in 3D.

## Inside another video

- As its own scene: use the finished clip. It carries its own sound effects, no music, and peaks low enough to sit under a voice.
- Under the film's own type: `--clean` leaves only the map credit. Then add your own words.
- Match the film: same `canvas`, `fps`, `accent` and fonts. For a shorter slot set `drive_seconds`. Under about 5 seconds, show fewer turns.
- Cut in on the tower rising (0.2 s) and cut out after the closing figures have been readable for 2 seconds.

## Never

- Never copy, trace or film Google's map pictures. Read figures only.
- Never remove "Map data © OpenStreetMap contributors". The licence requires it.
- Never show minutes without saying when they were measured, and never round down to sound closer.
- Never present the tower as the real design. The clip says "Illustrative map and building": keep it.
- Never send a client's name or project to the map services. The scripts send coordinates only.

## Limits

Driving routes up to about 30 km across. Buildings standing over the route are left out and tall ones beside it are lowered, so
the line is always visible. New roads may be missing from OpenStreetMap: `check` and Google's list will disagree, and `via` cannot
fix a road that is not there. Turn wording is worked out from the road's shape: read it before rendering.
