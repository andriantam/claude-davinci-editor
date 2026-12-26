# Plan file

One JSON file describes a whole film. Keep it in `.cache/edits/NAME/plan.json`. Relative paths start at the
plan's folder. **Every moment is in seconds of the clip it belongs to**, so trimming a part never shifts
its cutaways or titles.

```json
{
  "title": "Example Residence - English",
  "project": "Example Residence",
  "resolve_project": "Example Residence",
  "size": [3840, 2160],
  "fps": 30,
  "host": {"name": "Host Name", "contact": "+60 12 345 6789", "from": "welcome"},
  "brand": {
    "logo": {"path": "/brand/logo.png", "ZoomX": 0.05, "ZoomY": 0.05, "Pan": 1707, "Tilt": 480},
    "intro": {"path": "/brand/intro.mov", "in": 0, "seconds": 7, "gain_db": -10}
  },
  "effects": {"chapter": "/sfx/swoosh.mp3"},
  "grade": {"exposure": 0.35, "contrast": 1.1, "saturation": 1.25},
  "media": {"t12": "/shoot/MVI_0012.MP4", "pool": "/shoot/MVI_0040.MP4"},
  "words": {"t12": "/index/words/t12.json"},
  "fixes": [["exampel", "Example"]],
  "parts": [
    {"id": "hook", "clip": "t12", "in": 4.2, "out": 19.8,
     "covers": [{"clip": "pool", "at": 7.5, "seconds": 2.5, "in": 3.0}]},
    {"id": "sting", "intro": true},
    {"id": "welcome", "clip": "t12", "in": 31.0, "out": 48.5},
    {"id": "location", "chapter": "Location", "clip": "t12", "in": 60.0, "out": 78.0}
  ],
  "lists": [
    {"heading": "3 Hits", "from": "hit1", "to": "hit3",
     "items": [{"text": "1. Freehold", "part": "hit1", "at": 12.4}, {"text": "2. Low density", "part": "hit2"}]}
  ],
  "labels": [{"part": "layout", "at": 90.0, "seconds": 5, "lines": ["Type B", "958 sf", "3R 2B"]}]
}
```

| Field | Meaning |
|---|---|
| `project` | Second line of every chapter title |
| `resolve_project` | The Resolve project that must be open. Default: `project` |
| `host.from` | The part where the contact block appears; it stays to the end |
| `host.mic` | The side of the presenter's own microphone, `left` or `right`. Every part plays it on both sides. Without it, the clear takes decide for the doubtful ones |
| `brand.logo` | Path, plus any Resolve transform values. From the first frame to the last |
| `brand.intro` | The logo film: `path`, `in`, `seconds`, `gain_db`. Its sound is placed switched off, because it usually has music; `"sound": true` keeps it on |
| `grade` | Optional light grade for the shoot's HDR clips: `exposure` -1 to 1, `contrast` 0.7 to 1.3, `saturation` 0 to 1.5. Stock in another format is left alone |
| `media` | A short key for every file used |
| `words`, `fixes` | Transcripts for subtitles, as `[[word, start, end], ...]` or `{"words": [...]}`, and misheard words with their correction. A correction may replace several words |
| `parts[]` | In film order. `id`, `clip`, `in`, `out`. Optional: `chapter`, `covers`, `zoom`, `center`, `mic` (`left` or `right` for a part with another speaker; `both` only when two hosts are seen talking to each other), `tour` (a long take that needs no cutaways), `frames` (framings that change during the part: `[{"at": 56.4, "zoom": 1.25, "center": [0.6, 0.46]}]`, with `at` in the clip's seconds, best under a cutaway) |
| `parts[].intro` | Plays `brand.intro` here instead of a clip |
| `covers[]` | A cutaway: `clip`, `at` (moment in the presenter's clip), `seconds`, `in` (start in the cutaway). `sound`: `true` or a volume in dB to hear it. It may run on into the next part. Let neighbouring cutaways meet: less than 0.6 s of the presenter between two looks like a mistake |
| `lists[]` | Lines that build up on the right. Each item appears at `part` and `at`; all leave when part `to` ends. Up to 3 items |
| `labels[]` | A block of text on the right for a few seconds |

There is no `music` field. A plan that has one is refused until the user has asked for music.

Colour: HDR clips get a conversion LUT on their first node so they look normal on the Rec.709 timeline, with
`grade` built into it. It is a starting point for the colourist, not a finished grade.
