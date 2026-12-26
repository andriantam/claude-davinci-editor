# reel.json

Paths are relative to the file. Positions are shares of the frame, 0 to 1, from the top left. Sizes are pixels on a 1080-wide canvas.

**Times** are seconds in the finished reel, or: `"b12"` (beat), `"bar3"`, `"v1:forest"` (when the word is said), `"v1:the#2"`,
`"v1:gallery.end"`, `"v1.start"`, `"s3.end"`. Add `+0.1` or `-0.2`. End with `~` to snap to the nearest beat.
A word that is not heard is an error, so a title can never drift from the speech.

```json
{
 "title": "Project", "canvas": [1080, 1920], "fps": 60, "stabilize": 0.8,
 "brand": {"accent": "#19B5E8", "accent2": "#0A3F9E", "alert": "#E3211C", "display": "DIN Condensed Bold"},
 "grade": {"contrast": 1.1, "saturation": 1.15},
 "media": {"host": {"path": "/shoot/A001.MOV", "words": "words/host.json", "channel": "left"},
           "land": {"path": "/shoot/DJI_01.MP4"}},
 "music": {"path": "music/song.mp3", "bpm": 125.0, "first_beat": 0.22, "hit": 38.6, "lands": "reveal.start",
           "drops": [{"from": "v4:this", "to": "v4:urban"}]},
 "voice": [{"id": "v1", "clip": "host", "in": 12.4, "out": 16.1, "at": 0.0},
           {"id": "v2", "clip": "host", "in": 31.0, "out": 34.2, "gap": 0.2}],
 "shots": [
  {"id": "hook", "clip": "host", "sync": "v1", "end": "v1:but-0.1", "transition": "pull",
   "moves": [{"at": "v1:one-0.03", "zoom": 1.5}, {"at": "v1:location-0.03", "zoom": 1.0}]},
  {"id": "reveal", "clip": "land", "in": 3.0, "beats": 8, "speed": 0.5, "transition": "pullpush"}],
 "text": [
  {"text": "LOCATION", "at": "v1:location", "shot": "hook", "style": "hero", "behind": true, "x": 0.5, "y": 0.26, "size": 380},
  {"text": "1,200", "at": "v2:twelve", "style": "number", "y": 0.24},
  {"text": "Artist's impression", "at": "reveal.start", "until": "reveal.end", "style": "note", "y": 0.78}],
 "captions": [{"voice": "v2", "from": "v2:homes", "fix": {"pj": "PJ"}}],
 "graphics": [
  {"type": "towers", "shot": "reveal", "at": "b9", "ground": [[0.1,0.9],[0.9,0.9],[0.75,0.7],[0.25,0.7]], "ground_m": [180, 140],
   "buildings": [{"x": 20, "y": 60, "w": 34, "d": 26, "floors": 40}]}]
}
```

The music's lift can land on a voice word or a number of seconds. If it should land on a shot, give that shot a `start` tied to a word, and use the same word.

