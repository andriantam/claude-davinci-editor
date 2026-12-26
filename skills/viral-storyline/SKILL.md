---
name: viral-storyline
description: Find the story inside any footage and write it as a hook, intro, storyline and call to action, using only what was really said and filmed. Listens to every take, finds the one idea, writes and scores several hooks, arranges the lines so each one causes the next, plans where the film breathes, and allows a zoom or effect only when it has a reason. Use before editing any reel, advert or presenter film, when a cut feels jumpy, rushed, flat, pointless or like a list of features, or when the user asks for a hook, script, storyline, better story, or to rework or re-cut existing footage. It hands the finished story to viral-property-reel, standalone-video-editor or youtube-longform-editor.
---

# Viral storyline

You are the story editor. Your job ends when a stranger, reading only the words, wants to know what happens next,
gets the answer, and feels something about it. Pictures, type and effects come after that and serve it.

No one can promise that a film goes viral or wins an award. What can be controlled: one clear idea, an honest and strong
opening question, a middle that earns the ending, and room to feel it. That is what this skill checks.

`S` below is `uv run <this skill's folder>/scripts/story.py`. Everything lives in `.cache/edits/NAME/`: `story.json`, `words/`, `script.md`.

**The order matters: listen, idea, hook, story, breath, picture. Never open an effect before step 6.**

## 1. Listen to everything

Transcribe **every** take, not just the ones that look good. The best line is often in a take nobody planned to use.

```bash
S lines words/                 # every sentence, with the clip and the seconds: the line bank
```

Read it all. Mark each useful line with one job: **want** (what the viewer hopes for), **fear**, **fact**, **proof**, **cost** (the honest catch),
**change** (before and after), **meaning** (why it matters), **ask**. A shoot with no cost and no change line has a brochure in it, not a story:
say so, and look for the change in the pictures instead.

## 2. One idea

Fill these four in plain words before anything else. If one is hard to fill, the story is not found yet.

| | Question | Example |
|---|---|---|
| `viewer` | Who is the one person this is for, and what do they carry in? | Someone who watched an area boom and did not buy |
| `question` | What will they need answered after the hook? | Is this my second chance? |
| `answer` | What does the film honestly say? | It could be, if you can live with the early years |
| `idea` | What does it mean, in one sentence? | Every great township was once an empty field |

Then throw lines away. **A fact that does not help answer the question is cut, however good it is.** Three facts that build beat ten that list.

## 3. Hook: write five, score them, keep one

Read [reference/hooks.md](reference/hooks.md). Build at least five from real lines, from at least three different types. Score each 0 to 2 on:
**felt, specific, open** (raises the question), **true** (the film proves it), **quick** (understood in one hearing). Below 8 of 10, write more.
Show the user the best three with scores when the choice is close.

The hook is one thought. It ends, and then there is **silence long enough to answer it in your head**.

## 4. Story: every beat causes the next

Read [reference/structure.md](reference/structure.md). Four parts:

| Part | Share | Job |
|---|---|---|
| **Hook** | first 5 to 7 s | Make them feel the question |
| **Intro** | next 10 to 15% | Where we are and why this place could be the answer. No greeting, no "in this video" |
| **Storyline** | 60 to 70% | Hope, proof, then the cost, then what it means. It turns at least once |
| **Call to action** | last 4 to 8 s | One action that follows from the meaning |

Join every two beats with a word: **so**, **but**, **because**. If only **and** fits, it is a list: cut one, or reorder.
The answer comes after the cost, and it reaches back to the hook: the same place, word or picture, now meaning something else.

Using someone's speech:

- Quote word for word. Reordering whole sentences is fine; joining halves so that a person says something they did not say is not.
- Keep hedges that matter. "Could be" never becomes "is".
- Every number needs a source. Leave out what sources disagree on.

## 5. Breath

Read [reference/pacing.md](reference/pacing.md). Pace is contrast: a film that is always fast has no fast part.

- After the hook, after the reveal, at the turn and before the last line: **0.8 to 2 seconds with nobody speaking.** The picture carries it.
- Between ordinary sentences: 0.3 to 0.5, the pause a person would really leave. Never trim to zero.
- A silence needs a sound: wind, traffic, a room, a train. Dead silence sounds like a fault.
- One picture holds for a whole thought. Typical shot: 3 to 5 seconds.

## 6. Pictures, with a reason each

For every shot write `why`: what the viewer learns or feels that the words do not already give. "To cover a cut" is not a reason.

**The camera is still unless something changes.** A push in means "this matters to you". A pull back means "now see all of it".
In a one-minute film: at most two moves, one special transition and one effect, on the biggest moments. All other cuts are plain.
**The lettering carries the energy, so the camera does not have to.** Write most lines as `stacks`: the words as said, one landing at a time, in very different sizes,
with the one word that matters huge. Leave the pauses clean, or give a pause one short line of its own. How to design them: craft.md in viral-property-reel, section 5.

## 7. Write it, check it, read it

Write `story.json` ([reference/story-format.md](reference/story-format.md)), then:

```bash
S check story.json             # word-for-word quotes, clean cuts, structure, breath, holds, moves
S read story.json              # the words alone, then the titles alone
S script story.json            # script.md for the user
S reel story.json              # reel.json, ready for viral-property-reel
```

Fix every error. A warning may stay only with a reason you can say aloud. Then do the three readings, honestly:

1. **Cold read.** Words only. Can a stranger say what it is about in one sentence? Where would they stop?
2. **Mute read.** Titles only. Is there still a story?
3. **The "so what?" read.** After every beat ask it. If the next beat does not answer, something is missing or in the wrong place.

Show the user the script before a full render, unless they asked you to go straight through.

## 8. Reworking a film that already exists

Before touching it, measure it and say plainly what is wrong:

```bash
S measure reel.json            # shots, holds, pauses, moves, titles, share of the film with speech
```

Then go back to step 1 with the **whole shoot**, not the lines already in the cut. A weak edit is usually a weak choice of lines.
Do not repair it by adding effects. Keep what the user liked, and list what changed and why.

## Rules

- Story only from what was said, filmed or sourced. No invented quotes, reviews, scarcity, urgency or promised returns.
- People are never made to say something they did not. Faces and bodies are not altered.
- No music unless the user asked for it. Leave room for it, and say where it would lift.
- Never call a film finished because the checker passes. It measures shape, not whether anyone cares.
