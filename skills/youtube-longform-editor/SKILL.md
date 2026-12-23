---
name: youtube-longform-editor
description: Study long presenter-led YouTube videos (5 to 20 minutes or more, such as property tours and reviews) in DaVinci Resolve and build new ones in the same format. Covers how to take a finished film apart (chapters, tracks, text styles, cutaway pace, microphone routing), the measured property-tour format, choosing takes from a shoot, two-microphone audio, and building the timeline from a plan. Use when the user asks for a YouTube or long-form video, a project tour, or to follow the format of an earlier long film. For vertical reels use standalone-video-editor.
---

# YouTube long-form editor

Two jobs: **study** finished long films until their format can be written down, then **build** a new
film in that format from new footage. The result is an editable Resolve timeline.

- The measured format: `.cache/formats/NAME.md`, written by Part 1 from the user's own films. It is not in the repository
- The plan file a timeline is built from: [reference/plan-format.md](reference/plan-format.md)
- Resolve guardrails, which also apply here: [davinci-resolve-editor](../davinci-resolve-editor/SKILL.md)

## Rules that always hold

1. **No music until the user asks for it.** Not as a placeholder, a temp track or a suggestion laid on
   the timeline. This holds even though every reference film has music. Say in the summary that the film
   has none. Sound effects are fine. A logo intro usually has music in its own sound, so the build places
   that sound switched off; `"sound": true` turns it on once the user has said so.
2. **Check the microphones of every take** (see below) before it goes on the timeline.
3. **Only recorded words.** The presenter's sentences come from the takes. Never write a claim into a
   title that nobody said and no source supports.
4. **Finished films are read-only.** Never change, relink, save or tidy a project that is being studied.
   Offline media in a reference is normal: note it, study what is online, and do not relink.
5. **One language per timeline.** With two hosts, make one timeline each. Do not mix their takes.
6. **Measured formats stay in the cache.** A studied channel's format and names are the user's own output. Write them to `.cache/formats/`, and keep them out of the repository and its commits.

## Part 1: study a finished film

Study three films or more before calling anything "the format". What all of them share is the format;
what one does is that film's own choice; what one does by accident is a mistake not to copy.

**1. Find them.** Walk the project folders (`ProjectManager.GetFolderListInCurrentFolder`,
`GetProjectListInCurrentFolder`) and list timelines with their length. Long films are the ones over
about 5 minutes. Projects often hold several versions: take the longest finished one per language, and
be wary of names like "patch", "copy" or "old".

**2. Map each one.** Open the project, then:

```bash
resolve-editor youtube outline --timeline "English"
```

This only reads. It writes `outline.md`, `outline.json` and a finished frame for every chapter to
`.cache/studies/`. Add `--at 3 12 30` for frames at chosen seconds.

**3. Read the outline in this order.** Each question has a place to look:

| Question | Where it shows |
|---|---|
| What are the chapters, in what order, how long? | Chapters table (lower-third titles) |
| What does each track do? | Tracks table: names of the clips, how many, how long, share of the film |
| How often does the picture change? | V2 items per minute, typical length, share of the film |
| Which text styles exist, and which preset makes them? | Text table: preset, font, size, example |
| How loud is each kind of sound against the voice? | Volume range on each audio track |
| How were the microphones assigned? | Microphones: `[1, 1]` is the left mic on both sides, `[2, 2]` the right, `[1, 2]` untouched |

**4. Read the words.** Subtitle tracks hold the script. Read the first 60 seconds, the first sentence of
each chapter and the last 60 seconds of every film side by side. That gives the hook pattern, the welcome,
the standard phrase that opens each chapter, and the sign-off. If there are no subtitles, use
`resolve-editor study --timeline NAME`, which transcribes the voice track.

**5. Look at the frames.** Numbers do not show a darkened side, a floor plan in a corner or a red dot on
it. Take frames 2 to 3 seconds after each chapter starts, through one whole unit tour, and through the
closing list. Resolve exports black frames until its viewer has woken up; the command retries.

**6. Write down what is constant.** For each beat: what it is for, how long it lasts (lowest to highest),
what is on screen, what is heard, and the usual first words. Keep measured facts apart from judgement.
Save the result as `.cache/formats/NAME.md`, with the sections: at a glance, beats in order, tracks, text, set pieces and mistakes. Add to that file when more films are studied.

