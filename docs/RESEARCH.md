# Research: open-source ways to drive DaVinci Resolve

Survey date: 2026-12-23. Tested target: DaVinci Resolve Studio 21.2.1 on macOS, Python 3.11 to 3.15.

## What I read directly vs. what I only saw in search results

- **Read in full or in part:** Blackmagic's own scripting docs bundled with the local install
  (`README.md`, `CHANGELOG.md`, `DaVinciResolveScript.pyi`, `Modules/DaVinciResolveScript.py`);
  the README and `docs/SKILL.md` of [samuelgursky/davinci-resolve-mcp](https://github.com/samuelgursky/davinci-resolve-mcp);
  the README of [lordhoell/davinci-resolve-mcp](https://github.com/lordhoell/davinci-resolve-mcp).
- **Search snippets only (not opened):** every other project listed below. Treat their numbers as claims until checked.

## Recommendation

1. **Core: our own thin layer on the official API** (`resolve_tools/`). Standard library only, about
   a few hundred lines, fully readable. It has no third-party code running inside the user's Resolve session.
   It has been tested live on macOS.
2. **Optional, later: an MCP server** for interactive agent control. Best candidate is
   `samuelgursky/davinci-resolve-mcp`. Install only after reading its code, and keep it on the
   live Resolve path, not the offline one.
3. **Skills:** the `SKILL.md` in `skills/davinci-resolve-editor/` is ours. Community SKILL.md files
   exist (see below), but they describe other people's tooling, so read them before installing.

## Landscape

| Project | What it is | Claimed scope | Requirements | Evidence level | Notes |
|---|---|---|---|---|---|
| **Blackmagic Scripting API** (bundled) | Official Python and Lua API | Full API | Studio for external scripts; Python 3.6+ | Read locally and tested live | The foundation for everything here |
| [samuelgursky/davinci-resolve-mcp](https://github.com/samuelgursky/davinci-resolve-mcp) | MCP server over the official API, plus a control panel and npm installer | README: 37 grouped tools (390 in full mode), "100% API coverage", MIT | Studio 18.5+, Python 3.10+ | README and SKILL.md read | Has `docs/SKILL.md`. Includes an offline server that edits project files without Resolve open, which is risky on a live project. Free-edition bridge installs a script into Resolve |
| [lordhoell/davinci-resolve-mcp](https://github.com/lordhoell/davinci-resolve-mcp) | MCP server plus a Claude Code skill | README: 440+ tools, MIT | Studio 19.0+, Python 3.10+ | README read | Built on the 20.2.2 API. Object-registry design for Fusion nodes. Largest tool count, so check it covers the paths you use |
| [tooflex/davinci-resolve-mcp](https://github.com/tooflex/davinci-resolve-mcp) | Smaller MCP server | 32 tools plus read-only resources | Studio 18+, CPython 3.10 or 3.11 (imports `imp`) | Search snippet | Good read-only reference |
| [resolve-mcp on PyPI](https://pypi.org/project/resolve-mcp/) | MCP server | Claims 215+ tools, API v20.3 | Python 3.11+, MIT | Search snippet | Publisher's own claim |
| Aedelon `davinci-mcp` | MCP server | 299 actions across 17 domains | Unknown | Search snippet | Very few stars, early stage |
| [pedrolabonia/pydavinci](https://github.com/pedrolabonia/pydavinci) | Pythonic wrapper | Not checked | Studio 17 via pip; Resolve 18 via git | Search snippet | Older API generation |
| [mhadifilms/dvr](https://github.com/mhadifilms/dvr) | Wrapper that auto-finds the scripting library | Not checked | Unknown | Search snippet | Useful idea: path discovery |
| [thatcherfreeman/resolve-scripts](https://github.com/thatcherfreeman/resolve-scripts) | Collection of scripts | Not checked | Unknown | Search snippet | Good source of real examples |
| [diop/davinci-resolve-api](https://github.com/diop/davinci-resolve-api) | Unofficial API docs site | Not checked | Dated 2018 | Search snippet | May be outdated. Prefer the bundled `.pyi` |
| [Davinci-Resolve-Clip-Loader](https://github.com/belongtothenight/Davinci-Resolve-Clip-Loader) | Clip loading script | Not checked | Unknown | Search snippet | Media-pool automation example |
| [terminalskills davinci-resolve SKILL.md](https://skills.sh/terminalskills/skills/davinci-resolve) | Skill for Claude Code | Not checked | Unknown | Search snippet | Copy-to-`~/.claude/skills` install |
| [alivirgo davinci-resolve SKILL.md](https://www.skillsdirectory.com/skills/alivirgo-davinci-resolve) | Skill | Not checked | Unknown | Search snippet | Installs with npx |
| [ChaiWithJai/davinci-resolve-claude-skills](https://skillsmp.com/creators/chaiwithjai/davinci-resolve-claude-skills) | Four free skills | Not checked | Unknown | Search snippet | |
| [davinci-resolve-cli on PyPI](https://pypi.org/project/davinci-resolve-cli/0.2.1/) | CLI with a bundled SKILL.md | Not checked | Unknown | Search snippet | |
| [Agensi Free Controller](https://www.agensi.io/skills/davinci-resolve-free-controller) | Instructions only, needs an MCP server | Resolve 21.0.4 Free, Windows | Free edition | Search snippet | Free edition is not what we have |

No official Blackmagic skill or MCP server was found.

## Caveats that matter here

- **Studio is required** for external scripting. Resolve 21.1 moved Python scripting to Studio
  (samuelgursky README). The tested setup, Studio 21.2.1.7, passed the live connection check.
- **Minimum versions disagree between projects** (Studio 18, 18.5, 19). Resolve 21.2 is above all of them.
- **Python 3.12 removed `imp`**, which some older projects still import. Blackmagic's module handles
  this itself (it uses `importlib` on Python 3.5+). Our tools run on 3.11 and newer. Projects that
  import `imp` directly need 3.11 or lower.
- **Offline or file-level editing** (the Node "advanced" server in samuelgursky's project) can
  change a project while Resolve is closed or not watching. Keep it away from live projects.
- **Windows and Linux paths** in `resolve_tools/connect.py` are the documented defaults. They are untested.

## Sources

- Blackmagic Resolve 21.2.1 scripting docs, installed locally: `/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting/` (`README.md`, `CHANGELOG.md`, `DaVinciResolveScript.pyi`)
- https://github.com/samuelgursky/davinci-resolve-mcp (README and `docs/SKILL.md`, read)
- https://github.com/lordhoell/davinci-resolve-mcp (README, read)
- Other links are listed in the table above, from search results only.
