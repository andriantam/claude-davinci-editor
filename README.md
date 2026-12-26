# Claude Video Editor

Edit video with Claude. Claude Code reads your footage and script, arranges a first cut, grades, captions
and stabilises it, and renders an HDR file with ffmpeg. With DaVinci Resolve Studio it can also study a
finished film, build a long presenter-led video as a new timeline, or rebuild an edit in Resolve.

It has two parts:

- **The `resolve-editor` command**, a Python package. The Resolve part uses only the standard library and
  Blackmagic's official scripting API. The editing part needs ffmpeg.
- **Agent skills** that tell Claude Code how to use the command, in what order, and what it must
  never do without asking.

## What it can do

| Area | Capabilities |
|---|---|
| **DaVinci Resolve Studio** | Check the connection. List media bins and timelines. Extract a timeline's track layout as a reusable template. Study a timeline's exact text, fonts and sounds. Outline a finished long film. Build an edit or a long film as a new timeline. Assign microphones so a single speaker plays on both sides. |
| **Finished video, no Resolve** | Scan a shoot with speech transcripts and picture sheets. Match each script line to the best take. Arrange a first cut in script order. Caption word by word, with numbers counting up. Grade, stabilise and add an end card. Render 10-bit HDR HLG, or an ordinary-screen copy. Check the finished file for length, cuts, borders, shake, loudness and missing words. |
| **Studying a reference** | Learn from a video file, a public YouTube or Instagram link, or a Resolve timeline: cut points, pace, speech, loudness, a beat sheet and picture sheets. You take the method, not the footage. |
| **Learning a style** | Find the best performing videos of a style on YouTube, take five apart the same way, compare them, and write a format to build from. Hold a finished video to it. |
| **Finding footage by what it shows** | Tag every clip on the Mac itself: things, places, signs, people and sounds, with their seconds. Search for "bus" and get every bus, how sure it is, and a picture sheet. Script lines find their pictures, and say what was never filmed. |
| **Long films (YouTube)** | Outline a finished film: chapters, tracks, text styles, microphone routing and frames. Write a plan, check it, build it as one Resolve timeline with a subtitle track, then compare the timeline with the plan. |
| **Safety** | Never edits your original timelines. Never saves the Resolve project; you review and save. Never adds music unless you ask. Keeps everything generated in one git-ignored cache. |

## Requirements

- **Python 3.11 or newer.**
- **DaVinci Resolve Studio**, for the Resolve commands. The free edition refuses external scripts.
  Tested on Studio 21.2.1, macOS. In Resolve, set **System > General > External scripting using = Local**.
- **ffmpeg**, for editing without Resolve (for example `brew install ffmpeg`).

## Quick start

```bash
cd claude-video-editor
pip install .                # or `pip install -e .` while developing
resolve-editor check         # connection self-test
```

Without installing, run from the project folder: `python3 -m resolve_tools check`.

