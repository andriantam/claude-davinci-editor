# /// script
# requires-python = ">=3.11,<3.14"
# dependencies = ["librosa>=0.10", "soundfile", "numpy"]
# ///
"""Beat grid, energy and drops of a music file.   uv run beats.py SONG [-o song.beats.json]
Prints bpm and first_beat for reel.json, and the moments where the energy jumps: put the build or the reveal there."""
import argparse, json, subprocess, tempfile
from pathlib import Path
import numpy as np, librosa
a = argparse.ArgumentParser(); a.add_argument("song"); a.add_argument("-o"); a = a.parse_args()
with tempfile.TemporaryDirectory() as d:
    w = Path(d) / "a.wav"; subprocess.run(["ffmpeg", "-v", "error", "-i", a.song, "-ac", "1", "-ar", "22050", str(w)], check=True); y, sr = librosa.load(w, sr=None)
H = 256; on = librosa.onset.onset_strength(y=y, sr=sr, hop_length=H, aggregate=np.median); _, b = librosa.beat.beat_track(onset_envelope=on, sr=sr, hop_length=H, tightness=140); t = librosa.frames_to_time(b, sr=sr, hop_length=H)
lowon = librosa.onset.onset_strength(y=y, sr=sr, hop_length=H, fmax=160, n_mels=12); half = np.median(np.diff(t)) / 2   # off-beat hats can fool the tracker by half a beat: the kick decides
def kick(x): j = np.clip(librosa.time_to_frames(x, sr=sr, hop_length=H), 3, len(lowon) - 4); return np.mean([lowon[k - 3:k + 4].max() for k in j])
if kick(t - half) > kick(t) * 1.25: t = t - half; t = t[t >= 0]
i = np.arange(len(t)); step, first = np.polyfit(i, t, 1); drift = float(np.abs(t - (first + step * i)).max())
S = np.abs(librosa.stft(y, hop_length=512)); f = librosa.fft_frequencies(sr=sr); T = librosa.frames_to_time(np.arange(S.shape[1]), sr=sr, hop_length=512); low, full = (S[f < 120] ** 2).sum(0), (S ** 2).sum(0)
bar = [(t[k], t[min(k + 4, len(t) - 1)]) for k in range(0, len(t) - 1, 4)]; e = np.array([[10 * np.log10(x[(T >= p) & (T < q)].mean() + 1e-9) if ((T >= p) & (T < q)).any() else -90 for x in (low, full)] for p, q in bar])
drops = sorted(((float(e[k].sum() - e[max(0, k - 2):k].sum(1).mean()), bar[k][0]) for k in range(1, len(bar))), reverse=True)[:5]
print(f"bpm {60 / step:.2f}   first_beat {first:.3f}   beat {step:.3f}s   length {len(y) / sr:.1f}s"); print("tempo is steady" if drift < .06 else f"tempo wanders by {drift:.2f}s: use music.beats with the saved file")
print("biggest lifts (use one as music.hit):", ", ".join(f"{s:.2f}s (+{g:.0f} dB)" for g, s in sorted(drops, key=lambda x: x[1]) if g > 2) or "none: the track is flat, look for another")
print("energy by bar:", " ".join(str(int(round(v))) for v in e[:, 1] - e[:, 1].max()))
if a.o: Path(a.o).write_text(json.dumps(dict(bpm=round(60 / step, 3), first_beat=round(float(first), 4), beats=[round(float(x), 4) for x in t]))); print("saved", a.o)
