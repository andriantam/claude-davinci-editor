# Edit file format

One JSON file, `edits/<name>/edit.json` in the cache. Paths may be absolute, start with `~`, or be
relative to the edit file.

**The one rule about time:** every time inside a scene is seconds *in that scene's own clip*, the same
clock as its transcript. Trimming a scene never shifts its text or cutaways off the words.

```json
{
  "title": "Launch reel",
  "canvas": [1080, 1920],
  "fps": 30,
  "color": "auto",
  "media": {
    "host1": {"path": "/footage/A001.MP4", "words": "words/host1.json", "voice": {"channel": "left"}},
    "aerial": {"path": "/footage/DJI_01.MP4"}
  },
  "styles": {
    "main":   {"font": "Montserrat-Medium", "size": 110, "y": 1385, "color": "#FAF7F0"},
    "label":  {"font": "Montserrat-Medium", "size": 36, "y": 1286, "tracking": 7},
    "number": {"font": "Montserrat-Medium", "size": 240, "y": 1300}
  },
  "shade": {"y": 1370, "height": 430, "opacity": 0.34},
  "scenes": [
    {"id": "hook", "clip": "host1", "in": 2.5, "out": 6.6},
    {"id": "size", "clip": "host1", "in": 9.1, "out": 13.2, "zoom": 1.15, "center": [0.5, 0.42],
     "cutaways": [{"clip": "aerial", "from": 10.9, "to": 13.2, "in": 1.0, "center": [0.6, 0.5]}]}
  ],
  "text": [
    {"scene": "hook", "style": "main", "text": "Don't miss this"},
    {"scene": "size", "from": 9.8, "lines": [
      {"style": "label", "text": "A GARDEN OF"},
      {"style": "number", "text": "1,200", "times": [10.7]}]}
  ],
  "end_card": {"clip": "aerial", "in": 0.2, "seconds": 2.8, "dim": 0.55,
               "lines": [{"style": "main", "text": "Book a viewing", "y": 900}]},
  "audio": {
    "music": {"path": "/music/track.mp3", "in": 30, "gain_db": -12},
    "sfx": [{"path": "/sfx/hit.mp3", "scene": "size", "at": 10.7, "gain_db": -20}],
    "loudness": -15
  }
}
```

| Part | Keys |
|---|---|
| top level | `title`, `canvas` [width, height], `fps`, `color`: `auto` (HDR when any clip is), `hdr` or `sdr` |
| `media.<key>` | `path`; `words` (transcript, written by `edit words`); `lut` (a key of `luts`, or a .cube path that ends in Rec.709); `voice.channel` `left`, `right` or `mix`; `voice.gain_db` (default: measured and levelled) |
| `scenes[]` | `id`, `clip`, `in`, `out`; optional `zoom` (1 fills the frame), `center` [x, y] from 0 to 1, `mute`, `cutaways` |
| `cutaways[]` | `clip`, `in` (start in the cutaway clip); `from`, `to` (in the scene's clip; default: the whole scene); `zoom`, `center` |
| `grade` | `exposure` (stops, -1 to 1), `contrast` (0.7 to 1.3) and `saturation` (0 to 1.5; 1 is unchanged), `white` (what a white object measured, as linear red, green, blue with green 1; `edit white` measures it), `correct` (share of that cast to remove, 0 to 1; default 0.6). Goes at the top level, on a media key, or on a scene, cutaway or end card. The nearest one wins, setting by setting |
| `stabilize` | How much camera shake to smooth, 0 (as filmed, the default) to 1. Goes in the same places as `grade`. Enlarges a shot by up to 15%, only as much as it needs. Shots that are already steady are left alone |
| `styles.<name>` | `font` (file name without ending, or a path; `face` picks one inside a .ttc), `size`, `y`, `x` (0 to 1), `color`, `tracking`, `shadow` (0 to 1), `reveal`, `count` |
| `text[]` | `scene`, `from`, `to`, `to_scene` (hold into a later scene); then `style` + `text`, or `lines[]` for several styles in one title |
| text line | any style key to override it, and `times`: one time per word, `null` for "find it in the speech". With `to_scene`, a time after the first scene's `out` is read on the later scene's own clip |
| `cutaway_ideas` | Written by `edit new --script`: clips that fit a scene, with the seconds to use (`in`, `to`) and `why` when the shoot is tagged. Ignored when rendering |
| `end_card` | `clip`, `in`, `seconds`, `dim`, `center`, `lines[]` |
| `audio` | `music` (`path`, `in`, `gain_db`, `duck`, `fade_out`), `voiceover` (`path`, `at` in finished-video seconds, `gain_db`), `sfx[]` (`path`, `scene` or `"end"`, `at`, `gain_db`, `seconds`), `clean_voice`, `loudness`, `true_peak` |

Sizes and `y` are pixels on a 1920-high upright canvas (1080-high for wide), scaled to other sizes. A `y` of 1.5 or
less is a share of the height. Still pictures work as clips.

`reveal`: `words` (each word appears as it is said), `fade` (the line together) or `none`.
With `words`, a number of 100 or more counts up while it is said. Turn that off with `"count": false`, for years or phone numbers.

Instagram and TikTok cover roughly the top 12% and bottom 18% of an upright video. Keep text out of those areas.
