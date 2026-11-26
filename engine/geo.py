"""Pure-python low-poly geometry (no bpy). Every primitive is a closed convex solid whose faces are
wound outward, so Blender only needs Mesh.from_pydata. Testable outside Blender.

Coordinates: Blender Z-up, meters. rot = (rx, ry, rz) in degrees, applied X then Y then Z.
"""
import math


def _rot(rot):
    rx, ry, rz = (math.radians(a) for a in rot)
    cx, sx, cy, sy, cz, sz = math.cos(rx), math.sin(rx), math.cos(ry), math.sin(ry), math.cos(rz), math.sin(rz)
    # R = Rz @ Ry @ Rx
    return ((cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx),
            (sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx),
            (-sy, cy * sx, cy * cx))


def _xf(pts, loc, rot):
    if rot == (0, 0, 0) or rot is None:
        return [(p[0] + loc[0], p[1] + loc[1], p[2] + loc[2]) for p in pts]
    R = _rot(rot)
    out = []
    for x, y, z in pts:
        out.append((R[0][0] * x + R[0][1] * y + R[0][2] * z + loc[0],
                    R[1][0] * x + R[1][1] * y + R[1][2] * z + loc[1],
                    R[2][0] * x + R[2][1] * y + R[2][2] * z + loc[2]))
    return out


def _newell(pts):
    nx = ny = nz = 0.0
    n = len(pts)
    for i in range(n):
        x0, y0, z0 = pts[i]
        x1, y1, z1 = pts[(i + 1) % n]
        nx += (y0 - y1) * (z0 + z1)
        ny += (z0 - z1) * (x0 + x1)
        nz += (x0 - x1) * (y0 + y1)
    return nx, ny, nz


