"""Entry point run by Blender:
blender -b --factory-startup --python-exit-code 1 -P engine/blender_main.py -- \
    --ep ep00_test --start 1 --end 150 --w 1080 --h 1920 --samples 24 --out build/frames
"""
import argparse
import importlib
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import bpy  # noqa: E402
from engine import kit as K  # noqa: E402


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--ep", required=True)
    ap.add_argument("--start", type=int, required=True)
    ap.add_argument("--end", type=int, required=True)
    ap.add_argument("--w", type=int, default=1080)
    ap.add_argument("--h", type=int, default=1920)
    ap.add_argument("--samples", type=int, default=24)
    ap.add_argument("--bounces", type=int, default=4)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)

    spec_path = os.path.join(ROOT, "episodes", a.ep + ".json")
    with open(spec_path, encoding="utf-8") as f:
        spec = json.load(f)
    timeline = os.path.join(ROOT, "build", "timeline.json")
    if os.path.exists(timeline):          # TTS-adjusted line times from the plan job
        with open(timeline, encoding="utf-8") as f:
            spec["timeline"] = json.load(f)
    os.makedirs(a.out, exist_ok=True)

    t0 = time.time()
    K.reset()
    mod = importlib.import_module("episodes." + a.ep)
    mod.build(K, spec)
    K.render_settings(a.w, a.h, spec.get("fps", 30), a.start, a.end, a.out, a.samples, a.bounces)
    for line in K.LOG:
        print(line, flush=True)
    ncol, _ = K.palette_report()
    print(f"[rb] build {time.time() - t0:.1f}s, {K.stats_line()} colours={ncol}", flush=True)
    limits = spec.get("limits", {"objects": 1500, "tris": 300000})
    if len(bpy.data.objects) > limits["objects"] or K.STATS["tris"] > limits["tris"]:
        print(f"[rb] WARNING over budget: {K.stats_line()} limits={limits}", flush=True)

    t1 = time.time()
    bpy.ops.render.render(animation=True)
    n = a.end - a.start + 1
    dt = time.time() - t1
    print(f"[rb] rendered {n} frames in {dt:.1f}s = {dt / n:.2f}s/frame", flush=True)
    missing = [f for f in range(a.start, a.end + 1) if not os.path.exists(os.path.join(a.out, f"f_{f:04d}.png"))]
    if missing:
        print(f"[rb] MISSING frames: {missing[:10]}", flush=True)
        sys.exit(2)


main()
