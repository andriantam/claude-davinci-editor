"""Which microphone is on which side of a clip, and which side the edit should play.

Some videographers record two microphones into one stereo track: one on the left, one on the
right. One presenter means one microphone, played on both sides. The other microphone often hears
the other host chatting on a break or rehearsing, however clearly, and that must stay out.

Both microphones are kept only when two hosts are seen talking to each other. Sound alone cannot
show that, so it is never decided here: someone looks at the picture and asks for "both" by hand.

The case depends on the part of the clip that is used, not on the whole file:

    same       both sides carry the same sound: play one of them on both sides
    one-side   one side is silent or only noise: play the other on both sides
    two-mics   two microphones, one person speaking: play their microphone on both sides
    two-voices a second person is clear on the other side: play the presenter's microphone only
    quiet      nobody speaks: nothing to do

A presenter keeps the same side for a whole shoot, so the clear takes settle the doubtful ones: see settle().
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
STEP, SLACK = 1.0, 0.3      # seconds compared at a time in a finished film, and how far its sound may be shifted
COARSE = 4                  # samples averaged into one for that, so a voice stays in step while it drifts a little
APART = 5                   # one microphone is heard alone when the other is this many times weaker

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
        return {"case": "same", "play": "left", "why": "left and right carry the same sound", **found}
    main = 0 if float(np.median(lead[speech])) >= 0 else 1
    other = 1 - main
    name, other_name = ("left", "right") if main == 0 else ("right", "left")
    sign = 1 if other == 0 else -1
    main_level = float(np.percentile(level[speech, main], 75))
    second = (sign * lead > LEAD) & (level[:, other] > max(main_level - SECOND_LEVEL, SILENT))
    found["second_seconds"] = round(float(second.sum()) * WINDOW, 1)
    found["second_run"] = round(_longest(second) * WINDOW, 1)
    if found["second_run"] >= SECOND_SECONDS:
        return {"case": "two-voices", "play": name, **found,
                "why": f"the {name} leads; a second person on the {other_name}, clear for {found['second_seconds']} s, is left out"}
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


def settle(found: dict[str, dict[str, Any]], side: str | None = None) -> list[str]:
    """Give one presenter the same side in every take, and return what a person should look at.

    `side` is the presenter's side when it is known; every take then plays it. Without it, the takes with one
    clear voice decide for the doubtful ones, but only when they all agree. `found` is changed in place.
    """
    clear = {name: f["play"] for name, f in found.items() if f["case"] in ("one-side", "two-mics")}
    if side is None:
        if len(set(clear.values())) > 1:
            rare = min(CHANNEL, key=lambda s: sum(p == s for p in clear.values()))
            odd = ", ".join(name for name, play in clear.items() if play == rare)
            return [f"the voice is on the {rare} in {odd}, and on the other side in the rest: look at who is on screen there, and name the presenter's side"]
        side = next(iter(clear.values()), None)
    if side is None:
        return []
    notes = []
    for name, f in found.items():
        if f["play"] not in CHANNEL or f["play"] == side:
            continue
        if f.get(f"{side}_db", 0) < SILENT:
            notes.append(f"{name}: nothing on the {side}, the presenter's side, so the {f['play']} plays: look at who is on screen")
            continue
        if f["case"] != "same":
            notes.append(f"{name}: the {f['play']} is louder, but the presenter's microphone is on the {side}, so the {side} plays: look at who is on screen")
        f.update(play=side, why=f"the presenter's microphone is on the {side}")
    return notes


def check(edit: dict[str, Any]) -> list[str]:
    """Scenes in an edit file whose voice setting does not fit how their clip was recorded."""
    from resolve_tools.edit import media_file
    notes, heard = [], {}
    for scene in edit["scenes"]:
        path = media_file(edit, edit["media"][scene["clip"]]["path"])
        if scene.get("mute") or is_image(path) or not probe(path)["has_audio"]:
            continue
        heard[scene["id"]] = {**listen(path, float(scene["in"]), float(scene["out"])),
                              "now": edit["media"][scene["clip"]].get("voice", {}).get("channel", "mix")}
    settle(heard)                                          # a reel may have several presenters, so its notes are left out
    for name, found in heard.items():
        now, want = found["now"], found["play"]
        if now != want and found["case"] in ("two-mics", "one-side", "two-voices"):
            keep = ". Keep 'mix' only if both hosts are seen talking to each other" if now == "mix" and found["case"] == "two-voices" else ""
            notes.append(f"scene {name}: {found['why']}; voice.channel is {now!r}, {want!r} fits better{keep}")
    return notes


# ---------------------------------------------------------------- what a finished film really plays

def compare(film, clip) -> dict[str, Any]:
    """Which microphone is heard in each ear of `film`, both given as samples of the same moments.

    `clip` starts SLACK seconds earlier than `film` and ends as much later. Every step is lined up by itself, so
    a frame of difference, or a slow drift between two frame rates, does not matter. Other sounds do not either.
    """
    from resolve_tools.stabilize import need_numpy
    np = need_numpy()
    film, clip = (x[:len(x) // COARSE * COARSE].reshape(-1, COARSE, 2).mean(axis=1) for x in (film, clip))
    size, slack = int(RATE * STEP) // COARSE, int(RATE * SLACK) // COARSE
    inner, outer, used = np.zeros((2, 2)), np.zeros((2, 2)), 0
    for at in range(0, min(len(film) - size, len(clip) - size - 2 * slack) + 1, size):
        heard, near = film[at:at + size], clip[at:at + size + 2 * slack]
        length = 2 ** int(np.ceil(np.log2(len(near) + size)))
        best = (0.0, 0)
        for ear in (0, 1):
            for side in (0, 1):
                match = np.fft.irfft(np.fft.rfft(near[:, side], length) * np.conj(np.fft.rfft(heard[:, ear], length)), length)[:2 * slack + 1]
                shift = int(np.abs(match).argmax())
                likeness = abs(match[shift]) / (np.linalg.norm(near[shift:shift + size, side]) * np.linalg.norm(heard[:, ear]) + 1e-9)
                best = max(best, (float(likeness), shift))
        if best[0] < 0.5:                                      # silence, or something else is louder here
            continue
        voices = near[best[1]:best[1] + size].astype(np.float64)
        inner, outer, used = inner + voices.T @ voices, outer + voices.T @ heard, used + 1
    if not used:
        return {"play": "unknown", "why": "the clip's sound was not found there"}
    gain = np.abs(np.linalg.lstsq(inner, outer, rcond=None)[0])                # gain[side, ear]
    share = gain * np.sqrt(np.diag(inner))[:, None]                            # how much of each ear that side makes
    ears = ["left" if a > APART * b else "right" if b > APART * a else "both" for a, b in share.T]
    names = {"left": "the left microphone", "right": "the right microphone", "both": "both microphones"}
    if ears[0] == ears[1]:
        return {"play": ears[0], "ears": ears, "why": f"{names[ears[0]]} in both ears"}
    return {"play": "both", "ears": ears, "why": f"{names[ears[0]]} in the left ear, {names[ears[1]]} in the right"}


def played(film: str | Path, at: float, clip: str | Path, start: float, stop: float) -> dict[str, Any]:
    """Which microphone a finished film plays at `at`, where it uses `clip` from `start` to `stop`."""
    heard, before = read(Path(film), at, stop - start), min(start, SLACK)
    source = read(Path(clip), start - before, stop - start + before + SLACK)
    if heard is None or source is None:
        return {"play": "unknown", "why": "not a two-channel file"}
    from resolve_tools.stabilize import need_numpy
    np = need_numpy()
    return compare(heard, np.pad(source, ((round(RATE * (SLACK - before)), round(RATE * SLACK)), (0, 0))))


# ---------------------------------------------------------------- DaVinci Resolve

def mapping(play: str) -> str:
    """The clip setting that plays one microphone on both sides, as Resolve wants it."""
    channel = CHANNEL.get(play)
    channels = [channel, channel] if channel else [1, 2]
    return json.dumps({"track_mapping": {"1": {"channel_idx": channels, "mute": False, "type": "stereo"}}})


def channels_of(item: Any) -> list[int] | None:
    """Which source channels a timeline clip is set to play on left and right.

    This is the stored setting. Resolve plays both microphones while it reads [1, 1] until its audio engine
    is made to look again (see assign), so it proves nothing about the sound: played() does.
    """
    try:
        tracks = json.loads(item.GetSourceAudioChannelMapping() or "{}").get("track_mapping", {})
    except (TypeError, ValueError):
        return None
    return next(iter(tracks.values()), {}).get("channel_idx") if tracks else None


def assign(item: Any, play: str) -> None:
    """Set one timeline clip's left and right. The media pool clip and the file stay as they are.

    Resolve 21.2.1 stores the setting but goes on playing, and exporting, both microphones. Switching the clip
    off and on makes its audio engine read the setting. Measured on exports; do not remove it.
    """
    if play not in CHANNEL:
        return
    want = [CHANNEL[play]] * 2
    if not item.SetSourceAudioChannelMapping(mapping(play)) or channels_of(item) != want:
        raise MediaError(f"Resolve did not set the audio channels of {item.GetName()!r} to {want}")
    on = bool(item.GetClipEnabled())
    if not (item.SetClipEnabled(not on) and item.SetClipEnabled(on)):
        raise MediaError(f"{item.GetName()!r} may still play both microphones: switch it off and on in Resolve")