### Editing outside Resolve

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e '.[standalone]'
```

This adds Pillow for titles, yt-dlp for links, numpy for stabilising, and Whisper for speech. The first
transcript downloads a speech model.

## DaVinci Resolve

These tools talk to the open project through Blackmagic's scripting API. Most commands only read.

**Read-only:** `check`, `inspect`, `inspect --timeline`, `study --timeline`, `youtube outline`, `youtube verify`.

**Write, only with `--yes`:**

- `edit build` adds one new timeline, its bin and its media to the open project. Titles arrive as editable
  text when `resolve.title_clip` names a title in the media pool. Numbers do not count, and music is not ducked.
- `youtube build` adds one new timeline from a plan. It puts the transcripts on a subtitle track, keeps the
  `.srt` beside the plan, and sets microphone routing on the timeline clip. The media pool clip stays as recorded.
  `verify --sound` listens to an export and says which microphone is really heard, which the stored setting does not prove.

Neither command saves the project. Look at the timeline, then save it in Resolve. Both refuse to overwrite a
timeline that already exists.

The Resolve skill also sets guardrails for writing to a project: duplicate a timeline before changing it,
ask before saving, exporting, deleting or rendering, do not run scripts from unknown sources, and do not use
the deprecated Database APIs.

## Editing without Resolve

1. **Study** a reference, if there is one: `study`. Read its `study.md` and look at the picture sheets.
2. **Choose footage:** `footage scan` the shoot, then `footage match` the script. Matching lists the takes
   that say each line, best first, and says when a line was never recorded.
3. **Arrange:** `edit new --script --footage` writes a first cut: the best take of each line, trimmed to the
   words, long pauses removed, captions timed to the speech, a light grade and stabilising. Add cutaways and
   refine it by hand or with an agent. Format: [edit-format.md](skills/standalone-video-editor/reference/edit-format.md).
4. **Look:** `edit stills --compare` shows graded frames with their text, without rendering. `edit white`
   balances colour on something white.
5. **Render and verify:** `edit render`, then `edit verify --speech`.

What an edit file can describe:

- **Scenes and cutaways:** trims in the clip's own seconds, zoom and framing, cutaways that cover a sentence.
- **Text:** styles for fonts, size, colour, position and tracking. Words appear as they are said, or the line
  fades in together. Numbers of 100 or more count up, unless turned off.
- **Colour:** exposure, contrast and saturation, white balance from a measured white object, a LUT for log
  footage. New edits start with a light grade; remove it to keep the footage as filmed.
- **Stabilising:** smooths handheld shake on a scale from 0 to 1, leaves steady shots alone, and keeps HDR.
- **Sound:** the presenter's voice is always heard, levelled to a target loudness, and the microphone side is
  chosen when the camera recorded two microphones on one track. Music, voice-over and sound effects are
  optional and added only when asked.
- **Titles and an end card.** On upright video, keep text out of the top and bottom areas that Instagram and TikTok cover.

HDR footage is delivered as one 10-bit HLG file (HEVC), the format iPhones record, which also plays on ordinary
screens. `--sdr-copy` adds a separate H.264 file. `--draft` renders at half size for a quick look, and
`--max-mb` keeps each file under a size.

Links are fetched without signing in. When a site asks for a sign-in, save the video yourself and study the
file. Study other people's videos for method; do not reuse their footage, music or words without permission.

## Long films in Resolve

`youtube outline` maps a finished film without changing it. A new film is written as a plan (presenter takes,
cutaways, chapters, lists), checked with `youtube check`, built with `youtube build --yes`, and compared with
its plan by `youtube verify`. Format: [plan-format.md](skills/youtube-longform-editor/reference/plan-format.md).
A channel's format is measured from your own finished films, as Part 1 of the skill describes, and kept in `.cache/formats/`. It is not in the repository.

Music is never added. When a camera recorded two microphones on one track, the presenter's side plays on both
sides, the same one through the whole film. Both are kept only where the plan asks for it, for two hosts seen talking to each other.

## Film desk, the page

Film desk is a Claude artifact you open on any phone or computer. This Mac does the work, and nothing is installed on it.

1. Give it **a video to learn from** (from the phone, or a link), **a footage folder on the Mac**, or both. Say what you want, and press Start.
2. The page sends that to Claude as a comment from you. It wakes the Claude Code chat that listens on the Mac, which does the work in this folder.
3. You see what Claude is doing, answer its questions, and play or save the finished video, wherever you are.

**Set it up once:** in the Claude app on the Mac, open a Claude Code chat for this project and say **Listen to Film desk**. Then open the
page, set the **program folder** (the path of this project on that Mac) and allow the page to write to Claude for you. Claude checks the
folder and lists the footage on the connected drives; nothing can be sent before that. **Change** at the bottom sets another folder.

**Show other videos in progress** adds video work that other chats on the Mac are doing: their words, steps, pictures and newest film. It is
a look at one moment, renewed by **Get the latest** and when that chat stops.

Keep the Claude app open and the Mac awake: when no chat is listening, the page says so and sends nothing. Requests are done one at a
time, with the permissions of that chat. What the chat does is described in [skills/film-desk](skills/film-desk/SKILL.md).

What travels: the video you send, the names of folders that hold videos, Claude's messages and a phone-sized copy of each finished video are
kept in the artifact, which only its owner can read. Footage and full-quality files stay on the Mac. A video over 24 MB is shrunk to
720p on the phone before it is sent, in pieces if it is long. **Delete** on a request removes what was sent.

To make your own, ask Claude Code to publish `app/index.html` as an artifact with the `assets`, `downloads` and `comments`
capabilities, and `db` with one rule: path `""`, read and write `owner`.

### Timeline editor

[app/studio.html](app/studio.html) is a separate page for detailed work on one film. It reads files on the Mac, so it is **not** part of Film desk: to use it,
publish it as an artifact of its own with the `desktop` capability and install that as an app.

- **Sources:** reference videos (a file or a link, to follow or only for inspiration), footage, script or transcript,
  voice-over, music and sound effects. Files stay where they are. Music is off until you switch it on.
- **Plan:** the film on a timeline with pictures and words. Trim on a word, move, swap or remove cutaways, reorder parts, aim
  the framing, pick the microphone, leave notes. Undo, then save; the version before is kept. Play shows a part as it is cut.
- **Live:** follow any recent Claude Code chat about this project: its messages, thinking, steps with their output, the pictures it
  makes and looks at, and the reference video. Or follow only the commands, with progress. Parts of the plan that changed are marked.
  A chat is read from Claude Code's own files on this computer (`~/.claude/projects`), never changed, and needs no set-up.

In a browser it shows a sample film only. It does not render or build in Resolve: Claude does.

With the footage drive disconnected you can still review and edit, with pictures taken earlier; playing with sound needs the drive.

## Commands

| Command | What it does | Writes |
|---|---|---|
| `resolve-editor check` | Connection self-test: interpreter, install paths, live connection, edition, project, bins, timelines | cache: `resolve/checks/` |
| `resolve-editor inspect` | Media bins and a summary of every timeline | cache: project `inspect/` |
| `resolve-editor inspect --timeline NAME` | Adds the full item list and a reusable template for one timeline | cache: `inspect/timelines/`, `templates/` |
| `resolve-editor inspect --json` | Prints the report as JSON, for scripts | cache, as above |
| `resolve-editor study SOURCE` | Studies a video file or public link: cuts, pace, speech, loudness, picture sheets | cache: `studies/` |
| `resolve-editor study --timeline NAME` | The same for a Resolve timeline, with its exact text, fonts and sounds | cache: `studies/` |
| `resolve-editor format find STYLE` | The best performing videos of a style on YouTube, one per channel. Options: `--also WORDS`, `--minutes A B`, `--days`, `--views`, `--language`, `--upright` | cache: `formats/` |
| `resolve-editor format study STYLE VIDEO...` | Takes videos apart the same way and compares them: pace, speech, framing, sound, replayed moments | cache: `formats/`, `studies/` |
| `resolve-editor format look STYLE N --from S --to S` | One moment of a studied video: forty frames and a drawing of its sound | cache: `formats/` |
| `resolve-editor format check STYLE FILE` | A finished video against what the studied ones share | cache: `studies/` |
| `resolve-editor format list` | The formats studied so far | nothing |
| `resolve-editor footage scan FOLDER... --name X` | Transcribes a shoot and makes picture sheets. Run again to add clips | cache: `footage/` |
| `resolve-editor footage match X script.txt` | The best takes for every script line, and the lines nobody said | nothing |
| `resolve-editor footage tag X` | Tags what every clip shows and sounds like. `--looked FILE` adds what someone saw, which is never overwritten | cache: `footage/` |
| `resolve-editor footage find X THING...` | Where something is shown and where it is said, with a picture sheet | cache: `footage/` |
| `resolve-editor footage mics FILE...` | Says which microphone is on which side, and which one to play. `--from` and `--to` judge one stretch | nothing |
| `resolve-editor edit new NAME [--study X]` | Starts an edit file, with the shape and pace of a study, or of a format with `--format` | cache: `edits/` |
| `resolve-editor edit new NAME --script script.txt --footage X` | Starts with a first cut: best takes in order, trimmed and captioned. `--take 3=CLIP` picks another | cache: `edits/` |
| `resolve-editor edit words NAME` | Transcribes the clips used, so text appears as it is said | cache: `edits/` |
| `resolve-editor edit check NAME` | Lists every mistake before rendering | nothing |
| `resolve-editor edit stills NAME` | Graded frames with their text, in seconds. Options: `--at S...`, `--compare` | cache: `edits/` |
| `resolve-editor edit white NAME CLIP --at S --box X Y W H` | Measures a white object for the grade. `--save` stores it | cache: `edits/` |
| `resolve-editor edit render NAME` | Makes the finished video. Options: `--draft`, `--max-mb N`, `--sdr-copy`, `-o FILE` | cache: `edits/`, or `-o` |
| `resolve-editor edit verify NAME` | Checks the finished file: length, cuts, borders, shake, HDR, loudness, and words with `--speech` | nothing |
| `resolve-editor edit build NAME --yes` | Rebuilds the edit as a **new timeline in the open Resolve project** | the Resolve project, unsaved; two LUTs in Resolve's LUT folder |
| `resolve-editor youtube outline --timeline NAME` | Maps a finished long film in the open project: chapters, tracks, text styles, microphones, frames | cache: `studies/` |
| `resolve-editor youtube check PLAN` | Finds mistakes in a long-film plan, without Resolve | nothing |
| `resolve-editor youtube build PLAN --yes` | Builds the plan as a **new timeline in the open Resolve project** | the Resolve project, unsaved; LUTs in Resolve's LUT folder; subtitles next to the plan |
| `resolve-editor youtube verify PLAN` | Compares the built timeline with its plan | nothing |
| `resolve-editor youtube verify PLAN --sound FILE` | Listens to an exported film: which microphone is really heard in every talking part | nothing |
| `resolve-editor desk brief FILM` | What the user supplied, noted and changed in the app, for Claude to read first | nothing |
| `resolve-editor desk say FILM TEXT` / `done FILM NOTE` | Tells the user in the app what is being done; closes a note | cache: `activity.jsonl`, `edits/` |
| `resolve-editor desk chats` / `chat ID` | Recent Claude chats about this project, and what one says, thinks, does and looks at | cache: `desk/_chats/` |
| `resolve-editor desk computer` | For Film desk: this computer, and every folder with videos on its connected drives | cache: `desk/_page/` |
| `resolve-editor desk receive ID --video PIECE...` | For Film desk: puts a video sent from the phone together again | cache: `desk/_jobs/` |
| `resolve-editor desk deliver ID FILE` | For Film desk: a copy of a finished video, small enough for the phone | cache: `desk/_jobs/` |
| `resolve-editor desk glance CHAT` | For Film desk: what another chat on this Mac is doing, with its newest pictures and film | cache: `desk/_jobs/` |
| `resolve-editor desk ...` | What the timeline editor uses: `films`, `new`, `show`, `change`, `add`, `set`, `remove`, `read`, `note`, `pictures`, `clip`, `tidy` | cache: `edits/`, `desk/` |
| `resolve-editor cache path` / `status` | Shows where the cache is, and what it holds | nothing |
| `resolve-editor cache clear TARGET --yes` | Deletes the checks, one project's cache, a study with `study:NAME`, or a footage index with `footage:NAME`. Never an edit | nothing outside the cache |

Exit codes: `check` returns `1` when a critical check fails, such as Resolve not being reachable. `inspect` and
`cache clear` return `2` when they cannot finish, for example no project open, an unknown timeline, or a clear of
something that is not cached. `study`, `format`, `footage`, `edit` and `youtube` return `2` with a message when they cannot
finish. `edit verify`, `youtube verify` and `format check` return `1` when something needs a look. `cache clear`, `edit build`
and `youtube build` return `1` without `--yes`. Any success returns `0`.

## The cache

All generated output lives in one folder: `.cache/` in the project folder, or the folder named by
`DAVINCI_EDITOR_CACHE`. The folder is git-ignored twice over: by the repository's `.gitignore`, and
by a `.gitignore` of its own that contains `*`.

```
.cache/
  README.md
  config.json                                  optional local settings
  resolve/
    checks/                                    connection self-tests
    projects/<project-slug>/
      project.json                             identity and last inspection
      inspect/project.json                     bins and timeline summaries
      inspect/timelines/<timeline-slug>.json   one timeline in full
      templates/<timeline-slug>.json           track layouts to reuse
      transcripts/                             speech-to-text output, when used
      notes/                                   human notes, never generated
      archive/                                 files moved here by hand
  studies/<slug>/                              study.json, study.md and picture sheets
  formats/<slug>/                              candidates.md, compare.md, format.json, and format.md, written by whoever studied it
  footage/<slug>/                              footage.json, tags.json, looked.json, tags.md, transcripts and picture sheets
  edits/<slug>/                                edit.json or plan.json, sources, notes, history, transcripts and finished videos
  desk/<slug>/                                 pictures and previews for the app; safe to delete
  desk/_jobs/<id>/                             a request from the page: the video sent, phone copies of results
  activity.jsonl                               the live log the app follows
