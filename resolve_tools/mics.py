"""Which microphone is on which side of a clip, and which side the edit should play.

Some videographers record two microphones into one stereo track: one on the left, one on the
right. Left as it is, a single speaker is heard in one ear only. The usual cure is to send the
speaking microphone to both sides. That is wrong when the other side carries a second person
who can be heard clearly, because it would silence them, so such a stretch is left alone.

The answer depends on the part of the clip that is used, not on the whole file:

    same       both sides carry the same sound: nothing to do
    one-side   one side is silent or only noise: play the other on both sides
    two-mics   two microphones, one person speaking: play their microphone on both sides
    two-voices two people, each clear on their own side: leave left and right as recorded
    quiet      nobody speaks: nothing to do
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from resolve_tools.media import MediaError, is_image, probe, tool

RATE = 16000                # samples per second read from the file
WINDOW = 0.1                # seconds in one level reading
SPEECH = 15                 # a window counts as speech within this many dB of the loud ones
SILENT = -55                # dBFS; nothing louder than this is a close microphone
LEAD = 6                    # one microphone leads when it is this many dB louder
SECOND_SECONDS = 0.8        # a second person must lead for this long in one go ...
BREATH = 3                  # ... where up to this many quiet windows between words do not end it ...
SECOND_LEVEL = 14           # ... and be within this many dB of the main speaker
SAME_DB, SAME_SHAPE = 3, 0.6    # both sides carry one sound

CHANNEL = {"left": 1, "right": 2}


def read(path: Path, start: float = 0.0, seconds: float | None = None):
    """Left and right as an array of shape (samples, 2), or None when the file is not two-channel."""
    from resolve_tools.stabilize import need_numpy
    np = need_numpy()
    if probe(path)["channels"] != 2:
        return None
    length = ["-t", f"{seconds:.3f}"] if seconds else []
    done = subprocess.run([tool("ffmpeg"), "-nostdin", "-v", "error", "-ss", f"{max(start, 0):.3f}", *length, "-i", str(path), "-map", "0:a:0",
                           "-ac", "2", "-ar", str(RATE), "-f", "s16le", "-"], capture_output=True)
    if done.returncode:
        raise MediaError(f"Could not read the sound of {path.name}: {done.stderr.decode(errors='replace')[-300:]}")
    return np.frombuffer(done.stdout, dtype=np.int16).astype(np.float32).reshape(-1, 2) / 32768


def _longest(flags) -> int:
    """The most windows led in one go. The short gaps between words do not end a go, and are not counted."""
    best = run = gap = 0
    for flag in flags:
        gap = 0 if flag else gap + 1
        run = run + 1 if flag else run if gap <= BREATH else 0
        best = max(best, run)
    return best


def judge(sound) -> dict[str, Any]:
    """Decide from the samples of the stretch that will be used. See the module text for the cases."""
    from resolve_tools.stabilize import need_numpy
    np = need_numpy()
    size = int(RATE * WINDOW)
    count = len(sound) // size
    if count < 3:
        return {"case": "quiet", "play": "both", "why": "too short to judge"}
    frames = sound[:count * size].reshape(count, size, 2)
    frames = frames - frames.mean(axis=1, keepdims=True)
    level = 20 * np.log10(np.sqrt((frames ** 2).mean(axis=1)) + 1e-7)
    loud = np.percentile(level, 90, axis=0)
    found: dict[str, Any] = {"left_db": round(float(loud[0]), 1), "right_db": round(float(loud[1]), 1)}
    if loud.max() < SILENT:
        return {"case": "quiet", "play": "both", "why": "no close voice on either side", **found}
    speech = level.max(axis=1) > max(loud.max() - SPEECH, SILENT)
    lead = level[:, 0] - level[:, 1]
    voiced = frames[speech].reshape(-1, 2)
    left, right = voiced[:, 0], voiced[:, 1]
    shape = float((left * right).sum() / (np.sqrt((left ** 2).sum() * (right ** 2).sum()) + 1e-9))
    found["alike"] = round(shape, 2)
    if abs(float(np.median(lead[speech]))) < SAME_DB and shape > SAME_SHAPE:
        return {"case": "same", "play": "both", "why": "left and right carry the same sound", **found}
    main = 0 if float(np.median(lead[speech])) >= 0 else 1
    other = 1 - main
    name, other_name = ("left", "right") if main == 0 else ("right", "left")
    sign = 1 if other == 0 else -1
    main_level = float(np.percentile(level[speech, main], 75))
    second = (sign * lead > LEAD) & (level[:, other] > max(main_level - SECOND_LEVEL, SILENT))
    found["second_seconds"] = round(float(second.sum()) * WINDOW, 1)
    found["second_run"] = round(_longest(second) * WINDOW, 1)
    if found["second_run"] >= SECOND_SECONDS:
        return {"case": "two-voices", "play": "both", **found,
                "why": f"a second person is clear on the {other_name} for {found['second_seconds']} s, so both sides are kept"}
    if loud[other] < SILENT:
        return {"case": "one-side", "play": name, "why": f"only the {name} side carries a voice", **found}
    return {"case": "two-mics", "play": name, "why": f"one person, whose microphone is on the {name}", **found}


def listen(path: str | Path, start: float = 0.0, stop: float | None = None) -> dict[str, Any]:
    """The case for one stretch of a file, in the file's own seconds."""
    path = Path(path)
    sound = read(path, start, None if stop is None else max(stop - start, 0.3))
    if sound is None:
        return {"case": "same", "play": "both", "why": "not a two-channel recording"}
    return judge(sound)


def check(edit: dict[str, Any]) -> list[str]:
    """Scenes in an edit file whose voice setting does not fit how their clip was recorded."""
    from resolve_tools.edit import media_file
    notes = []
    for scene in edit["scenes"]:
        path = media_file(edit, edit["media"][scene["clip"]]["path"])
        if scene.get("mute") or is_image(path) or not probe(path)["has_audio"]:
            continue
        found = listen(path, float(scene["in"]), float(scene["out"]))
        now = edit["media"][scene["clip"]].get("voice", {}).get("channel", "mix")
        want = "mix" if found["play"] == "both" else found["play"]
        if now != want and found["case"] in ("two-mics", "one-side", "two-voices"):
            notes.append(f"scene {scene['id']}: {found['why']}; voice.channel is {now!r}, {want!r} fits better")
    return notes


# ---------------------------------------------------------------- DaVinci Resolve

def mapping(play: str) -> str:
    """The clip setting that plays one microphone on both sides, as Resolve wants it."""
    channel = CHANNEL.get(play)
    channels = [channel, channel] if channel else [1, 2]
    return json.dumps({"track_mapping": {"1": {"channel_idx": channels, "mute": False, "type": "stereo"}}})


def channels_of(item: Any) -> list[int] | None:
    """Which source channels a timeline clip plays on left and right."""
    try:
        tracks = json.loads(item.GetSourceAudioChannelMapping() or "{}").get("track_mapping", {})
    except (TypeError, ValueError):
        return None
    return next(iter(tracks.values()), {}).get("channel_idx") if tracks else None


def assign(item: Any, play: str) -> None:
    """Set one timeline clip's left and right. The media pool clip and the file stay as they are."""
    if play not in CHANNEL:
        return
    want = [CHANNEL[play]] * 2
    if not item.SetSourceAudioChannelMapping(mapping(play)) or channels_of(item) != want:
        raise MediaError(f"Resolve did not set the audio channels of {item.GetName()!r} to {want}")
