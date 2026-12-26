---
name: davinci-resolve-editor
description: Drive a running DaVinci Resolve Studio project from code. Check the connection, list media bins and timelines, extract a reference timeline as a template, and (only with guardrails) build or edit timelines to match it. Use when the user asks to edit, assemble, inspect or produce a video in DaVinci Resolve, or to follow a reference project.
---

# DaVinci Resolve editor

These tools talk to DaVinci Resolve **Studio** through Blackmagic's official scripting API.
Run them from the project folder (the one containing `pyproject.toml`). After `pip install .`,
the command is `resolve-editor`. Without installing, use `python3 -m resolve_tools`.
Use Python 3.11 or newer.

## 1. Preconditions

Check these before anything else. Each one is a common failure:

- Resolve **Studio** is open, fully loaded, with a project open. The free edition refuses external scripts.
- Preferences > System > General > External scripting using = **Local**.
- The user is on the right project. Read the project name from the check output before you change anything.

## 2. Commands (read-only)

```bash
resolve-editor check                              # connection self-test
resolve-editor inspect                            # bins + timeline summary, cached
resolve-editor inspect --timeline "NAME"          # one timeline in full + its template, cached
resolve-editor inspect --json                     # same report as JSON on stdout
resolve-editor cache status                       # what is cached
python3 -m unittest discover -s tests -v          # offline tests, no Resolve needed
```

Exit code 0 means success. `check` returns 1 when a critical check fails (Resolve unreachable, no project open). `inspect` returns 2 when it cannot finish (no project, unknown timeline); the message says what to fix.

## 3. Where output goes: the cache only

Every generated file goes into the project cache (`.cache/`, or `DAVINCI_EDITOR_CACHE`). The cache is git-ignored, and nothing outside it should hold project data.

- Inspections, templates and checks: written by the commands above. Use the paths they print.
- Transcripts, when a transcription step exists: `resolve/projects/<slug>/transcripts/`.
- Notes from the user or from you: `resolve/projects/<slug>/notes/`.
- Never write project data into the repository, and never commit anything under `.cache/`.

## 4. Guardrails for writing to a project

Read-only is the default. Before any write:

1. **Never edit the user's original timelines.** Duplicate first with `timeline.DuplicateTimeline("<name> - v2")` and work on the copy.
2. **Ask before** `SaveProject`, `ExportProject`, deleting a timeline or a clip, moving media, starting a render, or uploading. These are hard to undo or outward-facing.
3. **Do not run scripts from unknown sources** in Resolve's Scripts menu or Console. Keep Resolve's automatic scripted actions on "Allow safe".
4. **Do not** call the deprecated Database APIs. Use the ProjectLibrary APIs (Resolve 21.2 changelog).
5. **No music until the user asks for it.** Leave the music track empty, also when the reference timeline has one.
6. **Two microphones on one track:** before placing a talking clip, run `resolve-editor footage mics CLIP --from S --to S`. Set the
   timeline clip's audio so the presenter's channel plays on left and right (`mics.assign`), also when someone else is heard on the other
   channel. Keep both channels only when two hosts are seen on screen talking to each other. Change the timeline clip, never the media pool clip.
   Reading the setting back proves nothing: Resolve 21.2.1 plays and exports both microphones until the clip is switched off and on
   again, which `mics.assign` does. Check the sound (`mics.played` on an export, or the user's ears) before saying it worked.
   Exporting saves the project, and exporting a range leaves in and out marks on the timeline: say so, and clear the marks.
7. After each write, re-run `resolve-editor inspect --timeline "<name>"` and compare the new `track_counts` and item names with the template. Report any difference. Do not claim success without this check.

## 5. Template workflow (follow a reference project)

1. Extract the reference: `resolve-editor inspect --timeline "<reference>"`. The command prints the template path in the cache.
   The template gives the track layout, the track names, item counts, and the most-used clip names.
2. Map the media bins to roles: A-roll (interview or talent), B-roll, drone, stills, music, SFX, subtitles.
3. Duplicate the reference timeline. Name the copy for the new version, for example `<reference> - draft`.
4. Replace media item by item using `MediaPool.AppendToTimeline` or `CreateTimelineFromClips`, keeping the reference track order.
5. Verify against the template, then hand the timeline to the user for review before any render.

## 6. API reference (verified against the bundled `DaVinciResolveScript.pyi`)

| Object | Methods used here |
|---|---|
| `Resolve` | `GetProductName`, `GetVersionString`, `GetProjectManager`, `GetCurrentPage`, `OpenPage` |
| `ProjectManager` | `GetCurrentProject`, `GetCurrentProjectLibrary`, `GetProjectLibraryList` |
| `Project` | `GetName`, `GetSetting("timelineFrameRate" / "timelineResolutionWidth" / ...)`, `GetMediaPool`, `GetTimelineCount`, `GetTimelineByIndex`, `GetCurrentTimeline`, `SetCurrentTimeline` |
| `MediaPool` | `GetRootFolder`, `CreateEmptyTimeline`, `CreateTimelineFromClips`, `AppendToTimeline`, `ImportTimelineFromFile` |
| `Folder` | `GetName`, `GetClipList`, `GetSubFolderList` |
| `MediaPoolItem` | `GetClipProperty()` (no argument returns a dict), `GetName` |
| `Timeline` | `GetName`, `GetSetting`, `GetStartFrame`, `GetEndFrame`, `GetStartTimecode`, `GetTrackCount`, `GetTrackName`, `GetItemListInTrack`, `DuplicateTimeline` |
| `TimelineItem` | `GetName`, `GetStart`, `GetEnd`, `GetDuration`, `GetMediaPoolItem`, `SetStart`, `SetEnd` (21.2+) |

Track types are the strings `"video"`, `"audio"` and `"subtitle"`. Positions are **frames**, not seconds.

## 7. Pitfalls

- A timeline may start at a non-zero timecode, such as 01:00:00:00. Read `GetStartFrame()` instead of assuming zero.
- Subtitles are a real track type. Count them separately from video and audio.
- The same clip can appear in several timelines. Check which timeline you are editing before you move anything.
- An empty timeline is a blank target only with the user's agreement.
- Drop-frame is not modelled by `inspect`. Timecodes use the nominal frame rate.

## 8. Editing without Resolve

When Resolve is closed, blocked or not wanted, use the `standalone-video-editor` skill. It can study a
timeline in the open project, render the finished video itself, and rebuild the edit as a new timeline
with `resolve-editor edit build`, which is the only command here that writes to a project.

## 9. Optional MCP route

For interactive agent control of Resolve, the open-source `samuelgursky/davinci-resolve-mcp`
(MIT) is the most mature option. It is not installed. See `docs/RESEARCH.md` for the review and
the risks, including its offline server that edits project files without Resolve open.

## Maps

When a film needs a map, directions, or a drive from one place to another, use the `draw-map` skill
(`skills/draw-map/SKILL.md`). It makes a finished clip from real roads. Place it like any other clip.
