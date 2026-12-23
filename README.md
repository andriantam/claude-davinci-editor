# Claude Video Editor

Edit video with Claude. Claude Code reads your footage and script, arranges a first cut, grades, captions
and stabilises it, and renders an HDR file with ffmpeg. With DaVinci Resolve Studio it can also study a
finished film, build a long presenter-led video as a new timeline, or rebuild an edit in Resolve.

It has two parts:

- **The `resolve-editor` command**, a Python package. The Resolve part uses only the standard library and
  Blackmagic's official scripting API. The editing part needs ffmpeg.
- **Three agent skills** that tell Claude Code how to use the command, in what order, and what it must
  never do without asking.

## What it can do

| Area | Capabilities |
|---|---|
| **DaVinci Resolve Studio** | Check the connection. List media bins and timelines. Extract a timeline's track layout as a reusable template. Study a timeline's exact text, fonts and sounds. Outline a finished long film. Build an edit or a long film as a new timeline. Assign microphones so a single speaker plays on both sides. |
| **Finished video, no Resolve** | Scan a shoot with speech transcripts and picture sheets. Match each script line to the best take. Arrange a first cut in script order. Caption word by word, with numbers counting up. Grade, stabilise and add an end card. Render 10-bit HDR HLG, or an ordinary-screen copy. Check the finished file for length, cuts, borders, shake, loudness and missing words. |
| **Studying a reference** | Learn from a video file, a public YouTube or Instagram link, or a Resolve timeline: cut points, pace, speech, loudness, a beat sheet and picture sheets. You take the method, not the footage. |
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

Music is never added. When a camera recorded two microphones on one track, the speaker's side plays on both
sides, unless a second person is clearly heard on the other.

## Commands

| Command | What it does | Writes |
|---|---|---|
| `resolve-editor check` | Connection self-test: interpreter, install paths, live connection, edition, project, bins, timelines | cache: `resolve/checks/` |
| `resolve-editor inspect` | Media bins and a summary of every timeline | cache: project `inspect/` |
| `resolve-editor inspect --timeline NAME` | Adds the full item list and a reusable template for one timeline | cache: `inspect/timelines/`, `templates/` |
| `resolve-editor inspect --json` | Prints the report as JSON, for scripts | cache, as above |
| `resolve-editor study SOURCE` | Studies a video file or public link: cuts, pace, speech, loudness, picture sheets | cache: `studies/` |
| `resolve-editor study --timeline NAME` | The same for a Resolve timeline, with its exact text, fonts and sounds | cache: `studies/` |
| `resolve-editor footage scan FOLDER... --name X` | Transcribes a shoot and makes picture sheets. Run again to add clips | cache: `footage/` |
| `resolve-editor footage match X script.txt` | The best takes for every script line, and the lines nobody said | nothing |
| `resolve-editor footage mics FILE...` | Says which microphone is on which side, and which one to play. `--from` and `--to` judge one stretch | nothing |
| `resolve-editor edit new NAME [--study X]` | Starts an edit file, with a study's shape and pace if given | cache: `edits/` |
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
| `resolve-editor cache path` / `status` | Shows where the cache is, and what it holds | nothing |
| `resolve-editor cache clear TARGET --yes` | Deletes the checks, one project's cache, a study with `study:NAME`, or a footage index with `footage:NAME`. Never an edit | nothing outside the cache |

Exit codes: `check` returns `1` when a critical check fails, such as Resolve not being reachable. `inspect` and
`cache clear` return `2` when they cannot finish, for example no project open, an unknown timeline, or a clear of
something that is not cached. `study`, `footage`, `edit` and `youtube` return `2` with a message when they cannot
finish. `edit verify` and `youtube verify` return `1` when something needs a look. `cache clear`, `edit build`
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
  footage/<slug>/                              footage.json, footage.md, transcripts and picture sheets
  edits/<slug>/                                edit.json, script, transcripts and finished videos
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
| [standalone-video-editor](skills/standalone-video-editor/SKILL.md) | Choosing footage, arranging, grading, captioning, stabilising and exporting a finished video without Resolve |
| [youtube-longform-editor](skills/youtube-longform-editor/SKILL.md) | Studying long presenter-led films in Resolve, and building new ones in the same format |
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
They point the cache at a temporary folder, so they never touch your real cache. On 2026-12-23, all 89 passed.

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
  study, footage, mics, edit, render, review, color, stabilize, media, cache    without Resolve, and shared
skills/            the three agent skills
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
- **Not built:** generating illustrative visuals.
- **Untested:** Windows and Linux. The default install paths are in `resolve_tools/connect.py`.
- **Optional, not installed:** the MCP server `samuelgursky/davinci-resolve-mcp`, reviewed in [docs/RESEARCH.md](docs/RESEARCH.md).
- **Licence:** MIT. See [LICENSE](LICENSE).
