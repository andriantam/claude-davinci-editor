# davinci-resolve-tools

Read-only tools for **DaVinci Resolve Studio** projects, built on Blackmagic's official scripting API.
They check the connection, list media bins and timelines, and turn a reference timeline into a
track-layout template you can follow for new versions. An agent skill sits on top for guarded editing.

No third-party Python packages. Everything the tools generate goes to one git-ignored cache.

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

## Commands

| Command | What it does | Writes |
|---|---|---|
| `resolve-editor check` | Connection self-test: interpreter, install paths, live connection, edition, project, bins, timelines | cache: `resolve/checks/` |
| `resolve-editor inspect` | Media bins and a summary of every timeline | cache: project `inspect/` |
| `resolve-editor inspect --timeline NAME` | Adds the full item list and a reusable template for one timeline | cache: `inspect/timelines/`, `templates/` |
| `resolve-editor inspect --json` | Prints the report as JSON, for scripts | cache, as above |
| `resolve-editor cache path` / `status` | Shows where the cache is, and what it holds | nothing |
| `resolve-editor cache clear NAME --yes` | Deletes the checks, or one project's cache | nothing outside the cache |

Exit codes: `check` returns `1` when a critical check fails, such as Resolve not being reachable. `inspect` and `cache clear` return `2` when they cannot finish, for example no project open, an unknown timeline, or a clear of something that is not cached. `cache clear` returns `1` without `--yes`. Any success returns `0`.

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
```

Delete a project's cache with `resolve-editor cache clear <project name> --yes`. Nothing in the
repository depends on it.

## Configuration

Highest priority first:

| Setting | Environment variable | `config.json` key | Default |
|---|---|---|---|
| Scripting API folder | `RESOLVE_SCRIPT_API` | `script_api` | the Blackmagic install location for this OS |
| fusionscript library | `RESOLVE_SCRIPT_LIB` | `script_lib` | the Blackmagic install location for this OS |
| Cache folder | `DAVINCI_EDITOR_CACHE` | none | `<project folder>/.cache` |

`config.json` lives at `<cache folder>/config.json`. Keep machine-specific paths there, not in the repository.

## Agent skill

The skill in [skills/davinci-resolve-editor/SKILL.md](skills/davinci-resolve-editor/SKILL.md) tells an
agent how to use these tools, what it must never do without asking, and how to follow a reference
timeline. To load it in Claude Code, copy it to your skills folder:

```bash
mkdir -p ~/.claude/skills/davinci-resolve-editor
cp skills/davinci-resolve-editor/SKILL.md ~/.claude/skills/davinci-resolve-editor/
```

## Development

```bash
python3 -m unittest discover -s tests -v
```

The 23 offline tests need no Resolve. They point the cache at a temporary folder, so they never touch your real cache.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `scriptapp returned None` | Resolve is not open or not finished loading, external scripting is set to None, or the edition is free. |
| `No project is open` | Open a project in Resolve, then run again. |
| `Could not import DaVinciResolveScript` | Set `RESOLVE_SCRIPT_API` and `RESOLVE_SCRIPT_LIB`, or add them to `<cache>/config.json`. |
| `Python ... needs 3.11+` | Install a newer Python, then install this package with that interpreter. |

## Layout

```
resolve_tools/     the package: cli, connect, check, inspect_project, cache
skills/            agent skill (SKILL.md)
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
- **Not built:** timeline writes and renders. The skill describes the guarded write workflow, but nothing writes to a project yet.
- **Not built:** illustrative visuals and transcription. Their tooling is undecided.
- **Untested:** Windows and Linux. The default install paths are in `resolve_tools/connect.py`.
- **Not chosen:** a licence. Add one before publishing.
- **Optional, not installed:** the MCP server `samuelgursky/davinci-resolve-mcp`, reviewed in [docs/RESEARCH.md](docs/RESEARCH.md).