**7. Look for mistakes.** The outline points out chapters whose second line differs from the rest: a
project name left over from the film it was copied from. Report these, and never carry them over.

## Part 2: the shoot

1. **Index it.** `resolve-editor footage scan FOLDER --name SHOOT` transcribes every clip and makes
   picture sheets. Never move or rename camera files.
2. **Find out who is on which microphone** before reading transcripts. In a two-microphone shoot, a normal
   transcript mixes both people. Transcribe each side separately when two people talk in the same clips.
3. **Sort clips by chapter.** Presenters repeat a chapter's opening phrase on every try ("And now let's talk
   about the facilities..."), so search for those phrases to group takes.
4. **Pick takes.** The last complete take is usually the one the crew accepted, but read them all. Prefer,
   in order: correct facts, a whole thought without a stumble, energy, clean picture. Cut around a stumble
   only where a cutaway will cover the join. A transcript can hide a false start: a word that seems to last
   several seconds usually means the sentence was begun twice. Transcribe that stretch again on its own.
5. **Look at the sheets** to find cutaways for each sentence. A clip fits when it shows the thing being said.
6. **Check facts** (price, size, units, distances, tenure) against the brochure or listing. When takes or
   sources disagree, tell the user instead of choosing quietly.

### Two microphones on one track

Some videographers record two microphones into one stereo file, one left and one right. Left alone, a
single speaker is heard in one ear.

```bash
resolve-editor footage mics CLIP.MP4 --from 12 --to 31
```

| Case | What it means | What to do |
|---|---|---|
| `same` | Both sides carry one sound | Nothing |
| `one-side` | Only one side has a voice | Play that side on left and right |
| `two-mics` | One person speaks; the other mic only picks them up faintly | Play their mic on left and right |
| `two-voices` | A second person speaks clearly on the other side | **Leave it.** Switching would silence them |

- **Judge the stretch that is used, not the whole file.** A take often has the crew or the other host
  talking before "action", which says nothing about the part in the film.
- `two-voices` inside a stretch meant for one presenter is a warning about the take: someone is talking
  over it. Transcribe the other side to hear what they say. If it belongs in the film, leave both. If it is
  chatter off camera (the other host rehearsing, the crew), trim, choose another take, or set `"mic"` on the
  part, and tell the user which parts were set by hand.
- In Resolve this is Clip Attributes > Audio. The build sets it on the **timeline clip**, so the media pool
  clip and the file stay as recorded.

## Part 3: build the film

1. **Outline on paper first.** One line per beat of the format file, `.cache/formats/NAME.md` (if there is none yet, run Part 1 on three or more films first): chapter, takes, seconds,
   cutaways. Leave out a chapter that was not filmed and say so. Do not fill it with invented material.
2. **Write the plan** ([reference/plan-format.md](reference/plan-format.md)) in `.cache/edits/NAME/plan.json`.
   Then `resolve-editor youtube check PLAN` until it says OK, and read its notes.
3. **Open the right project.** A new film gets its own project, or a new timeline in the project the user
   names. The build refuses if another project is open.
4. **Build.** `resolve-editor youtube build PLAN --yes`. It adds one new timeline and never overwrites one.
   To try again, build under a new name, or remove your own earlier attempt first.
5. **Verify.** `resolve-editor youtube verify PLAN` reads the timeline back. Then look at finished frames:
   `resolve-editor youtube outline --timeline NAME --at ...`, at least one per part and every title.
6. **Subtitles.** The build puts the transcripts on a subtitle track and keeps the `.srt` next to the plan. Read
   it for misheard names, add them to `fixes`, and build again. Signs in the footage and folder names in the
   stock library settle most spellings. Turn the track off if the user wants none.
7. **Hand over.** Say what is in the film, what is missing against the format, which facts need the user's
   eye, that there is **no music**, and that the project was saved or not. Ask before rendering.

### What to check before saying it is ready

- [ ] The first sentence works with no context, and the intro comes only after it.
- [ ] Chapters are in the format's order; every lower third names **this** project.
- [ ] Contact details belong to **this** host, and come from the user or an earlier film of theirs.
- [ ] Every presenter clip is heard in both ears, and no second speaker was silenced.
- [ ] No cutaway shows another project as if it were this one.
- [ ] Each cutaway fits the sentence under it; none covers a chapter's first two seconds with an unrelated picture.
- [ ] No music. No black gaps. No offline media.
