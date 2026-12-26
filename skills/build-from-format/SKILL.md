---
name: build-from-format
description: Build a finished video from the user's own footage folder in a format that study-format has learned. Watches and listens to every clip, tags what each one shows so that a word in the story finds its picture (say "bus" and every bus shot is indexed with its seconds), finds the story, plans composition, b-roll, sound, text, maps and pacing by the format's rules, cuts, renders, and checks the result against the videos it was learned from. Use when the user says "build my vlog from this folder", "make a video based on what you studied", "use the travel vlog format on my footage", or asks to index, tag or search footage by what it shows. If the format has not been studied yet, run study-format first.
---

# Build from a format

You are the editor. The format says how this kind of film works; the footage says what this one is about. When they disagree, the footage
wins: never force a story that was not filmed.

`E` below is `.venv/bin/resolve-editor`, run in the project folder.

## 1. The format

`E format list`. Read that format's `format.md` in full, then its `compare.md`. Not named: use the one that fits the request, and say which.
None fits, or it is "NOT written up yet": do that first with the study-format skill.

## 2. Watch and tag everything

```bash
E footage scan "/the/folder" --name SHOOT --language en      # speech, sizes, picture sheets
E footage tag SHOOT                                          # what every clip shows, every two seconds
```

Both can take minutes for a big folder: run them in the background. Both carry on where they stopped, and pick up clips added later.
The folder is only read. Nothing is renamed, moved or written there.

**Then look at every sheet yourself**, with `tags.md` (the shoot by subject) beside it. The computer knows a bus from a car; it does not know a
goodbye, your friend's name, the bus stop in the story, or which shot is beautiful. Write down what it missed or got wrong:

```json
{"img-2042": [{"from": 1, "to": 4, "tags": ["bus", "feeder bus", "junction"], "shot": "wide", "note": "MRT bus turning, sharp"},
              {"not": ["train"]}]}
```

```bash
E footage tag SHOOT --looked tags.json          # kept for good; tagging again never removes them
```

Tag what the story may need: people by role, places by name, actions ("buying ticket"), feelings, weather, time of day, `shot`
(wide, medium, close, detail, pov, drone) and in `note` anything that rules a shot out. Use the words of the script, in its language.

**When the user names something**, a bus, a dish, a person, it must be findable before you go on:

```bash
E footage find SHOOT bus "bus stop" coach
```

It lists where it is shown and where it is said, and makes a sheet of every hit. `seen` and `likely` can be used after a look at the sheet.
**`maybe` is wrong about half the time**: look, then add the right ones with `--looked` and the wrong ones as `not`. Found nothing: try other
words, then the sheets, then tell the user it was not filmed. Never pass off something else as it.

## 3. What the footage can carry

Go down "Footage it needs" in `format.md` with `find`, and make the table: have it, have something close, missing. Then tell the user, before
building, what is missing, and what you will do instead: another beat, the sound of the place, a map, a title. If a **must** is missing, say what
to film (what, how wide, how long) and offer to go on without it. Decide the rest yourself.

## 4. The story

Use the **viral-storyline** skill on the transcripts for the idea, hook and order, with the beats, lengths and thread of `format.md` in place
of its reel timings. Then write `script.txt`: one line per thing said, in order. With no speech, write the beats as pictures and sounds instead.

- The words are the user's own. A voice-over that needs recording is written out for them and marked; never invent a memory or a feeling.
- The format's hook is only a pattern. Pick the strongest real moment in this footage for it.

```bash
E footage match SHOOT script.txt
```

For every line: the best takes, `shows` (pictures ready to use), `look first` (doubtful), and **`no picture found of`**. Settle every one of
those: another tag, another line, or a gap you tell the user about.

## 5. The plan

Write `plan.md` next to the edit, one row per shot, and check it against every rule in `format.md` before cutting:

| Time | Beat | Said | Picture: clip and seconds | Why this one | Framing | Sound | Text or graphic | Rule |
|---|---|---|---|---|---|---|---|---|

[reference/craft.md](reference/craft.md) says how to choose for each column. Show the user the story and the gaps in a few lines. Go straight on
unless a must is missing or two very different films are possible.

## 6. Cut

| The film | Build with |
|---|---|
| Vlogs, travel, food, events, any shape, finished here | **standalone-video-editor**: `E edit new NAME --format "travel vlog" --script script.txt --footage SHOOT` |
| Vertical property reel | **viral-property-reel** |
| Long presenter film the user will finish in Resolve | **youtube-longform-editor** |
| A route or "how to get there" | **draw-map**, then place its clip |

`edit new` gives the best take of each line, the format's shape and targets, and `cutaway_ideas` with the seconds to use and why. It is a start:
place the cutaways from `plan.md`, add scenes without speech, and give each its sound. It captions every word: **delete those `text` entries when
the format does not caption**, and keep only its own kind of titles. Settle colour and framing with `E edit stills NAME --compare`.

## 7. Sound

- **Sound of the place first.** Every scene has some, and carries it through the pauses. It is what most vlogs miss.
- **Effects** only where the format has them and something on screen causes them. Use the user's own library before making any, and look for it on the
  connected drives (a folder such as `SFX`). Never use an effect that is a piece of music.
- **No music until the user asks for it.** Instead put a music plan in `plan.md`: where each piece would start and stop, its mood and speed, what
  it does there. Leave room for it, and say in the summary that there is none yet.

## 8. Check it against the best

```bash
E edit render NAME --draft
E edit verify NAME --speech
E format check "travel vlog" DRAFT.mp4
```

`ok` is inside what the five do. For each `CHECK`, fix it, or write the reason this film is better outside it. Then look at the draft's sheets with
`format.md` open and answer honestly:

1. Would a stranger still be watching at 0:30? What question is open?
2. Does every thing named get its own picture, and every picture earn its place?
3. Read only the pictures, then only the words. Is there a story in each?
4. For every row in "Better than them": is it in this film? Where?
5. Which ten seconds would someone replay?

Fix the weakest answer, render again, and stop when nothing obvious is left. Then the full render and `verify`.

## 9. Hand over

The film, its length, and in a few lines: the story, which rules it follows and where it goes further, what was missing from the
footage, claims to confirm, the music plan, and two or three titles with a cover frame for each. If it came from the Film desk page, use film-desk.

## Rules

- Only the user's footage, or what they gave you. Nothing from the studied videos is ever used.
- Source files are never changed. Nothing is published or uploaded.
- Do not show a place, person or thing as something it is not. Label maps, renders and stock.
- Faces and bodies are not altered, and nobody is made to say what they did not.
- Say what was not checked. A pass on the numbers is not proof that the film is good.
