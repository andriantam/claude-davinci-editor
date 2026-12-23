"""Read-only tools for DaVinci Resolve Studio, built on Blackmagic's official scripting API.

Modules:
  cli              the `resolve-editor` command
  connect          find and load Blackmagic's scripting module, return the live app
  check            connection self-test
  inspect_project  media bins, timelines, track layouts and templates
  cache            the git-ignored project cache that holds everything generated
"""

__version__ = "0.1.0"
