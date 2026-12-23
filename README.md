# davinci-resolve-tools

Two ways to work on video, each with an agent skill on top:

- **With DaVinci Resolve Studio:** check the connection, list bins and timelines, and turn a reference
  timeline into a track-layout template. Read-only, through Blackmagic's official scripting API.
- **Without Resolve:** scan a shoot, match a script to the best takes, arrange a first cut, grade, caption
  and stabilise it, and render an HDR video with ffmpeg. It can also study a reference first (a video
  file, a YouTube or Instagram link, or a Resolve timeline). The edit can then be
  rebuilt as a Resolve timeline.

The Resolve tools need no third-party Python packages. Everything generated goes to one git-ignored cache.

## Requirements

- **DaVinci Resolve Studio.** The free edition refuses external scripts. Tested on Studio 21.2.1, macOS.
- **Python 3.11 or newer.**
- Resolve preference **System > General > External scripting using = Local**.

## Install

```bash
cd davinci-resolve-tools
pip install .            # or `pip install -e .` while developing
resolve-editor check
```

Without installing, run from the project folder: `python3 -m resolve_tools check`.

### Editing outside Resolve

Needs **ffmpeg** and the optional packages (Pillow for titles, yt-dlp for links, Whisper for speech):

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e '.[standalone]'
```

Resolve does not have to be installed for this part. The first transcript downloads a speech model.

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
| `resolve-editor edit new NAME [--study X]` | Starts an edit file, with a study's shape and pace if given | cache: `edits/` |
| `resolve-editor edit new NAME --script script.txt --footage X` | Starts with a first cut: best takes in order, trimmed and captioned. `--take 3=CLIP` picks another | cache: `edits/` |
| `resolve-editor edit stills NAME` | Graded frames with their text, in seconds. Options: `--at S...`, `--compare` | cache: `edits/` |
| `resolve-editor edit white NAME CLIP --at S --box X Y W H` | Measures a white object for the grade. `--save` stores it | cache: `edits/` |
| `resolve-editor edit words NAME` | Transcribes the clips used, so text appears as it is said | cache: `edits/` |
| `resolve-editor edit check NAME` | Lists every mistake before rendering | nothing |
| `resolve-editor edit render NAME` | Makes the finished video. Options: `--draft`, `--max-mb N`, `--sdr-copy`, `-o FILE` | cache: `edits/`, or `-o` |
| `resolve-editor edit verify NAME` | Checks the finished file: length, cuts, borders, shake, HDR, loudness, and words with `--speech` | nothing |
| `resolve-editor edit build NAME --yes` | Rebuilds the edit as a **new timeline in the open Resolve project** | the Resolve project, unsaved; two LUTs in Resolve's LUT folder |
| `resolve-editor cache path` / `status` | Shows where the cache is, and what it holds | nothing |
| `resolve-editor cache clear NAME --yes` | Deletes the checks, one project's cache, a study with `study:NAME`, or a footage index with `footage:NAME`. Never an edit | nothing outside the cache |

Exit codes: `check` returns `1` when a critical check fails, such as Resolve not being reachable. `inspect` and `cache clear` return `2` when they cannot finish, for example no project open, an unknown timeline, or a clear of something that is not cached. `study`, `footage` and `edit` return `2` with a message when they cannot finish, and `edit verify` returns `1` when something needs a look. `cache clear` and `edit build` return `1` without `--yes`. Any success returns `0`.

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

## Editing outside Resolve

1. **Study** a reference, if there is one, and read its `study.md` and picture sheets.
2. **Choose:** `footage scan` the shoot, then `footage match` it to the script.
3. **Arrange:** `edit new --script --footage` writes a first cut. Add cutaways and refine it by hand or with an agent.
   Format: [edit-format.md](skills/standalone-video-editor/reference/edit-format.md).
4. **Look:** `edit stills --compare` shows colour and text without rendering.
5. **Render and verify.** Text appears word by word as it is said, large numbers count up, and `edit verify` checks the file.

`stabilize` smooths handheld shake without leaving 10-bit HDR. New edits start with a light `grade`; remove it to
keep the colour as recorded. HDR footage is delivered as one 10-bit HLG file (HEVC), the format iPhones
record, which is backward compatible with ordinary screens. `--sdr-copy` adds a separate H.264 file.

Links are fetched without signing in. When a site asks for a sign-in, save the video yourself and study
the file. Study other people's videos for method; do not reuse their footage, music or words without permission.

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
| [davinci-resolve-editor](skills/davinci-resolve-editor/SKILL.md) | Working in a Resolve project, and what must never be done without asking |

Claude Code finds both by itself inside this folder, through `.claude/skills/`. To use them everywhere:

```bash
mkdir -p ~/.claude/skills && cp -R skills/* ~/.claude/skills/
```

## Development

```bash
python3 -m unittest discover -s tests -v
```

The offline tests need no Resolve. Those that render a small video are skipped without ffmpeg and Pillow. They point the cache at a temporary folder, so they never touch your real cache.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `scriptapp returned None` | Resolve is not open or not finished loading, external scripting is set to None, or the edition is free. |
| `No project is open` | Open a project in Resolve, then run again. |
| `Could not import DaVinciResolveScript` | Set `RESOLVE_SCRIPT_API` and `RESOLVE_SCRIPT_LIB`, or add them to `<cache>/config.json`. |
| `Python ... needs 3.11+` | Install a newer Python, then install this package with that interpreter. |

## Layout

```
resolve_tools/     the package. Resolve: connect, check, inspect_project, build. Standalone: footage, study, edit, render, review, color, stabilize, media
skills/            agent skills
docs/              tool survey and production playbook
tests/             offline tests
pyproject.toml     packaging; the `resolve-editor` command
```

## Deployment

Resolve runs on the editor's own desktop, so these tools must run there too. A hosted service
cannot reach a local Resolve directly. For a SaaS-style product, it would need a small local agent
that relays commands from the service to these tools.

## Status and limits

- **Verified:** the connection, bin and timeline reads, and track-layout templates, against Studio 21.2.1 on macOS.
- **Verified:** studying files, a direct link and a live timeline; HDR and SDR renders on macOS, with the HDR conversion compared against the camera originals.
- **Verified:** choosing takes, a first cut, HDR render and finished-file check on real camera footage, on macOS.
- **Limits:** matching compares words, so it cannot judge a performance or what a picture shows. A first cut needs cutaways and a review. Chinese and Japanese takes can be matched, but only by simple tests so far.
- **Not verified:** `edit build` against a live project. It is tested against a stand-in for Resolve only.
- **Not verified:** a full download from YouTube or Instagram. YouTube details read correctly; Instagram often asks for a sign-in.
- **Not built:** generating illustrative visuals.
- **Untested:** Windows and Linux. The default install paths are in `resolve_tools/connect.py`.
- **Licence:** MIT. See [LICENSE](LICENSE).
- **Optional, not installed:** the MCP server `samuelgursky/davinci-resolve-mcp`, reviewed in [docs/RESEARCH.md](docs/RESEARCH.md).
