"""Audio for one episode (system python3 + numpy, ffmpeg on PATH).
python3 engine/audio.py --ep ep00_test [--tts] --out build/audio.wav
1) --tts: each line's "say" -> edge-tts mp3 (voice/rate from the episode json). Needs internet + `pip install edge-tts`.
   If a voice clip is longer than its line window, the line window is extended and later lines shift
   (written to build/timeline.json so render + post use the same times).
2) SFX (synthesized, no samples) + original chiptune BGM, ducked under the voice.
3) Mix -> 44.1 kHz stereo wav, exact episode duration.
"""
import argparse
import asyncio
import json
import os
import subprocess
import sys
import wave

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SR = 44100
rng = np.random.default_rng(7)


def tt(d):
    return np.arange(int(SR * d)) / SR


def env(d, a=0.005, curve=5.0):
    t = tt(d)
    return np.minimum(1, t / a) * np.exp(-curve * t / d)


def sweep(f0, f1, d):
    t = tt(d)
    return np.sin(2 * np.pi * np.cumsum(f0 + (f1 - f0) * t / d) / SR)


def lowpass(x, n):
    c = np.cumsum(np.concatenate([np.zeros(n), x]))
    return (c[n:] - c[:-n]) / n


def noise(d):
    return rng.uniform(-1, 1, int(SR * d))


SFX = {
    "thud": lambda: sweep(130, 55, 0.3) * env(0.3, curve=7) + lowpass(noise(0.3), 30) * env(0.3, curve=30) * 1.5,
    "boom": lambda: sweep(90, 38, 1.6) * env(1.6, a=0.01, curve=3) + lowpass(noise(1.6), 60) * env(1.6, curve=4) * 3,
    "rumble": lambda: lowpass(noise(1.2), 120) * 5 * np.minimum(1, tt(1.2) / 0.6),
    "whoosh": lambda: lowpass(noise(0.4), 12) * 2.5 * np.sin(np.linspace(0, np.pi, int(SR * 0.4))),
    "click": lambda: noise(0.02) * env(0.02, curve=20),
    "ding": lambda: (np.sin(2 * np.pi * 1320 * tt(0.6)) + 0.4 * np.sin(2 * np.pi * 2640 * tt(0.6))) * env(0.6, curve=6) * 0.5,
}


def add(buf, t0, sig, g=1.0):
    i = int(t0 * SR)
    if i >= len(buf) or i < 0:
        return
    j = min(len(buf), i + len(sig))
    buf[i:j] += sig[: j - i] * g


def chiptune(dur, bpm=96, gain=0.12):
    """Original 8-bit loop (C major pentatonic). Not based on any existing song."""
    mel = [76, 79, 81, 79, 76, 74, 72, 74, 76, 79, 81, 84, 83, 81, 79, None]
    bass = [48, 48, 43, 43, 45, 45, 41, 43]
    hz = lambda m: 440 * 2 ** ((m - 69) / 12)
    out = np.zeros(int(SR * dur))
    step = 60 / bpm / 2
    i, t = 0, 0.0
    while t < dur:
        m = mel[i % len(mel)]
        if m:
            d = step * 0.9
            s = np.where((tt(d) * hz(m)) % 1 < 0.25, 1.0, -1.0) * env(d, curve=3)
            add(out, t, s, gain * 0.8)
        if i % 2 == 0:
            d = step * 1.8
            b = bass[(i // 4) % len(bass)]
            tri = 2 * np.abs(2 * ((tt(d) * hz(b)) % 1) - 1) - 1
            add(out, t, tri * env(d, curve=2), gain * 1.2)
        t += step
        i += 1
    return out


def decode(path):
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-f", "s16le", "-ac", "1", "-ar", str(SR), "-"],
                         check=True, capture_output=True).stdout
    return np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0


async def _tts(text, voice, rate, path):
    import edge_tts
    await edge_tts.Communicate(text, voice, rate=rate).save(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ep", required=True)
    ap.add_argument("--tts", action="store_true")
    ap.add_argument("--strict", action="store_true", help="fail if the (TTS-adjusted) timeline runs past duration")
    ap.add_argument("--out", default=os.path.join(ROOT, "build", "audio.wav"))
    a = ap.parse_args()
    with open(os.path.join(ROOT, "episodes", a.ep + ".json"), encoding="utf-8") as f:
        spec = json.load(f)
    dur = spec["duration"]
    os.makedirs(os.path.join(ROOT, "build", "voice"), exist_ok=True)
    lines = [dict(x) for x in spec.get("lines", [])]
    voice = np.zeros(int(SR * dur))
    shift = 0.0
    if a.tts:
        for i, ln in enumerate(lines):
            ln["start"] += shift
            ln["end"] += shift
            if not ln.get("say"):
                continue
            mp3 = os.path.join(ROOT, "build", "voice", f"line_{i:02d}.mp3")
            for attempt in range(3):
                try:
                    asyncio.run(_tts(ln["say"], spec.get("voice", "ko-KR-SunHiNeural"), spec.get("rate", "+0%"), mp3))
                    break
                except Exception as e:  # network hiccup -> retry
                    print(f"[audio] tts retry {attempt + 1}: {e}", flush=True)
            else:
                sys.exit("[audio] edge-tts failed 3 times")
            clip = decode(mp3)
            need = len(clip) / SR + 0.15
            if need > ln["end"] - ln["start"]:
                extra = need - (ln["end"] - ln["start"])
                print(f"[audio] line {i} voice {need:.2f}s > window, +{extra:.2f}s", flush=True)
                ln["end"] += extra
                shift += extra
            add(voice, ln["start"], clip, 1.0)
        if shift > 0:
            print(f"[audio] WARNING timeline grew by {shift:.2f}s; fix the episode line times", flush=True)
    last_end = max([ln["end"] for ln in lines] + [0.0])
    if last_end > dur + 1e-6:
        msg = f"[audio] timeline ends at {last_end:.3f}s > duration {dur:.3f}s"
        if a.strict:
            sys.exit(msg + " (--strict)")
        print("[audio] WARNING " + msg + ", audio will be cut", flush=True)
    with open(os.path.join(ROOT, "build", "timeline.json"), "w", encoding="utf-8") as f:
        json.dump({"lines": lines}, f, ensure_ascii=False, indent=1)

    fx = np.zeros(int(SR * dur))
    for s in spec.get("sfx", []):
        if s["kind"] in SFX:
            add(fx, s["t"], SFX[s["kind"]](), s.get("gain", 0.6))
    b = spec.get("bgm") or {}
    music = chiptune(dur, b.get("bpm", 96), b.get("gain", 0.12)) if b else np.zeros(int(SR * dur))
    vo_env = lowpass(np.abs(voice), 2205)
    duck = 1 - 0.75 * np.clip(vo_env / (vo_env.max() + 1e-9) * 4, 0, 1)   # about -12 dB under voice
    mix = voice * 1.0 + fx + music * duck
    mix = mix / max(1.0, np.abs(mix).max() / 0.89)
    pcm = (np.stack([mix, mix], 1) * 32767).astype(np.int16)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with wave.open(a.out, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    print(f"[audio] {a.out} {dur:.2f}s tts={a.tts}")


if __name__ == "__main__":
    main()
