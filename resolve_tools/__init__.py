"""Inspect DaVinci Resolve projects, study reference videos, and edit with or without Resolve.

Modules:
  cli              the `resolve-editor` command
  connect          find and load Blackmagic's scripting module, return the live app
  check            connection self-test
  inspect_project  media bins, timelines, track layouts and templates
  study            learn from a video file, a link or a Resolve timeline
  edit             the edit file: loading, checking and placing on frames
  render           make the finished video with ffmpeg and Pillow
  build            rebuild an edit as a new Resolve timeline (the only module that writes to Resolve)
  color            HDR and SDR conversion, with no look applied
  media            ffmpeg and ffprobe helpers
  cache            the git-ignored project cache that holds everything generated
"""

__version__ = "0.2.0"