| Part | Keys |
|---|---|
| `media.<key>` | `path` (video, picture or sound), `words`, `channel` (`left` or `right` when two microphones share a track), `grade`. HDR footage is converted to ordinary colour |
| `voice[]` | `id`, `clip`, `in`, `out` (clip seconds), then `at`, or `gap` after the previous line; `gain_db` |
| `shots[]` length | `start` (default: where the last ended), then `end`, `dur` or `beats` |
| `shots[]` picture | `clip`, `in`; `sync` (voice id: keeps lips matched, also across cutaways); `zoom`, `focus` [x, y] (framing at full quality); `speed` (number, or `{"fast","slow","ease"}`), `freeze` `{"at","dur"}`, `smooth`, `stabilize`, `grade` (as in the standalone editor) |
| `shots[]` camera | `moves[]`: `at`, `zoom`, `x`, `y` (share of the frame), `roll`, `dur` (0.5), `ease` (`out`, `in`, `inout`, `back`, `linear`); `drift` `{"zoom": % per s, "x", "y", "roll"}`; `hits[]`; `anchor` |
| `shots[].transition` | How this shot arrives, and how the one before leaves: a name, or `{"type","leave","enter","amount","flash"}`. On the first shot it shapes the opening move |
| `shots[].relight` | `at`, `dur`, `to` (`night`, `golden`), `horizon`, `city`, `interior`, `lights` [[x, y, size]] |
| `text[]` | `text`, `at`, `until` (default: end of the shot), `style` (`hero`, `accent`, `alert`, `light`, `bold`, `caption`, `number`, `note`); any of `size`, `x`, `y`, `align` (`l`, `c`, `r`), `tilt`, `color`, `color2`, `font`, `tracking`, `depth`, `shadow`; `reveal` (`cascade`, `slam`, `flicker`, `rise`, `count`, `fade`, `none`), `stagger`, `out` (`fade`, `cut`) |
| text in the scene | `shot`, and `space: "scene"`, `behind: true` (behind the person) or `quad` (four corners on a floor or wall: top left, top right, bottom right, bottom left). Positions are where it sits when it appears, on the shot before camera moves |
| `captions[]` | `voice`, `from`, `to`, `max` words, `chars`, `y`, `fix` {heard: shown} |
| `graphics[]` builds | `towers`: `ground` (near left, near right, far right, far left), `ground_m`, `buildings[]` (`x`, `y`, `w`, `d` in metres from near left, `floors`, `tone`), `dur`, `stagger`, `sun`, `fov`, `haze`. `grow`: `image` (same view, see-through where unchanged), `quad`, `blocks`, `dur` |
| `graphics[]` in the scene | `route`: `points`, `from`, `to`, `dur`. `pin`: `point`, `label`. `rings`: `point`, `rings` [[radius, label]], `squash` |
| `graphics[]` on screen | `card`: `rows` [[label, value]]. `bars`, `trend`: `values`, `labels`, `title`, `source` (required), `unit`, `prefix`. Place with `x`, `y`, `w`, `h` |
| sound | `auto_sfx` (on), `sfx_db`, `sfx[]`: `kind` (`whoosh`, `boom`, `riser`, `tick`, `thud`, `chime`, `rumble`) or `path`, with `at`, `gain_db`. `music.duck_db` (8), `gain_db`, `fade_out`; `loudness` (-14) |

## Stacks: speech as big lettering

`stacks[]` builds what is said as a block of rows, each word landing on its own sound. This is the default way to put words on screen. Captions are for what no stack covers.

```json
{"voice": "v1", "from": "v1:do", "until": "v1:successful-0.05", "x": 0.5, "y": 0.19, "w": 0.58, "behind": true, "shot": "hook",
 "rows": [{"text": "do you", "look": "small", "align": "l"},
          {"text": "regret", "look": "alert", "dx": 0.05, "align": "l", "hit": "boom"}]}
```

| Key | Meaning |
|---|---|
| block | `voice`, `from`, `until`; `x` centre, `y` top of the first row, `w` width of the block; `shot`; `behind: true`; `pinned: true` fixes it to the scene; `yaw`, `pitch`, `roll` turn it in 3D; `quad` lays it on the ground (far left, far right, near right, near left) |
| row | `text`; `look`: `small`, `punch` (sans), `key` (white serif italic), `accent`, `alert` (the same with a gradient). Each has its own size and never passes 0.64 of the frame; `size` changes it, `w` sets an exact width; `align` `l`, `c`, `r`; `dx`; `gap` above it (negative tucks it in); `color`, `color2`; `hit`: a sound as it lands; `at` when the words are not speech |

Finding positions: `reel.py look reel.json --at reveal.start+0.6`, open the picture, and read the share of width and height.
Shots are drawn separately and kept in `work/`. Changing one title redraws only its own shot.
