# /// script
# requires-python = ">=3.11,<3.14"
# dependencies = ["faster-whisper>=1.0", "numpy"]
# ///
"""Word-by-word times for a clip.   uv run words.py CLIP -o words/host.json [--language en] [--from S --to S]
Uses the speech model already on this computer when there is one. Read the result: names and places are often misheard."""
import argparse, glob, json, os, subprocess
from pathlib import Path
import numpy as np
a = argparse.ArgumentParser(); a.add_argument("clip"); a.add_argument("-o", required=True); a.add_argument("--language"); a.add_argument("--from", dest="a", type=float, default=0); a.add_argument("--to", type=float); a.add_argument("--channel", choices=["left", "right"]); a = a.parse_args()
pan = ["-af", f"pan=mono|c0=c{0 if a.channel == 'left' else 1}"] if a.channel else ["-ac", "1"]
raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(a.a), *(["-t", str(a.to - a.a)] if a.to else []), "-i", a.clip, "-vn", *pan, "-ar", "16000", "-f", "f32le", "-"], capture_output=True, check=True).stdout
hubs = [os.environ.get("HF_HUB_CACHE", ""), os.path.expanduser("~/.cache/huggingface/hub")]
found = [p for h in hubs if h for p in glob.glob(h + "/models--Systran--faster-whisper-large-v3*/snapshots/*") if Path(p, "model.bin").exists()]
if not found: raise SystemExit("No speech model on this computer (about 3 GB). Ask the user before downloading: Systran/faster-whisper-large-v3")
from faster_whisper import WhisperModel
seg, info = WhisperModel(found[0], compute_type="int8", cpu_threads=max(4, (os.cpu_count() or 8) - 3)).transcribe(np.frombuffer(raw, np.float32), word_timestamps=True, beam_size=2, language=a.language, vad_filter=True)
W = []
for s in seg: print(f"{s.start + a.a:7.2f}  {s.text.strip()}", flush=True); W += [[w.word.strip(), round(w.start + a.a, 3), round(w.end + a.a, 3)] for w in s.words]
Path(a.o).parent.mkdir(parents=True, exist_ok=True); Path(a.o).write_text(json.dumps(W, ensure_ascii=False)); print(f"{len(W)} words, {info.language}: {a.o}")
