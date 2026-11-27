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


# =============================================================== camera math (pure python, shared by kit + tools)
class View:
    """Camera model that matches kit.camera(): TRACK_TO target, up = world Z.
    ORTHO: scale = ortho_scale = vertical world length on a portrait frame (Blender sensor_fit AUTO uses the larger side).
    Screen coords returned as (sx, sy) in 0..1, sx from left, sy from TOP (same as image rows).
    """

    def __init__(self, azimuth, elev, target, scale=14.5, aspect=1080 / 1920, ortho=True, lens=50.0, dist=60.0):
        self.az, self.el = azimuth, elev
        self.t = tuple(target)
        self.scale, self.aspect, self.ortho, self.lens, self.dist = scale, aspect, ortho, lens, dist
        a, e = math.radians(azimuth), math.radians(elev)
        ca, sa, ce, se = math.cos(a), math.sin(a), math.cos(e), math.sin(e)
        self.f = (-ce * sa, ce * ca, -se)          # forward
        self.r = (ca, sa, 0.0)                     # screen right
        self.u = (-sa * se, ca * se, ce)           # screen up
        self.eye = (self.t[0] + dist * ce * sa, self.t[1] - dist * ce * ca, self.t[2] + dist * se)

    def uv(self, p):
        """world -> (u, v, depth) in meters relative to the target (u right, v up)."""
        d = (p[0] - self.t[0], p[1] - self.t[1], p[2] - self.t[2])
        return (d[0] * self.r[0] + d[1] * self.r[1],
                d[0] * self.u[0] + d[1] * self.u[1] + d[2] * self.u[2],
                d[0] * self.f[0] + d[1] * self.f[1] + d[2] * self.f[2] + self.dist)

    def project(self, p):
        u, v, z = self.uv(p)
        if self.ortho:
            h = self.scale
        else:                                      # 36 mm sensor on the larger (vertical) side
            h = max(z, 1e-3) * 36.0 / self.lens
        return 0.5 + u / (h * self.aspect), 0.5 - v / h

    def ground(self, sx, sy, z=0.0):
        """screen point -> world point on the horizontal plane at height z (ORTHO only)."""
        u = (sx - 0.5) * self.scale * self.aspect
        v = (0.5 - sy) * self.scale
        # p = t + u*r + v*u_vec + s*f ; solve p.z = z
        base = [self.t[i] + u * self.r[i] + v * self.u[i] for i in range(3)]
        s = (z - base[2]) / self.f[2]
        return (base[0] + s * self.f[0], base[1] + s * self.f[1], z)

    def x_at(self, sx, y):
        """world x where screen column sx crosses the street line y = const (any height: u ignores z)."""
        u = (sx - 0.5) * self.scale * self.aspect
        return self.t[0] + (u - (y - self.t[1]) * self.r[1]) / self.r[0]

    def behind(self, sx, sy, depth):
        """screen point -> world point `depth` meters further along the view than the target plane."""
        u = (sx - 0.5) * self.scale * self.aspect
        v = (0.5 - sy) * self.scale
        return tuple(self.t[i] + u * self.r[i] + v * self.u[i] + depth * self.f[i] for i in range(3))


def box_extent(view, x0, x1, y0, y1, z0, z1):
    """screen bbox (sx0, sy0, sx1, sy1) of an axis-aligned box."""
    pts = [view.project((x, y, z)) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def column_span(view, boxes, sx=0.5, step=0.05):
    """highest screen point (min sy) and lowest ground point (max sy) of `boxes` crossing screen column sx.
    boxes: (x0, x1, y0, y1, z0, z1). Samples the top face and the front bottom edge. Returns (sy_top, sy_ground) or None."""
    top, gnd = None, None
    for x0, x1, y0, y1, z0, z1 in boxes:
        nx = max(2, int((x1 - x0) / step))
        ny = max(2, int((y1 - y0) / step))
        for i in range(nx + 1):
            x = x0 + (x1 - x0) * i / nx
            for j in range(ny + 1):
                y = y0 + (y1 - y0) * j / ny
                px, py = view.project((x, y, z1))
                if abs(px - sx) < 0.004:
                    top = py if top is None else min(top, py)
            px, py = view.project((x, y0, z0))
            if abs(px - sx) < 0.004:
                gnd = py if gnd is None else max(gnd, py)
    if top is None or gnd is None:
        return None
    return top, gnd


def fit_ortho(azimuth, elev, boxes, building_pct=0.62, sky_pct=0.165, anchor=(0.0, 0.0), aspect=1080 / 1920,
              cols=(0.3, 0.5, 0.7), ground_cols=None, ground_rule="mean"):
    """ORTHO35 framing (master §8-2): choose ortho_scale and target_z so that the front-row buildings fill
    `building_pct` of the frame height and the band above them is `sky_pct`, measured as the mean over screen
    columns `cols` (the 40 deg view makes the street a diagonal, so one column alone swings with the seed).
    The centre column passes through `anchor` (world x, y). Solved exactly: ortho projection is linear.
    ground_cols/ground_rule="max": the facade foot is measured on these columns and the LOWEST one (largest sy)
    is used, so the foot line stays above a screen row on every one of them (e.g. the caption top)."""
    S0 = 60.0
    v0 = View(azimuth, elev, (anchor[0], anchor[1], 0.0), S0, aspect)
    scale = 25.0
    for _ in range(4):                       # columns depend on the scale; converges in 2-3 passes
        tops, gnds = [], []
        for c in cols:
            sx = 0.5 + (c - 0.5) * scale / S0
            span = column_span(v0, boxes, sx, 0.05)
            if span:
                tops.append((0.5 - span[0]) * S0)
                gnds.append((0.5 - span[1]) * S0)
        if not tops:
            raise ValueError("no front-row building crosses the framing columns")
        top_v, gnd_v = sum(tops) / len(tops), sum(gnds) / len(gnds)
        if ground_cols:
            g2 = []
            for c in ground_cols:
                span = column_span(v0, boxes, 0.5 + (c - 0.5) * scale / S0, 0.05)
                if span:
                    g2.append((0.5 - span[1]) * S0)
            if g2:
                gnd_v = min(g2) if ground_rule == "max" else sum(g2) / len(g2)
        scale = (top_v - gnd_v) / building_pct
    # want top at screen sy = sky_pct  ->  v_top - v_c = (0.5 - sky_pct) * scale
    v_c = top_v - (0.5 - sky_pct) * scale
    tz = v_c / math.cos(math.radians(elev))              # move target straight up: v changes by dz*cos(e)
    return scale, (anchor[0], anchor[1], tz)