```

Delete a project's cache with `resolve-editor cache clear <project name> --yes`. Nothing in the
repository depends on it.

## Configuration

Highest priority first:

| Setting | Environment variable | `config.json` key | Default |
|---|---|---|---|
| Scripting API folder | `RESOLVE_SCRIPT_API` | `script_api` | the Blackmagic install location for this OS |
| fusionscript library | `RESOLVE_SCRIPT_LIB` | `script_lib` | the Blackmagic install location for this OS |
| Whisper model | none | `whisper_model` | large-v3 (turbo on Apple silicon) |
| Cache folder | `DAVINCI_EDITOR_CACHE` | none | `<project folder>/.cache` |

`config.json` lives at `<cache folder>/config.json`. Keep machine-specific paths there, not in the repository.

## Agent skills

| Skill | For |
|---|---|
| [study-format](skills/study-format/SKILL.md) | "Study the best videos for travel vlog": the top five of a style, taken apart into a format to build from |
| [build-from-format](skills/build-from-format/SKILL.md) | "Build my vlog from this folder": tags the footage, finds the story, cuts it by that format and checks it against the best |
| [standalone-video-editor](skills/standalone-video-editor/SKILL.md) | Choosing footage, arranging, grading, captioning, stabilising and exporting a finished video without Resolve |
| [youtube-longform-editor](skills/youtube-longform-editor/SKILL.md) | Studying long presenter-led films in Resolve, and building new ones in the same format |
| [viral-storyline](skills/viral-storyline/SKILL.md) | The story before the edit: hook, intro, storyline and call to action from what was really said, with planned pauses and a reason for every move |
| [viral-property-reel](skills/viral-property-reel/SKILL.md) | Premium vertical property reels: moving type, effects, sound and beat-matched cuts |
| [draw-map](skills/draw-map/SKILL.md) | A real drive from A to B as an illustrated 3D map film. The other skills use it whenever a map is needed |
| [davinci-resolve-editor](skills/davinci-resolve-editor/SKILL.md) | Working in a Resolve project, and what must never be done without asking |

Claude Code finds them by itself inside this folder, through `.claude/skills/`, which links to each skill. To use
them in every project:

```bash
mkdir -p ~/.claude/skills && cp -R skills/* ~/.claude/skills/
```

## Development

```bash
python3 -m unittest discover -s tests -v
```

The offline tests need no Resolve. Those that render a small video are skipped without ffmpeg and Pillow.
They point the cache at a temporary folder, so they never touch your real cache. On 2026-12-26, 169 passed and 10 were skipped, for want of OpenCV.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `scriptapp returned None` | Resolve is not open or not finished loading, external scripting is set to None, or the edition is free. |
| `No project is open` | Open a project in Resolve, then run again. |
| `Could not import DaVinciResolveScript` | Set `RESOLVE_SCRIPT_API` and `RESOLVE_SCRIPT_LIB`, or add them to `<cache>/config.json`. |
| `Python ... needs 3.11+` | Install a newer Python, then install this package with that interpreter. |

## Layout

```
resolve_tools/     the package
  cli              the resolve-editor command
  connect, check, inspect_project    Resolve: connection, self-test, read-only inspection
  build            Resolve: writes an edit as a new timeline
  youtube          Resolve: map, plan, build and verify long films
  formats          finds the best videos of a style and compares them
  tags, sense      what footage shows and sounds like, with Apple's Vision and SoundAnalysis
  study, footage, mics, edit, render, review, color, stabilize, media, cache    without Resolve, and shared
  desk, activity, chats, jobs    what the timeline editor shows and changes, the live log, following a Claude chat, and requests from Film desk
app/               the Film desk page, and the separate timeline editor
skills/            the agent skills
docs/              tool survey and production playbook
tests/             offline tests
pyproject.toml     packaging; the `resolve-editor` command
```

## Where it runs

Resolve runs on the editor's own desktop, so these tools must run there too. A hosted service cannot reach a
local Resolve directly. For a hosted product, it would need a small local agent that relays commands from the
service to these tools.

## Status and limits

- **Verified:** the connection, bin and timeline reads, and track-layout templates, against Studio 21.2.1 on macOS.
- **Verified:** studying files, a direct link and a live timeline; HDR and SDR renders on macOS, with the HDR
  conversion compared against the camera originals.
- **Verified:** choosing takes, a first cut, HDR render and finished-file check on real camera footage, on macOS.
- **Limits:** matching compares words, so it cannot judge a performance or what a picture shows. A first cut needs
  cutaways and a review. Chinese and Japanese takes can be matched, but only by simple tests so far.
- **Not verified:** `edit build` and `youtube build` against a live project. Their tests use a stand-in for Resolve only.
- **Not verified:** a full download from YouTube or Instagram. YouTube details read correctly; Instagram often asks for a sign-in.
- **Not verified:** a Film desk request end to end from a real phone. The page was tested in a browser with a stand-in for Claude; storing
  and fetching videos was tested on the real artifact.
- **Not verified:** the timeline editor installed as a real app. It was tested in a browser against a stand-in for the desktop API, on copies of two
  real films without their footage, and on generated clips.
- **Verified:** finding candidates on YouTube, taking real travel vlogs apart, and tagging 129 real clips, on macOS. YouTube refuses some
  downloads; those are left out and never worked around.
- **Limits of tags:** they need a Mac. Large, plain things are found reliably. Of the doubtful "maybe" hits about half are wrong, so they are never
  used without a look. Music, effects and natural sound in studied videos are estimates.
- **Not built:** generating illustrative visuals.
- **Untested:** Windows and Linux. The default install paths are in `resolve_tools/connect.py`.
- **Optional, not installed:** the MCP server `samuelgursky/davinci-resolve-mcp`, reviewed in [docs/RESEARCH.md](docs/RESEARCH.md).
- **Licence:** MIT. See [LICENSE](LICENSE).
