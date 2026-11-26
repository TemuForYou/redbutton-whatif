"""Split an episode into contiguous frame chunks for the render matrix.
python3 engine/plan.py --ep ep00_test --mode full --chunks 4 [--frames 1-150]
Prints JSON and, on GitHub Actions, writes matrix=/frames= to $GITHUB_OUTPUT.
"""
import argparse
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ep", required=True)
    ap.add_argument("--mode", default="full", choices=["still", "preview", "full"])
    ap.add_argument("--chunks", type=int, default=4)
    ap.add_argument("--frames", default="")
    a = ap.parse_args()
    with open(os.path.join(ROOT, "episodes", a.ep + ".json"), encoding="utf-8") as f:
        spec = json.load(f)
    total = int(round(spec["duration"] * spec.get("fps", 30)))
    if a.frames:
        if "-" in a.frames:
            s, e = (int(x) for x in a.frames.split("-"))
        else:
            s = e = int(a.frames)
    else:
        s, e = 1, total
    s, e = max(1, s), min(total, e)
    if a.mode == "still":
        e = s
    n = e - s + 1
    chunks = 1 if a.mode == "still" else max(1, min(a.chunks, 256, n))
    size = -(-n // chunks)
    inc = []
    for i in range(chunks):
        cs = s + i * size
        ce = min(e, cs + size - 1)
        if cs > e:
            break
        inc.append({"idx": f"{i:03d}", "start": cs, "end": ce})
    matrix = {"include": inc}
    print(json.dumps({"total": total, "range": [s, e], "matrix": matrix}, ensure_ascii=False))
    gh = os.environ.get("GITHUB_OUTPUT")
    if gh:
        with open(gh, "a") as f:
            f.write("matrix=" + json.dumps(matrix) + "\n")
            f.write(f"first={s}\nlast={e}\n")


if __name__ == "__main__":
    main()
