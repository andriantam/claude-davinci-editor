"""Places a finished plan of clips, titles, camera moves and sounds in the open DaVinci Resolve project, as one new timeline.

The skills fill a Motion with what they already worked out. Everything lands as something an editor can change: real clips with
their own speed and framing, titles with real type, camera moves as keyframes on adjustment clips, each sound on its own.

Adds one bin and one timeline. Never touches an existing timeline, never saves the project and never renders.
"""

from __future__ import annotations

import math
import tempfile
from pathlib import Path
from typing import Any

from resolve_tools.fusion import Comp, handles, remap

COLORS = {"Footage": "Blue", "Person": "Navy", "Picture": "Blue", "Camera": "Purple", "Text": "Orange", "Captions": "Yellow", "Graphics": "Teal", "Voice": "Green", "Music": "Violet"}
SPARE = 60 * 55          # titles are made this many seconds in, far from everything, then moved into place


class Motion:
    def __init__(self, name: str, width: int, height: int, fps: float, tracks: list[str], sounds: list[str]):
        self.name, self.w, self.h, self.fps, self.order, self.sound_order = name, width, height, fps, tracks, sounds
        self.items: list[dict[str, Any]] = []
        self.marks: list[tuple[int, str, str, str]] = []
        self.notes: list[str] = []

    # ---- filling the plan. Starts and lengths are timeline frames
    def clip(self, track: str, file: Path, start: int, frames: int, *, source: int = 0, rate: float | None = None, speed: float = 1.0, name: str = "",
             frame: dict[str, float] | None = None, comp: Comp | None = None, lut: str | None = None, still: bool = False, smooth: bool = False) -> dict[str, Any]:
        return self._add(kind="clip", track=track, file=Path(file), start=start, frames=frames, source=source, rate=rate or self.fps, speed=speed, name=name,
                         frame=frame or {}, comp=comp, lut=lut, still=still, smooth=smooth)

    def title(self, track: str, comp: Comp, start: int, name: str) -> dict[str, Any]:
        return self._add(kind="title", track=track, comp=comp, start=start, frames=comp.frames, name=name)

    def camera(self, track: str, start: int, frames: int, name: str, *, size: Any = 1.0, x: Any = 0.0, y: Any = 0.0, angle: Any = 0.0, light: Any = 1.0,
               pivot: tuple[float, float] = (.5, .5)) -> dict[str, Any]:
        """x and y are shares of the frame, angle is clockwise in degrees, light is a gain. Any of them may be keys."""
        return self._add(kind="camera", track=track, start=start, frames=frames, name=name, size=size, x=x, y=y, angle=angle, light=light, pivot=pivot)

    def sound(self, track: str, file: Path, start: int, frames: int, name: str) -> dict[str, Any]:
        return self._add(kind="sound", track=track, file=Path(file), start=start, frames=frames, name=name)

    def mark(self, frame: int, name: str, note: str = "", color: str = "Blue") -> None:
        self.marks.append((frame, name, note, color))

    def _add(self, **item: Any) -> dict[str, Any]:
        if item["frames"] < 1:
            raise ValueError(f"{item['name'] or item['kind']} has no length")
        self.items.append(item)
        return item

    def layout(self) -> tuple[list[str], list[str]]:
        """Give every item a track number. A track whose items overlap becomes two, one above the other."""
        done: list[list[str]] = []
        for order, sound in ((self.order, False), (self.sound_order, True)):
            names: list[str] = []
            for wanted in order:
                mine = [i for i in self.items if i["track"] == wanted and (i["kind"] == "sound") == sound]
                free: list[int] = []
                for item in sorted(mine, key=lambda i: i["start"]):
                    lane = next((k for k, busy in enumerate(free) if busy <= item["start"]), len(free))
                    if lane == len(free):
                        free.append(0)
                    free[lane] = item["start"] + item["frames"]
                    item["lane"] = len(names) + lane + 1
                names += [wanted if k == 0 else f"{wanted} {k + 1}" for k in range(len(free))]
            done.append(names)
        lost = {i["track"] for i in self.items} - set(self.order) - set(self.sound_order)
        if lost:
            raise ValueError(f"no such track: {', '.join(sorted(lost))}")
        return done[0], done[1]

    # ---- into Resolve
    def build(self, project_name: str | None = None) -> dict[str, Any]:
        from resolve_tools.connect import ResolveConnectionError, connect

        video, audio = self.layout()
        for item in self.items:
            if "file" in item and not item["file"].is_file():
                raise ResolveConnectionError(f"File not found: {item['file']}. Nothing was changed.")
        project = connect().GetProjectManager().GetCurrentProject()
        if project is None:
            raise ResolveConnectionError("No project is open in DaVinci Resolve. Open the project and run again.")
        if project_name and project.GetName() != project_name:
            raise ResolveConnectionError(f"The open project is {project.GetName()!r}, not {project_name!r}. Nothing was changed.")
        if self.name in [project.GetTimelineByIndex(i).GetName() for i in range(1, (project.GetTimelineCount() or 0) + 1)]:
            raise ResolveConnectionError(f"There is already a timeline called {self.name!r}. Choose another name with --timeline.")
        self.pool = pool = project.GetMediaPool()
        root = pool.GetRootFolder()
        bin_ = pool.AddSubFolder(root, self.name)
        pool.SetCurrentFolder(bin_)
        self.t = t = pool.CreateEmptyTimeline(self.name)
        if not t:
            raise ResolveConnectionError("Resolve refused to create the timeline. Look for an open message in Resolve, close it, and run again.")
        project.SetCurrentTimeline(t)
        t.SetSetting("useCustomSettings", "1")
        for key, value in (("timelineFrameRate", self.fps), ("timelineResolutionWidth", self.w), ("timelineResolutionHeight", self.h)):
            t.SetSetting(key, str(value))
        if abs(float(t.GetSetting("timelineFrameRate")) - self.fps) > .01:
            raise ResolveConnectionError(f"The timeline runs at {t.GetSetting('timelineFrameRate')} frames a second and needs {self.fps:g}. Set the project's "
                                         f"timeline frame rate to {self.fps:g} before it holds any media. The empty timeline {self.name!r} can be deleted.")
        self.origin = t.GetStartFrame()
        for kind, names in (("video", video), ("audio", audio)):
            while (t.GetTrackCount(kind) or 0) < len(names):
                t.AddTrack(kind, "stereo") if kind == "audio" else t.AddTrack(kind)
            for i, name in enumerate(names):
                t.SetTrackName(kind, i + 1, name)
        files = [str(f) for f in dict.fromkeys(i["file"] for i in self.items if "file" in i)]
        if files:
            pool.ImportMedia(files)
        self.media = {str(c.GetClipProperty("File Path")): c for c in bin_.GetClipList() or [] if c.GetClipProperty("File Path")}
        lost = [f for f in files if f not in self.media]
        if lost:
            raise ResolveConnectionError(f"Resolve could not import: {', '.join(lost)}. The new timeline {self.name!r} was left empty.")
        if any(i.get("lut") for i in self.items):
            project.RefreshLUTList()
        with tempfile.TemporaryDirectory() as folder:
            self.scratch = Path(folder)
            for item in sorted(self.items, key=lambda i: (i["kind"] not in ("clip", "sound"), i["lane"], i["start"])):
                placed = getattr(self, "_" + item["kind"])(item)
                if placed is None:
                    self.notes.append(f"{item['name'] or item['kind']} at {item['start'] / self.fps:.2f}s was not placed")
                    continue
                item["placed"] = placed
                if item["name"]:
                    placed.SetName(item["name"])
                placed.SetClipColor(COLORS.get(item["track"], "Teal"))
        for frame, name, note, color in self.marks:
            t.AddMarker(frame, color, name, note, 1)
        t.SetCurrentTimecode(self._code(0))
        pool.SetCurrentFolder(root)
        return self.check(video, audio)

    def _code(self, frame: int) -> str:
        """Timecode for a frame counted from the start of the timeline."""
        base = round(self.fps)
        n = self.origin + frame
        return f"{n // base // 3600:02d}:{n // base // 60 % 60:02d}:{n // base % 60:02d}:{n % base:02d}"

    def _append(self, item: dict[str, Any], kind: str, first: int, last: int) -> Any:
        start = self.origin + item["start"]
        self.pool.AppendToTimeline([{"mediaPoolItem": self.media[str(item["file"])], "startFrame": first, "endFrame": last, "trackIndex": item["lane"],
                                     "recordFrame": start, "mediaType": 1 if kind == "video" else 2}])
        return next((x for x in self.t.GetItemListInTrack(kind, item["lane"]) or [] if x.GetStart() == start), None)

    def _clip(self, item: dict[str, Any]) -> Any:
        used = max(1, math.ceil(item["frames"] / self.fps * item["speed"] * item["rate"]))
        placed = self._append(item, "video", 0 if item["still"] else item["source"], 1 if item["still"] else item["source"] + used)
        if placed is None:
            return None
        if not item["still"] and abs(item["speed"] - 1) > 1e-4 and not placed.SetSpeed({"Percentage": item["speed"] * 100}):
            self.notes.append(f"set {item['name']!r} to {item['speed'] * 100:.0f}% speed by hand")
        if placed.GetDuration() != item["frames"]:
            placed.SetEnd(self.origin + item["start"] + item["frames"])
        for key, value in {**item["frame"], **({"RetimeProcess": 3} if item["smooth"] else {})}.items():
            placed.SetProperty(key, value)
        if item["comp"] and not self._load(placed, item["comp"]):
            self.notes.append(f"the move on {item['name']!r} was refused")
        if item["lut"] and not placed.SetLUT(1, item["lut"]):
            self.notes.append(f"set the colour LUT {item['lut']} on {item['name']!r} by hand")
        return placed

    def _sound(self, item: dict[str, Any]) -> Any:
        clip = self.media[str(item["file"])]
        rate = float(str(clip.GetClipProperty("FPS") or self.fps).split()[0])
        placed = self._append(item, "audio", 0, max(1, round(item["frames"] / self.fps * rate)))
        if placed is not None and placed.GetDuration() > item["frames"]:
            placed.SetEnd(self.origin + item["start"] + item["frames"])
        return placed

    def _made(self, item: dict[str, Any], make, what: str) -> Any:
        """Make a title or an adjustment clip far away from everything, trim it, then move it to its place."""
        self.t.SetCurrentTimecode(self._code(round(SPARE * self.fps)))
        placed = make(what)
        if not placed:
            return None
        placed.SetEnd(placed.GetStart() + item["frames"])
        if not self.t.MoveItems([placed], {"trackIndex": item["lane"], "startFrame": self.origin + item["start"]}):
            self.t.DeleteClips([placed])
            return None
        return placed

    def _load(self, placed: Any, comp: Comp) -> Any:
        file = self.scratch / "title.comp"
        file.write_text(comp.write(), encoding="utf-8")
        return placed.ImportFusionComp(str(file))

    def _title(self, item: dict[str, Any]) -> Any:
        placed = self._made(item, self.t.InsertFusionTitleIntoTimeline, "Text+")
        if placed and not self._load(placed, item["comp"]):
            self.notes.append(f"the design of {item['name']!r} was refused")
        return placed

    def _camera(self, item: dict[str, Any]) -> Any:
        """Adjustment clips refuse files, so their move is set control by control."""
        placed = self._made(item, self.t.InsertGeneratorIntoTimeline, "Adjustment Clip")
        comp = placed and placed.AddFusionComp()
        if not comp:
            return placed
        comp.Lock()
        try:
            comp.CurrentTime = 0
            tool = comp.AddTool("Transform", -32768, -32768)
            tool.SetAttrs({"TOOLS_Name": "Camera"})
            tool.ConnectInput("Input", comp.FindTool("MediaIn1"))
            last = tool
            tool.Pivot = {1: item["pivot"][0], 2: 1 - item["pivot"][1]}
            tool.Edges = 3                                      # mirrored, so a move never uncovers black
            tool.MotionBlur, tool.Quality, tool.ShutterAngle = 1, 8, 220
            self._keys(comp, tool, "Size", item["size"])
            self._keys(comp, tool, "Angle", remap(item["angle"], lambda v: -v))
            x, y = remap(item["x"], lambda v: .5 + v), remap(item["y"], lambda v: .5 - v)
            if isinstance(x, list) or isinstance(y, list):
                tool.Center = comp.XYPath()
                path = tool.Center.GetConnectedOutput().GetTool()
                for axis, keys in (("X", x), ("Y", y)):
                    spline = next(i for i in path.GetInputList().values() if i.GetAttrs()["INPS_ID"] == axis).GetConnectedOutput().GetTool()
                    spline.SetKeyFrames(self._table(keys if isinstance(keys, list) else [(0, keys)]), True)
            else:
                tool.Center = {1: x, 2: y}
            if isinstance(item["light"], list):
                last = comp.AddTool("BrightnessContrast", -32768, -32768)
                last.SetAttrs({"TOOLS_Name": "Flash"})
                last.ConnectInput("Input", tool)
                last.ClipWhite = 1
                self._keys(comp, last, "Gain", item["light"])
            comp.FindTool("MediaOut1").ConnectInput("Input", last)
        finally:
            comp.Unlock()
        return placed

    @staticmethod
    def _table(keys: list[tuple]) -> dict[float, dict[Any, Any]]:
        """Keys the way the scripting side wants them: handles counted from their own key."""
        table: dict[float, dict[Any, Any]] = {}
        for frame, value, left, right, straight in handles(keys):
            table[frame] = {1: value}
            for side, at in (("LH", left), ("RH", right)):
                if at and not straight:
                    table[frame][side] = {1: at[0] - frame, 2: at[1] - value}
        return table

    def _keys(self, comp: Any, tool: Any, control: str, keys: Any) -> None:
        if not isinstance(keys, list) or len(keys) == 1:
            setattr(tool, control, keys[0][1] if isinstance(keys, list) else keys)
            return
        spline = comp.BezierSpline()
        setattr(tool, control, spline)
        spline.SetKeyFrames(self._table(keys), True)

    def check(self, video: list[str], audio: list[str]) -> dict[str, Any]:
        """Read the finished timeline back and compare it with the plan."""
        wrong = []
        for item in self.items:
            placed = item.get("placed")
            if placed is None:
                continue
            kind, lane = (placed.GetTrackTypeAndIndex() or ["?", 0])[:2]
            got = (placed.GetStart() - self.origin, placed.GetDuration(), lane)
            # Sound may be a frame out: audio files are not cut on picture frames.
            slack = 1 if item["kind"] == "sound" else 0
            if got[0] != item["start"] or abs(got[1] - item["frames"]) > slack or got[2] != item["lane"]:
                wrong.append(f"{item['name'] or item['kind']}: at {got[0]} for {got[1]} on track {got[2]}, planned {item['start']} for {item['frames']} on {item['lane']}")
            if item["kind"] in ("title", "camera") and not placed.GetFusionCompCount():
                wrong.append(f"{item['name']}: has no composition")
        found = sum(len(self.t.GetItemListInTrack(k, i + 1) or []) for k, names in (("video", video), ("audio", audio)) for i in range(len(names)))
        planned = sum("placed" in i for i in self.items)
        if found != planned:
            wrong.append(f"{found} items on the timeline, {planned} planned")
        kinds = {k: sum(i["kind"] == k and "placed" in i for i in self.items) for k in ("clip", "title", "camera", "sound")}
        return {"timeline": self.name, "tracks": [*video, *audio], "items": kinds, "notes": self.notes, "wrong": wrong}


def framing(info: tuple[int, int], size: tuple[int, int], zoom: float = 1.0, focus: tuple[float, float] = (.5, .5)) -> dict[str, float]:
    """Resolve's own zoom and position for a clip that covers the frame, with `focus` as near the middle as its edges allow."""
    (w, h), (W, H) = info, size
    cover = max(W / w, H / h)
    full = (w * cover, h * cover)                                # the size at Resolve's "fill", before zoom
    dx = max(-(full[0] * zoom - W) / 2, min((.5 - focus[0]) * full[0] * zoom, (full[0] * zoom - W) / 2))
    dy = max(-(full[1] * zoom - H) / 2, min((.5 - focus[1]) * full[1] * zoom, (full[1] * zoom - H) / 2))
    # Position counts in shares of the filled picture, scaled to the frame.
    return {"Scaling": 3, "ZoomX": round(zoom, 5), "ZoomY": round(zoom, 5), "Pan": round(dx * W / full[0], 3), "Tilt": round(-dy * H / full[1], 3)}
