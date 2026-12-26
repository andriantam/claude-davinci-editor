# story.json

Paths are relative to the file. Times in `in` and `out` are seconds in the clip.

```json
{
 "title": "Name", "viewer": "...", "question": "...", "answer": "...", "idea": "...",
 "canvas": [1080, 1920], "fps": 30,
 "media": {"host": {"path": "/shoot/A.MOV", "words": "words/A.json"}, "land": {"path": "/shoot/DJI.MP4"}},
 "heard": {"desapak": "desa"},
 "hooks": [{"text": "...", "type": "regret", "score": {"felt": 2, "specific": 2, "open": 2, "true": 2, "quick": 1}}],
 "beats": [
  {"id": "hook", "part": "hook", "job": "want", "feel": "regret",
   "say": [{"clip": "host", "in": 4.7, "out": 9.86, "words": "Do you regret missing out on ...?"}],
   "breath": 0.9,
   "shots": [{"face": 0, "why": "A person asks us directly"}],
   "titles": [{"text": "MISSED IT?", "at": 0.1, "until": "end"}]},
  {"id": "cost", "part": "story", "link": "but", "job": "cost", "say": [], "shots": []}
 ],
 "reel": {"brand": {}, "grade": {}, "sfx": []}
}
```

| Part | Keys |
|---|---|
| top | `viewer`, `question`, `answer`, `idea`: all required. `hooks`: at least five candidates; the used one has `"used": true` |
| `media` | as in viral-property-reel: `path`, `words`, `channel`, `grade`. `sound`: a cleaned copy of the sound with the same timing |
| `heard` | misheard word: what was really said. Applies to checks and captions |
| `beats[]` | `id`, `part` (`hook`, `intro`, `story`, `cta`), `link` (`so`, `but`, `because`, `and`), `job`, `feel`, `say[]`, `breath` (seconds of quiet after it), `lead` (quiet before it), `shots[]`, `titles[]`, `answers: true` on the beat that answers the question |
| `say[]` | `clip`, `in`, `out`, `words` (exactly as said), `gap` before it inside the beat (0.35), `gain_db` |
| `shots[]` | `face: N` shows the person saying line N, in sync. Otherwise `clip` and `in`. `from`: when it starts, as seconds into the beat or `"0:word"` (line 0, that word), `+/-`. `why` is required. Camera and framing keys (`zoom`, `focus`, `moves`, `drift`, `grade`, `transition`, `stabilize`) go straight to the reel; `moves`, `drift` and `transition` also need `move_why` |
| `titles[]` | `text`, `at`, `until` (`"end"` is the end of the beat), any style key of the reel |
| `stacks[]` | big lettering built from the speech: `line` (which line of `say`), `rows`, and the block keys of `stacks` in reel-format.md. `from`, `until` and a row's `at` are times inside the beat. `shot` is the number of the shot in the beat. Turns captions off for the beat |
| `captions` | on a beat: `false` to leave them out |
| `reel` | anything else for reel.json. A `text`, `graphics` or `sfx` entry may use `"beat:cost"` as a time |
