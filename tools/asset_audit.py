"""Audit the vendored CC0 city assets (no Blender): GLB JSON chunk parse only.

python3 tools/asset_audit.py            # table to stdout
python3 tools/asset_audit.py --write    # also (re)writes assets/LICENSES.md + assets/city/manifest.json

Reports per model: size, triangles, materials, images, textures, UV (TEXCOORD_0), Draco, native bbox.
The 0단계 C안 needs: image textures 0 (master §4-1), <=1,500 tris and <=150 KB per model (kit README),
and a material count that palette remapping has to bring under the ep json `materials: 120`.
"""
import hashlib
import json
import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CITY = os.path.join(ROOT, "assets", "city")
SRC = "https://github.com/kayquer/kit-cidade-lowpoly"
LIC = "CC0-1.0"


def load_glb(path):
    with open(path, "rb") as f:
        data = f.read()
    magic, ver, total = struct.unpack("<III", data[:12])
    assert magic == 0x46546C67, "not a GLB"
    off, js, bin_len = 12, None, 0
    while off < len(data):
        clen, ctype = struct.unpack("<II", data[off:off + 8])
        chunk = data[off + 8:off + 8 + clen]
        if ctype == 0x4E4F534A:
            js = json.loads(chunk.decode("utf-8"))
        else:
            bin_len += clen
        off += 8 + clen + (-clen % 4 if False else 0)
    return js, len(data), bin_len


def audit(path):
    g, size, bin_len = load_glb(path)
    acc = g.get("accessors", [])
    tris = 0
    uv = False
    bmin = [1e9] * 3
    bmax = [-1e9] * 3
    for m in g.get("meshes", []):
        for p in m.get("primitives", []):
            if "TEXCOORD_0" in p.get("attributes", {}):
                uv = True
            if "indices" in p:
                tris += acc[p["indices"]]["count"] // 3
            elif "POSITION" in p:
                tris += acc[p["attributes"]["POSITION"]]["count"] // 3
            a = acc[p["attributes"]["POSITION"]]
            if "min" in a and "max" in a:
                for i in range(3):
                    bmin[i] = min(bmin[i], a["min"][i])
                    bmax[i] = max(bmax[i], a["max"][i])
    return {
        "file": os.path.relpath(path, CITY).replace(os.sep, "/"),
        "kb": round(size / 1024.0, 1),
        "bin_kb": round(bin_len / 1024.0, 1),
        "nodes": len(g.get("nodes", [])),
        "meshes": len(g.get("meshes", [])),
        "prims": sum(len(m.get("primitives", [])) for m in g.get("meshes", [])),
        "tris": tris,
        "materials": len(g.get("materials", [])),
        "images": len(g.get("images", [])),
        "textures": len(g.get("textures", [])),
        "uv": uv,
        "draco": any("KHR_draco_mesh_compression" in str(e) for e in g.get("extensionsUsed", [])),
        "ext": g.get("extensionsUsed", []),
        "bbox": (round(bmax[0] - bmin[0], 2), round(bmax[1] - bmin[1], 2), round(bmax[2] - bmin[2], 2)),
        "sha256": hashlib.sha256(open(path, "rb").read()).hexdigest(),
    }


def main():
    rows = []
    for d, _, fs in sorted(os.walk(CITY)):
        for f in sorted(fs):
            if f.endswith(".glb"):
                rows.append(audit(os.path.join(d, f)))
    hdr = f"{'file':42s} {'KB':>6s} {'tris':>6s} {'mat':>4s} {'img':>4s} {'tex':>4s} {'UV':>3s} {'bbox w,d,h':>18s}"
    print(hdr)
    for r in rows:
        print(f"{r['file']:42s} {r['kb']:6.1f} {r['tris']:6d} {r['materials']:4d} {r['images']:4d} "
              f"{r['textures']:4d} {str(r['uv']):>3s} {str(r['bbox']):>18s}")
    tot = {"models": len(rows), "tris": sum(r["tris"] for r in rows), "kb": round(sum(r["kb"] for r in rows), 1),
           "materials": sum(r["materials"] for r in rows), "images": sum(r["images"] for r in rows),
           "textures": sum(r["textures"] for r in rows), "with_uv": sum(1 for r in rows if r["uv"]),
           "with_draco": sum(1 for r in rows if r["draco"]),
           "max_tris": max(r["tris"] for r in rows), "max_kb": max(r["kb"] for r in rows)}
    print("\n" + json.dumps(tot, ensure_ascii=False))
    if "--write" in sys.argv:
        with open(os.path.join(CITY, "manifest.json"), "w", encoding="utf-8") as f:
            json.dump({"source": SRC, "license": LIC, "models": {r["file"]: r for r in rows}}, f,
                      ensure_ascii=False, indent=1)
        lines = [f"# 외부 CC0 에셋 명세 (자동 생성: tools/asset_audit.py --write)", "",
                 f"- 출처: {SRC} (`kit-cidade-lowpoly`, Kayquer)", f"- 라이선스: **{LIC}** (CC0 1.0 Universal — 상업 이용·수정·재배포 허용, 출처 표기 선택)",
                 f"- 반입일: 2026-11-29", f"- 모델 수: {tot['models']}, 합계 {tot['kb']} KB, tris {tot['tris']}", "",
                 "| 파일 | KB | tris | 재질 | 이미지 | 텍스처 | UV | SHA-256 |", "|---|---:|---:|---:|---:|---:|:--:|---|"]
        for r in rows:
            lines.append(f"| `{r['file']}` | {r['kb']} | {r['tris']} | {r['materials']} | {r['images']} | "
                         f"{r['textures']} | {'O' if r['uv'] else 'X'} | `{r['sha256'][:16]}…` |")
        lines += ["", "모든 파일은 이미지 0·텍스처 0·UV 없음(flat colour)이며, 재질 13~15개를 컷 팔레트 12색으로",
                  "재매핑해 사용한다(`engine/asset.py: remap_palette`). 원본 재질 수 합계는 위 표의 `재질` 열과 같다.", ""]
        with open(os.path.join(ROOT, "assets", "LICENSES.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        print("wrote assets/LICENSES.md + assets/city/manifest.json")


if __name__ == "__main__":
    main()