class Geo:
    """Accumulates many primitives into ONE mesh with several material slots."""

    def __init__(self):
        self.v = []
        self.f = []
        self.mi = []          # material index per face
        self.slots = []       # material objects (or keys) in slot order

    def slot(self, mat):
        for i, s in enumerate(self.slots):
            if s is mat:
                return i
        self.slots.append(mat)
        return len(self.slots) - 1

    @property
    def tris(self):
        return sum(len(f) - 2 for f in self.f)

    def _add(self, pts, faces, mat):
        """pts already in mesh space; faces index pts. Orient each face away from the solid's centroid."""
        si = self.slot(mat)
        cx = sum(p[0] for p in pts) / len(pts)
        cy = sum(p[1] for p in pts) / len(pts)
        cz = sum(p[2] for p in pts) / len(pts)
        base = len(self.v)
        self.v.extend(pts)
        for face in faces:
            fp = [pts[i] for i in face]
            n = _newell(fp)
            mx = sum(p[0] for p in fp) / len(fp) - cx
            my = sum(p[1] for p in fp) / len(fp) - cy
            mz = sum(p[2] for p in fp) / len(fp) - cz
            if n[0] * mx + n[1] * my + n[2] * mz < 0:
                face = list(reversed(face))
            self.f.append([base + i for i in face])
            self.mi.append(si)

    # ------------------------------------------------------------ primitives
    def box(self, center, size, mat, rot=(0, 0, 0)):
        hx, hy, hz = size[0] / 2, size[1] / 2, size[2] / 2
        local = [(-hx, -hy, -hz), (hx, -hy, -hz), (hx, hy, -hz), (-hx, hy, -hz),
                 (-hx, -hy, hz), (hx, -hy, hz), (hx, hy, hz), (-hx, hy, hz)]
        faces = [(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
        self._add(_xf(local, center, rot), faces, mat)

    def cbox(self, center, size, ch, mat, rot=(0, 0, 0)):
        """chamfered box (bevelled edges, 26 faces)."""
        hx, hy, hz = size[0] / 2, size[1] / 2, size[2] / 2
        ch = max(0.001, min(ch, hx * 0.45, hy * 0.45, hz * 0.45))
        pts, idx = [], {}
        for sx in (-1, 1):
            for sy in (-1, 1):
                for sz in (-1, 1):
                    idx[(sx, sy, sz, "x")] = len(pts); pts.append((sx * hx, sy * (hy - ch), sz * (hz - ch)))
                    idx[(sx, sy, sz, "y")] = len(pts); pts.append((sx * (hx - ch), sy * hy, sz * (hz - ch)))
                    idx[(sx, sy, sz, "z")] = len(pts); pts.append((sx * (hx - ch), sy * (hy - ch), sz * hz))
        faces = []
        for s in (-1, 1):
            faces.append([idx[(s, -1, -1, "x")], idx[(s, 1, -1, "x")], idx[(s, 1, 1, "x")], idx[(s, -1, 1, "x")]])
            faces.append([idx[(-1, s, -1, "y")], idx[(1, s, -1, "y")], idx[(1, s, 1, "y")], idx[(-1, s, 1, "y")]])
            faces.append([idx[(-1, -1, s, "z")], idx[(1, -1, s, "z")], idx[(1, 1, s, "z")], idx[(-1, 1, s, "z")]])
        for a in (-1, 1):
            for b in (-1, 1):
                # edges along X (fixed y=a, z=b): between y-face and z-face
                faces.append([idx[(-1, a, b, "y")], idx[(1, a, b, "y")], idx[(1, a, b, "z")], idx[(-1, a, b, "z")]])
                # edges along Y (x=a, z=b): between x-face and z-face
                faces.append([idx[(a, -1, b, "x")], idx[(a, 1, b, "x")], idx[(a, 1, b, "z")], idx[(a, -1, b, "z")]])
                # edges along Z (x=a, y=b): between x-face and y-face
                faces.append([idx[(a, b, -1, "x")], idx[(a, b, 1, "x")], idx[(a, b, 1, "y")], idx[(a, b, -1, "y")]])
        for sx in (-1, 1):
            for sy in (-1, 1):
                for sz in (-1, 1):
                    faces.append([idx[(sx, sy, sz, "x")], idx[(sx, sy, sz, "y")], idx[(sx, sy, sz, "z")]])
        self._add(_xf(pts, center, rot), faces, mat)

    def cyl(self, base, r, h, mat, seg=8, r_top=None, rot=(0, 0, 0)):
        """upright prism/cone from base center. r_top=0 -> pyramid-ish cone with a tiny top."""
        rt = r if r_top is None else max(r_top, 0.001)
        local = []
        for i in range(seg):
            a = 2 * math.pi * i / seg
            local.append((r * math.cos(a), r * math.sin(a), 0.0))
        for i in range(seg):
            a = 2 * math.pi * i / seg
            local.append((rt * math.cos(a), rt * math.sin(a), h))
        faces = [list(range(seg)), list(range(seg, 2 * seg))]
        for i in range(seg):
            j = (i + 1) % seg
            faces.append([i, j, seg + j, seg + i])
        self._add(_xf(local, base, rot), faces, mat)

    def ico(self, center, r, mat, sub=1, scale=(1, 1, 1), rot=(0, 0, 0)):
        v, f = _icosphere(sub)
        local = [(x * r * scale[0], y * r * scale[1], z * r * scale[2]) for x, y, z in v]
        self._add(_xf(local, center, rot), f, mat)

    def merge(self, other):
        """append another Geo (keeps slots)."""
        remap = [self.slot(m) for m in other.slots]
        base = len(self.v)
        self.v.extend(other.v)
        for face, m in zip(other.f, other.mi):
            self.f.append([base + i for i in face])
            self.mi.append(remap[m])


_ICO = {}


def _icosphere(sub):
    if sub in _ICO:
        return _ICO[sub]
    t = (1 + 5 ** 0.5) / 2
    v = [(-1, t, 0), (1, t, 0), (-1, -t, 0), (1, -t, 0), (0, -1, t), (0, 1, t),
         (0, -1, -t), (0, 1, -t), (t, 0, -1), (t, 0, 1), (-t, 0, -1), (-t, 0, 1)]
    f = [(0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11), (1, 5, 9), (5, 11, 4), (11, 10, 2), (10, 7, 6),
         (7, 1, 8), (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8), (3, 8, 9), (4, 9, 5), (2, 4, 11), (6, 2, 10),
         (8, 6, 7), (9, 8, 1)]
    nrm = lambda p: tuple(c / math.sqrt(p[0] ** 2 + p[1] ** 2 + p[2] ** 2) for c in p)
    v = [nrm(p) for p in v]
    for _ in range(sub):
        cache, nf = {}, []

        def mid(a, b):
            k = (min(a, b), max(a, b))
            if k not in cache:
                p = tuple((v[a][i] + v[b][i]) / 2 for i in range(3))
                v.append(nrm(p))
                cache[k] = len(v) - 1
            return cache[k]
        for a, b, c in f:
            ab, bc, ca = mid(a, b), mid(b, c), mid(c, a)
            nf += [(a, ab, ca), (b, bc, ab), (c, ca, bc), (ab, bc, ca)]
        f = nf
    _ICO[sub] = (v, [list(x) for x in f])
    return _ICO[sub]
