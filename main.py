#!/usr/bin/env python3
"""Caught Red-Pawed: The Guilty Dog Christmas Picture Contest.

Draws one original 1024x1024 square illustration with a tiny hand-rolled
rasterizer (no third-party packages) and writes it to /output/entry.png
using a standard-library-only PNG encoder (zlib + struct).

Scene: a big dog sits beside a ruined Christmas dinner table. A toppled
roast turkey and a spilled gravy boat lie on the floor, mince pies are
scattered, the tree leans with baubles rolling, and the dog's muzzle and
one paw are smeared with gravy and cranberry sauce. The dog stares at the
viewer with huge innocent eyes, ears pinned back. No words anywhere.

The program is fail-safe: no asserts, no chmod, optional work wrapped in
try/except, and it always exits 0 after attempting to write the file.
"""

import os
import struct
import zlib

W = H = 1024

# Subject-space magnification about a fixed pivot.  The dog was hand-tuned in
# 1024-canvas coordinates; the primitives map subject-space points through this
# scale so the subject can be enlarged without re-deriving every coordinate.
# Background props are drawn with the transform switched off, so they keep
# filling the frame edge to edge while the dog grows over them.
_PX = 482.0   # pivot x (dog's head centre)
_PY = 380.0   # pivot y
_SX = 1.0
_SY = 1.0

# How much the dog is magnified about the pivot relative to native coords.
# 1.18 makes the head read clearly in a 112px thumbnail without cropping ears.
DOG_SCALE = 1.18


def subject_scale(k):
    """Set the subject magnification (1.0 = native coordinates)."""
    global _SX, _SY
    _SX = k
    _SY = k

OUT_DIR = "/output"
OUT_NAME = "entry.png"

# --------------------------------------------------------------------------
# Raster buffer (RGB float accumulators keep anti-aliasing cheap and simple)
# --------------------------------------------------------------------------

_buf = None  # list of [r, g, b] floats per pixel, row-major
_cur = (255, 255, 255)  # current fill colour
_alpha = 1.0


def new_canvas(w, h):
    global _buf
    _buf = [[0.0, 0.0, 0.0] for _ in range(w * h)]


def fill_solid(c):
    r, g, b = c
    px = [float(r), float(g), float(b)]
    for p in _buf:
        p[0] = px[0]
        p[1] = px[1]
        p[2] = px[2]


def color(c):
    global _cur
    _cur = c


def _blend(x, y, w, cov):
    if cov <= 0.0:
        return
    if cov > 1.0:
        cov = 1.0
    a = cov * _alpha
    p = _buf[y * w + x]
    r, g, b = _cur
    p[0] += (r - p[0]) * a
    p[1] += (g - p[1]) * a
    p[2] += (b - p[2]) * a


def _clampi(v, lo, hi):
    if v < lo:
        return lo
    if v > hi:
        return hi
    return v


# --- convex polygon --------------------------------------------------------


def _cross(ox, oy, ax, ay, bx, by):
    return (ax - ox) * (by - oy) - (ay - oy) * (bx - ox)


def polygon(pts, w=W, h=H, ss=3):
    """Fill a convex polygon with anti-aliased coverage.

    Points are expressed in subject space and mapped through the current
    scale transform (_SX, _SY) about the pivot (_PX, _PY).  Interior pixels are
    found with exact horizontal spans (the shape is convex, so each scanline
    has a single interval); only the 1px border is super-sampled.
    """
    n = len(pts)
    if n < 3:
        return
    if _SX != 1.0 or _SY != 1.0:
        pts = [(_PX + (px - _PX) * _SX, _PY + (py - _PY) * _SY)
               for (px, py) in pts]
    # ensure a consistent (positive) winding so spans come out ordered
    area = 0.0
    for i in range(n):
        ax, ay = pts[i]
        bx, by = pts[(i + 1) % n]
        area += ax * by - ay * bx
    if area < 0:
        pts = pts[::-1]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    y0 = max(0, int(min(ys)))
    y1 = min(h - 1, int(max(ys)) + 1)
    if min(xs) > w - 1 or max(xs) < 0 or y0 > y1:
        return
    inv = 1.0 / ss
    off = 0.5 * inv
    weight = 1.0 / (ss * ss)
    for y in range(y0, y1 + 1):
        # exact span of the polygon on this scanline (sample at y + 0.5)
        sy = y + 0.5
        xl = 1e18
        xr = -1e18
        for i in range(n):
            ax, ay = pts[i]
            bx, by = pts[(i + 1) % n]
            if ay == by:
                if abs(sy - ay) <= 0.5:
                    xl = min(xl, ax, bx)
                    xr = max(xr, ax, bx)
                continue
            lo, hi = (ay, by) if ay < by else (by, ay)
            if lo <= sy <= hi:
                t = (sy - ay) / (by - ay)
                xx = ax + (bx - ax) * t
                xl = min(xl, xx)
                xr = max(xr, xx)
        if xr < xl:
            continue
        i_l = int(xl) + 1
        i_r = int(xr)
        for x in range(max(0, i_l), min(w - 1, i_r) + 1):
            _blend(x, y, w, 1.0)
        # edges: super-sample the two boundary pixels
        for x in set((int(xl), int(xl) + 1, int(xr), int(xr) + 1)):
            if x < 0 or x >= w:
                continue
            if i_l <= x <= i_r:
                continue
            hit = 0
            for syy in range(ss):
                py = y + syy * inv + off
                for sxx in range(ss):
                    px = x + sxx * inv + off
                    inside = True
                    for i in range(n):
                        ax, ay = pts[i]
                        bx, by = pts[(i + 1) % n]
                        if _cross(ax, ay, bx, by, px, py) < 0:
                            inside = False
                            break
                    if inside:
                        hit += 1
            if hit:
                _blend(x, y, w, hit * weight)


def ellipse(cx, cy, rx, ry, w=W, h=H, rot=0.0, ss=3):
    """Fill a rotated ellipse with anti-aliased edge coverage.

    Sampling is restricted to a thin band around the analytic edge, which
    keeps the anti-aliasing identical in appearance while being much faster
    than super-sampling every interior pixel (interiors are fully opaque).
    """
    if rx <= 0 or ry <= 0:
        return
    import math

    if _SX != 1.0 or _SY != 1.0:
        cx = _PX + (cx - _PX) * _SX
        cy = _PY + (cy - _PY) * _SY
        rx = rx * _SX
        ry = ry * _SY
    ca = math.cos(-rot)
    sa = math.sin(-rot)
    # conservative axis-aligned bound of the rotated ellipse
    ex = math.hypot(rx * ca, ry * sa) + 1.5
    ey = math.hypot(rx * sa, ry * ca) + 1.5
    x0 = max(0, int(cx - ex))
    x1 = min(w - 1, int(cx + ex) + 1)
    y0 = max(0, int(cy - ey))
    y1 = min(h - 1, int(cy + ey) + 1)
    if x0 > x1 or y0 > y1:
        return
    inv = 1.0 / ss
    off = 0.5 * inv
    weight = 1.0 / (ss * ss)
    irx2 = 1.0 / (rx * rx)
    iry2 = 1.0 / (ry * ry)
    # analytic radius (in pixels) for the inner "solid" test
    band = 2.0
    _c0, _c1, _c2 = float(_cur[0]), float(_cur[1]), float(_cur[2])
    for y in range(y0, y1 + 1):
        dy = y + 0.5 - cy
        for x in range(x0, x1 + 1):
            dx = x + 0.5 - cx
            lx = dx * ca - dy * sa
            ly = dx * sa + dy * ca
            d = lx * lx * irx2 + ly * ly * iry2
            # quick reject / full accept using a generous normalised band
            if d > 1.0 + band:
                continue
            if d < 1.0 - band * 0.5:
                # fully inside: opaque write, inlined for speed
                o = y * w + x
                p = _buf[o]
                a = _alpha
                if a >= 0.999:
                    p[0] = _c0
                    p[1] = _c1
                    p[2] = _c2
                else:
                    p[0] += (_c0 - p[0]) * a
                    p[1] += (_c1 - p[1]) * a
                    p[2] += (_c2 - p[2]) * a
                continue
            hit = 0
            for sy in range(ss):
                py = y + sy * inv + off - cy
                for sx in range(ss):
                    qx = x + sx * inv + off - cx
                    qlx = qx * ca - py * sa
                    qly = qx * sa + py * ca
                    if qlx * qlx * irx2 + qly * qly * iry2 <= 1.0:
                        hit += 1
            if hit:
                _blend(x, y, w, hit * weight)


def ring(cx, cy, rx, ry, thick, color_outer, color_inner, ss=3):
    """Draw an oval ring by drawing outer then inner ellipse."""
    color(color_outer)
    ellipse(cx, cy, rx, ry, ss=ss)
    color(color_inner)
    ellipse(cx, cy, rx - thick, ry - thick, ss=ss)


# --- thick line / capsule --------------------------------------------------


def line(ax, ay, bx, by, width, ss=3):
    """Fill a round-capped thick line (capsule) by stacking discs."""
    import math

    if _SX != 1.0 or _SY != 1.0:
        ax = _PX + (ax - _PX) * _SX
        ay = _PY + (ay - _PY) * _SY
        bx = _PX + (bx - _PX) * _SX
        by = _PY + (by - _PY) * _SY
        width = width * _SX
    dx = bx - ax
    dy = by - ay
    length = math.hypot(dx, dy)
    r = width * 0.5
    steps = max(1, int(length / max(1.0, r * 0.6)))
    for i in range(steps + 1):
        t = i / float(steps)
        ellipse(ax + dx * t, ay + dy * t, r, r, ss=ss)


def disc(cx, cy, r, ss=3):
    ellipse(cx, cy, r, r, ss=ss)


# --- soft falloff (for eyes / glow) ---------------------------------------


def soft_disc(cx, cy, r, c, strength=1.0, w=W, h=H):
    """Radial-gradient dab; additive-ish glow for eyes."""
    import math

    x0 = max(0, int(cx - r))
    x1 = min(w - 1, int(cx + r) + 1)
    y0 = max(0, int(cy - r))
    y1 = min(h - 1, int(cy + r) + 1)
    r2 = r * r
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            d2 = (x - cx) ** 2 + (y - cy) ** 2
            if d2 >= r2:
                continue
            t = 1.0 - math.sqrt(d2) / r
            cov = t * t * strength
            p = _buf[y * w + x]
            p[0] += (c[0] - p[0]) * cov
            p[1] += (c[1] - p[1]) * cov
            p[2] += (c[2] - p[2]) * cov


# --------------------------------------------------------------------------
# PNG encoder
# --------------------------------------------------------------------------


def _to_bytes(w, h):
    out = bytearray()
    for y in range(h):
        out.append(0)  # filter type 0 (None)
        row = _buf[y * w:(y + 1) * w]
        for p in row:
            r = int(p[0] + 0.5)
            g = int(p[1] + 0.5)
            b = int(p[2] + 0.5)
            out.append(0 if r < 0 else (255 if r > 255 else r))
            out.append(0 if g < 0 else (255 if g > 255 else g))
            out.append(0 if b < 0 else (255 if b > 255 else b))
    return bytes(out)


def write_png(path, w, h):
    raw = _to_bytes(w, h)
    comp = zlib.compress(raw, 9)

    def chunk(tag, data):
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)  # 8-bit truecolour
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", comp)
        + chunk(b"IEND", b"")
    )
    with open(path, "wb") as f:
        f.write(png)
    return len(png)


# --------------------------------------------------------------------------
# Palette
# --------------------------------------------------------------------------

CREAM_WALL = (243, 224, 196)
CREAM_WALL2 = (236, 213, 182)
FLOOR = (150, 96, 62)
FLOOR_DARK = (122, 75, 47)
FLOOR_LIGHT = (170, 113, 74)
SKIRT = (78, 42, 30)

DOG_GOLD = (222, 158, 74)
DOG_GOLD_D = (190, 126, 52)
DOG_CREAM = (247, 224, 188)
DOG_CREAM_D = (226, 198, 156)
DOG_NOSE = (58, 38, 32)
DOG_INNER = (150, 96, 84)
EYE_WHITE = (255, 255, 255)
EYE_DARK = (34, 26, 24)
PUPIL = (18, 12, 10)
TONGUE = (232, 118, 128)

CLOTH = (196, 42, 52)
CLOTH_D = (158, 30, 40)
PLATE_WHITE = (248, 246, 238)
PLATE_SHADOW = (214, 210, 196)
ROAST = (168, 88, 40)
ROAST_D = (126, 62, 28)
ROAST_L = (205, 128, 64)
GRAVY = (118, 66, 30)
GRAVY_L = (146, 88, 42)
CRANBERRY = (150, 20, 44)
PIE = (214, 152, 78)
PIE_D = (176, 112, 52)
PIE_FILL = (176, 40, 50)
SPROUT = (86, 140, 62)
SPROUT_D = (58, 104, 44)
TREE_GREEN = (44, 100, 62)
TREE_GREEN_L = (58, 122, 74)
TREE_GREEN_D = (30, 74, 46)
BAUBLE_RED = (206, 46, 52)
BAUBLE_GOLD = (240, 190, 70)
BAUBLE_BLUE = (62, 104, 178)
BAUBLE_GREEN = (70, 168, 108)
TRUNK = (102, 64, 38)
TABLE = (156, 98, 56)
TABLE_LIGHT = (198, 140, 88)
SHADOW = (96, 56, 36)


# --------------------------------------------------------------------------
# Scene
# --------------------------------------------------------------------------


def draw_background():
    # warm wall
    fill_solid(CREAM_WALL)
    color(CREAM_WALL2)
    ellipse(140, 120, 420, 300, ss=2)
    ellipse(900, 210, 380, 340, ss=2)

    # floor
    color(FLOOR)
    polygon([(0, 660), (W, 600), (W, H), (0, H)])
    # floorboards: converging lines
    color(FLOOR_DARK)
    for i in range(-1, 12):
        x = i * 110
        line(x, 690 - 0.06 * x, x - 60 + 0.02 * x, H, 5, ss=2)
    color(FLOOR_LIGHT)
    line(0, 700, 1024, 622, 3, ss=2)


def draw_tree():
    """Christmas tree leaning hard to the right, baubles rolling."""
    # trunk
    color(TRUNK)
    polygon([(150, 630), (196, 636), (206, 800), (158, 800)])
    # leaning tree: segments offset progressively
    lean = 58

    def seg(cx, halfw, topy, boty, c):
        color(c)
        polygon([(cx, topy), (cx + halfw, boty), (cx - halfw, boty)])

    # tiers lean to the right so the whole tree reads as toppling
    seg(150, 172, 96, 300, TREE_GREEN_D)
    seg(178, 158, 210, 402, TREE_GREEN)
    seg(206, 144, 320, 512, TREE_GREEN_D)
    seg(234, 130, 428, 626, TREE_GREEN)
    # lighter facets on the left of each tier (light from the left)
    seg(104, 62, 150, 272, TREE_GREEN_L)
    seg(126, 58, 280, 390, TREE_GREEN_L)
    seg(156, 52, 402, 500, TREE_GREEN_L)

    # lights
    for i, (gx, gy) in enumerate(
        [(78, 208), (196, 268), (120, 330), (272, 384), (188, 424),
         (330, 476), (250, 530), (360, 586), (292, 618)]
    ):
        color(BAUBLE_GOLD if i % 2 == 0 else BAUBLE_RED)
        disc(gx, gy, 15, ss=2)

    # star knocked clean off the top, lying on the floor to the left
    color(BAUBLE_GOLD)
    _star(70, 520, 40, 18)
    color((196, 148, 44))
    _star(70, 520, 16, 7)
    # bare tree-top pole where the star was
    color(TRUNK)
    line(120, 118, 150, 98, 9, ss=2)


def _star(cx, cy, ro, ri):
    import math

    pts = []
    for i in range(10):
        r = ro if i % 2 == 0 else ri
        a = -math.pi / 2 + i * math.pi / 5
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    # draw as fan of outer-centre triangles + inner quads (all convex)
    for i in range(10):
        a1 = pts[i]
        a2 = pts[(i + 1) % 10]
        polygon([(cx, cy), a1, a2], ss=2)


def draw_table():
    """Ruined dinner table behind/right of the dog, cloth askew."""
    # shadow under the table
    color(SHADOW)
    ellipse(700, 640, 330, 46, ss=2)

    # cloth hanging down (askew, pulled toward viewer)
    color(CLOTH_D)
    polygon([(420, 360), (900, 296), (978, 520), (952, 604),
             (860, 560), (700, 606), (520, 566), (404, 452)])
    color(CLOTH)
    polygon([(420, 360), (900, 296), (960, 492), (860, 470),
             (700, 516), (520, 486), (410, 440)])

    # far legs
    color(TABLE)
    polygon([(470, 470), (500, 470), (492, 640), (462, 640)])
    color(TABLE_LIGHT)
    polygon([(736, 470), (768, 470), (790, 540), (766, 546)])

    # table top: brushed toward viewer, tilted
    color(TABLE)
    polygon([(404, 352), (930, 286), (952, 372), (420, 448)])
    color(TABLE_LIGHT)
    polygon([(404, 352), (930, 286), (936, 310), (410, 378)])

    # cloth top surface
    color(CLOTH)
    polygon([(430, 366), (912, 306), (934, 372), (446, 438)])

    # --- plates & glassware -------------------------------------------------
    # fallen plate on the near edge of the table
    color(PLATE_SHADOW)
    ellipse(640, 400, 108, 34, ss=2)
    color(PLATE_WHITE)
    ellipse(636, 396, 104, 30, ss=2)
    color(PLATE_SHADOW)
    ellipse(636, 396, 70, 19, ss=2)

    # tipped wine glass on the table
    color((214, 228, 236))
    ellipse(520, 370, 46, 20, ss=2)
    color((236, 246, 250))
    ellipse(516, 366, 30, 12, ss=2)
    # glass stem
    color((214, 228, 236))
    polygon([(498, 366), (512, 372), (548, 352), (556, 360)])

    # upended gravy boat on table
    _gravy_boat(760, 336, -0.35, on_table=True)

    # grape-ish spill on the table
    color(CRANBERRY)
    ellipse(840, 402, 44, 16, ss=2)
    color(CRANBERRY)
    ellipse(690, 356, 26, 10, ss=2)

    # broken plate shard
    color(PLATE_WHITE)
    polygon([(560, 430), (610, 424), (596, 458)])
    polygon([(880, 344), (918, 340), (906, 366)])


def _gravy_boat(cx, cy, rot, on_table=True):
    """Small drawn gravy boat (polygon body + handle), rot in radians."""
    import math

    ca = math.cos(rot)
    sa = math.sin(rot)

    def tr(px, py):
        return (cx + px * ca - py * sa, cy + px * sa + py * ca)

    body = [(-70, -28), (62, -34), (74, 4), (20, 40), (-58, 26)]
    color((240, 236, 226))
    polygon([tr(*p) for p in body])
    color((206, 200, 186))
    polygon([tr(-58, 26), tr(20, 40), tr(74, 4), tr(66, 16),
             tr(16, 50), tr(-54, 36)])
    # handle
    color((240, 236, 226))
    line(tr(-70, -26)[0], tr(-70, -26)[1], tr(-104, -6)[0], tr(-104, -6)[1], 16, ss=2)
    # lip + gravy inside
    color(GRAVY)
    polygon([tr(-68, -26), tr(58, -32), tr(52, -20), tr(-62, -14)])
    # spout drip
    color(GRAVY_L)
    ellipse(tr(62, 8)[0], tr(62, 8)[1], 8, 12, ss=2)


def draw_gloating_spills():
    """Gravy + cranberry puddles across the floor (the visual evidence)."""
    # big gravy slick under/to the right
    color(GRAVY)
    polygon([(556, 706), (700, 664), (860, 682), (930, 742),
             (846, 800), (672, 806), (566, 764), (528, 734)])
    color(GRAVY_L)
    ellipse(700, 712, 82, 22, ss=2)
    color(GRAVY)
    ellipse(760, 770, 60, 18, ss=2)

    # gravy drip trail from the table edge
    color(GRAVY)
    for (dx, dy, r) in [(612, 470, 16), (606, 512, 12), (612, 548, 9),
                        (606, 580, 7), (610, 612, 5)]:
        disc(dx, dy, r, ss=2)

    # cranberry sauce blobs on floor
    color(CRANBERRY)
    polygon([(300, 852), (392, 840), (430, 886), (366, 920), (296, 902)])
    disc(412, 846, 18, ss=2)
    disc(268, 878, 12, ss=2)
    color((176, 34, 58))
    ellipse(348, 878, 40, 14, ss=2)


def draw_roast():
    """Toppled roast turkey on the floor: body on its side, legs in the air."""
    # shadow
    color(SHADOW)
    ellipse(300, 852, 230, 44, ss=2)

    # body lying on its side (big, unmissable)
    color(ROAST_D)
    ellipse(300, 786, 196, 140, rot=-0.22, ss=3)
    color(ROAST)
    ellipse(296, 776, 186, 132, rot=-0.22, ss=3)
    color(ROAST_L)
    ellipse(238, 714, 118, 72, rot=-0.34, ss=2)
    color(ROAST)
    ellipse(372, 740, 84, 54, rot=0.2, ss=2)
    # browned top edge
    color(ROAST_D)
    ellipse(300, 878, 150, 46, rot=-0.2, ss=2)

    # two drumsticks pointing up-left (roast has flipped over)
    for (bx, by, tx, ty, wdt, kx, ky) in (
        (232, 700, 132, 566, 46, 122, 548),
        (286, 676, 232, 512, 44, 222, 496),
    ):
        color(ROAST_D)
        line(bx, by, tx, ty, wdt + 10, ss=2)
        color(ROAST)
        line(bx, by, tx, ty, wdt, ss=2)
        color(ROAST_L)
        line(bx + 6, by - 4, tx + 8, ty + 10, wdt * 0.4, ss=2)
        color(ROAST_D)
        disc(kx, ky, wdt * 0.78, ss=2)
        color(ROAST)
        disc(kx - 2, ky - 3, wdt * 0.62, ss=2)
        color((232, 214, 196))
        ellipse(kx - 10, ky - 8, wdt * 0.3, wdt * 0.22, ss=2)

    # cavity with stuffing tumbling out
    color(ROAST_D)
    ellipse(430, 800, 56, 38, rot=0.4, ss=2)
    color(PIE_D)
    ellipse(436, 804, 40, 24, rot=0.4, ss=2)
    color((206, 160, 96))
    for (sx, sy, r) in [(486, 862, 14), (520, 830, 10), (452, 884, 9),
                        (534, 872, 7), (410, 890, 8)]:
        disc(sx, sy, r, ss=2)

    # sausage + veg flung out
    color(ROAST_D)
    line(120, 830, 196, 860, 22, ss=2)
    line(500, 726, 566, 744, 16, ss=2)
    color(SPROUT)
    disc(472, 700, 15, ss=2)
    color(SPROUT_D)
    disc(480, 694, 9, ss=2)

def draw_mince_pies():
    """Scattered mince pies: big ovals with red filling oozing out."""
    pies = [
        (690, 858, 74, 28, -0.22),
        (836, 918, 66, 25, 0.30),
        (944, 800, 58, 22, -0.55),
        (556, 968, 62, 24, 0.12),
        (110, 930, 54, 21, -0.85),
        (96, 812, 48, 19, 0.55),
    ]
    for (px, py, rx, ry, rot) in pies:
        color(SHADOW)
        ellipse(px + 5, py + 12, rx, ry, rot=rot, ss=2)
        color(PIE_D)
        ellipse(px + 4, py + 5, rx, ry, rot=rot, ss=2)
        color(PIE)
        ellipse(px, py, rx, ry, rot=rot, ss=2)
        color((232, 182, 112))
        ellipse(px - rx * 0.26, py - ry * 0.30, rx * 0.5, ry * 0.44,
                rot=rot, ss=2)
        # red filling bulging out of the side
        color(PIE_FILL)
        ellipse(px + rx * 0.34, py + ry * 0.16, rx * 0.30, ry * 0.46,
                rot=rot, ss=2)
        color((198, 26, 50))
        ellipse(px + rx * 0.30, py + ry * 0.10, rx * 0.16, ry * 0.26,
                rot=rot, ss=2)
    # one pie smashed flat, filling splattered
    color(PIE_FILL)
    polygon([(790, 872), (858, 890), (826, 920), (770, 900)])
    color((198, 26, 50))
    disc(872, 856, 10, ss=2)
    disc(756, 918, 8, ss=2)


def draw_dog():
    """Big central dog: torso first, then the magnified head group on top."""
    draw_dog_body()
    # The head, ears, face and the guilty front paw are the story; draw them
    # through the subject transform so they grow without the torso overflowing.
    try:
        subject_scale(DOG_SCALE)
        draw_dog_head()
        draw_dog_guilty_paw()
    finally:
        subject_scale(1.0)


def draw_dog_body():
    """Torso, haunches and the planted (innocent) left front leg."""
    # --- separation: dark halo so the gold body never melts into the floor
    color((84, 48, 32))
    ellipse(486, 806, 316, 214, rot=-0.04, ss=2)
    ellipse(500, 646, 268, 232, ss=2)

    # --- body shadow ------------------------------------------------------
    color(SHADOW)
    ellipse(470, 992, 300, 34, ss=2)

    # --- tail curled behind ----------------------------------------------
    color(DOG_GOLD_D)
    ellipse(232, 900, 96, 46, rot=-0.5, ss=2)
    color(DOG_GOLD)
    ellipse(236, 892, 86, 38, rot=-0.5, ss=2)

    # --- body -------------------------------------------------------------
    color(DOG_GOLD_D)
    ellipse(478, 836, 268, 172, rot=-0.06, ss=3)
    color(DOG_GOLD)
    ellipse(470, 824, 258, 162, rot=-0.06, ss=3)
    color(DOG_CREAM_D)
    ellipse(540, 856, 172, 116, rot=-0.05, ss=2)
    color(DOG_CREAM)
    ellipse(534, 846, 160, 104, rot=-0.05, ss=2)

    # rear haunch
    color(DOG_GOLD)
    ellipse(688, 890, 118, 88, rot=0.2, ss=2)
    color(DOG_GOLD_D)
    ellipse(700, 900, 96, 66, rot=0.2, ss=2)
    # back paw (clean-ish, tucked)
    color(DOG_CREAM)
    ellipse(790, 966, 74, 34, ss=2)
    color(DOG_CREAM_D)
    for i in range(3):
        line(806 + i * 22, 948, 826 + i * 20, 980, 6, ss=2)

    # --- front legs -------------------------------------------------------
    # both legs live in draw_dog_head() so they scale with the head group
    color(DOG_GOLD_D)
    polygon([(300, 780), (356, 792), (352, 872), (296, 872)])
    color(DOG_GOLD)
    polygon([(302, 780), (348, 792), (344, 870), (300, 870)])
    color(DOG_GOLD_D)
    polygon([(566, 792), (624, 800), (618, 872), (556, 876)])
    color(DOG_GOLD)
    polygon([(568, 794), (618, 802), (612, 870), (560, 874)])

    # (head continued in draw_dog_head)


def draw_dog_head():
    # --- front legs (scaled with the head group) --------------------------
    color(DOG_GOLD_D)
    polygon([(296, 846), (358, 860), (354, 986), (290, 986)])
    color(DOG_GOLD)
    polygon([(299, 846), (350, 860), (346, 982), (295, 982)])
    color(DOG_CREAM)
    ellipse(320, 986, 50, 32, ss=2)

    # right leg, tapering to the raised guilty paw
    color(DOG_GOLD_D)
    polygon([(556, 852), (626, 862), (640, 928), (534, 934)])
    color(DOG_GOLD)
    polygon([(559, 855), (620, 864), (632, 924), (539, 930)])

    # --- head -------------------------------------------------------------
    # ears back: flattened along the head sides, angled back/down
    color(DOG_GOLD_D)
    polygon([(300, 330), (238, 404), (268, 512), (330, 448)])
    polygon([(658, 316), (726, 392), (700, 508), (628, 440)])
    color(DOG_GOLD)
    polygon([(308, 344), (256, 410), (282, 498), (332, 444)])
    polygon([(650, 330), (712, 400), (688, 496), (630, 436)])
    color(DOG_INNER)
    polygon([(320, 366), (280, 418), (298, 476), (330, 440)])
    polygon([(638, 348), (700, 408), (680, 476), (634, 434)])

    # head base
    color(DOG_GOLD_D)
    ellipse(480, 420, 200, 186, ss=3)
    color(DOG_GOLD)
    ellipse(480, 412, 192, 178, ss=3)

    # top of head highlight
    color((232, 174, 96))
    ellipse(452, 292, 104, 52, ss=2)

    # cheeks / cream mask
    color(DOG_CREAM_D)
    ellipse(480, 486, 152, 120, ss=3)
    color(DOG_CREAM)
    ellipse(480, 480, 144, 112, ss=3)
    # blaze up the forehead
    color(DOG_CREAM)
    polygon([(430, 372), (528, 372), (508, 300), (462, 296)])
    color(DOG_CREAM_D)
    polygon([(452, 372), (528, 372), (508, 300), (476, 296)])

    # --- eyes: BIG and innocent ------------------------------------------
    for ex, sgn in ((396, -1), (564, 1)):
        # dark rim makes the white pop at thumbnail size
        color((96, 62, 40))
        ellipse(ex, 388, 82, 86, ss=3)
        color(EYE_WHITE)
        ellipse(ex, 388, 74, 78, ss=3)
        # large dark iris, sitting high => "who, me?"
        ix = ex + sgn * 6
        iy = 380
        color(EYE_DARK)
        disc(ix, iy, 46, ss=3)
        color(PUPIL)
        disc(ix, iy + 3, 33, ss=3)
        # catchlights (the "innocent sparkle") - big and offset
        color(EYE_WHITE)
        disc(ix - 15, iy - 14, 15, ss=3)
        disc(ix + 16, iy + 14, 7, ss=2)
        color((255, 246, 226))
        disc(ix + 9, iy - 21, 5, ss=2)
        # glossy wet lower lid (watery, about to be blamed)
        color((196, 220, 230))
        ellipse(ex, 448, 58, 14, ss=2)
        color(EYE_WHITE)
        ellipse(ex, 442, 52, 11, ss=2)
        # droopy cream lower lid
        color(DOG_CREAM_D)
        polygon(_lid_pts(ex, sgn))
        # raised, slanted "worried" brow
        color((150, 96, 40))
        line(ex - 58 * -sgn + sgn * 8, 296, ex + 52 * -sgn + sgn * 8, 312, 13, ss=2)

    # --- muzzle + nose ----------------------------------------------------
    color(DOG_CREAM)
    ellipse(480, 520, 112, 88, ss=3)
    # nose (big, glossy, unmistakable)
    color((44, 28, 24))
    ellipse(480, 482, 50, 38, ss=3)
    color((18, 10, 8))
    ellipse(480, 474, 38, 22, ss=2)
    color((30, 18, 14))
    ellipse(468, 492, 13, 8, ss=2)
    color((112, 76, 66))
    ellipse(496, 464, 12, 6, ss=2)  # nose shine
    # mouth: gentle worried downturn
    color((70, 44, 38))
    line(480, 508, 480, 532, 10, ss=2)
    color((70, 44, 38))
    _curve(
        [(440, 532), (458, 552), (502, 552), (520, 532)], 9
    )

    # --- tongue tip (nervous little blep) --------------------------------
    color(TONGUE)
    polygon([(468, 546), (494, 546), (490, 570), (472, 570)])
    color((212, 96, 108))
    line(481, 552, 481, 566, 5, ss=2)

    # --- whisker dots -----------------------------------------------------
    color((176, 132, 98))
    for (wx, wy) in [(424, 516), (440, 530), (424, 544), (536, 516),
                     (520, 530), (536, 544)]:
        disc(wx, wy, 4, ss=2)

    # --- gravy + cranberry smears on muzzle (big, squirrelly, obvious) ---
    color(GRAVY)
    polygon([(370, 512), (420, 486), (452, 520), (438, 560),
             (392, 570), (362, 542)])
    color(GRAVY_L)
    ellipse(400, 516, 26, 13, rot=-0.4, ss=2)
    color(CRANBERRY)
    polygon([(492, 488), (548, 470), (586, 508), (556, 556),
             (506, 546), (488, 516)])
    color((186, 30, 54))
    ellipse(540, 506, 24, 12, rot=-0.3, ss=2)
    color((206, 56, 74))
    disc(520, 524, 8, ss=2)
    # drips running down the chin
    color(GRAVY)
    disc(404, 578, 9, ss=2)
    disc(398, 602, 7, ss=2)
    color(CRANBERRY)
    disc(534, 566, 8, ss=2)
    disc(528, 588, 6, ss=2)

    # (guilty paw drawn in draw_dog_guilty_paw)


def draw_dog_guilty_paw():
    # --- the guilty paw: hoisted up, dripping, unmistakable --------------
    color(GRAVY)
    polygon([(536, 908), (636, 900), (650, 976), (528, 982)])
    color(GRAVY_L)
    ellipse(586, 922, 32, 11, rot=-0.1, ss=2)
    color(CRANBERRY)
    polygon([(600, 944), (648, 940), (652, 972), (604, 976)])
    # toe separation on the messy paw
    color(DOG_CREAM)
    for k in range(3):
        line(566 + k * 24, 944, 570 + k * 24, 972, 5, ss=2)
    # drips falling off the paw
    color(GRAVY)
    disc(560, 992, 9, ss=2)
    disc(624, 988, 7, ss=2)
    # smears trailing up the guilty leg
    color(GRAVY)
    disc(596, 878, 9, ss=2)
    disc(604, 858, 7, ss=2)
    color(CRANBERRY)
    disc(574, 868, 7, ss=2)

    # --- a smear of cranberry on the cheek too ---------------------------
    color(CRANBERRY)
    ellipse(608, 464, 20, 11, rot=0.6, ss=2)


def _lid_pts(ex, sgn):
    """Cream crescent under the outer lower eyelid (droopy, sad)."""
    return [
        (ex + sgn * 12, 456), (ex + sgn * 56, 444),
        (ex + sgn * 60, 462), (ex + sgn * 14, 474),
    ]


def _curve(pts, width):
    for i in range(len(pts) - 1):
        line(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], width, ss=2)


def draw_paw_prints():
    """Gravy paw prints leading from the table to the dog (evidence)."""
    spots = [(300, 636, 1.15), (356, 700, 1.0), (410, 764, 0.85)]
    for (px, py, s) in spots:
        color(GRAVY)
        ellipse(px, py + 20 * s, 20 * s, 15 * s, ss=2)
        for k in range(4):
            dx = (-18 + k * 12) * s
            dy = (-14 - (4 - k) * 3) * s
            disc(px + dx, py + dy, 6.5 * s, ss=2)
        color(CRANBERRY)
        disc(px + 22 * s, py + 28 * s, 5 * s, ss=2)


def draw_baubles_rolling():
    """Baubles rolling away from the leaning tree."""
    items = [
        (266, 690, 26, BAUBLE_RED, (222, 92, 96)),
        (150, 748, 22, BAUBLE_GOLD, (248, 214, 130)),
        (238, 856, 18, BAUBLE_BLUE, (110, 148, 210)),
        (700, 654, 20, BAUBLE_GREEN, (120, 202, 150)),
        (966, 610, 16, BAUBLE_RED, (222, 92, 96)),
    ]
    for (bx, by, r, c, hi) in items:
        color(SHADOW)
        ellipse(bx + 3, by + r * 0.8, r * 0.9, r * 0.3, ss=2)
        color(c)
        disc(bx, by, r, ss=3)
        color(hi)
        disc(bx - r * 0.32, by - r * 0.34, r * 0.36, ss=2)
        # cap & thread on a couple
        color((186, 180, 160))
        ellipse(bx + r * 0.05, by - r * 0.92, r * 0.25, r * 0.16, ss=2)

    # loose ribbon squiggle
    color(BAUBLE_RED)
    _curve([(120, 700), (146, 716), (128, 736), (152, 752)], 7)


def draw_vignette_and_grain():
    """Light vignette + tiny grain dots for craft (cheap, seeded)."""
    import random

    rnd = random.Random(20251225)
    for _ in range(9000):
        x = rnd.randrange(W)
        y = rnd.randrange(H)
        p = _buf[y * W + x]
        d = rnd.choice((-9, -6, -3, 3, 5, 8))
        p[0] += d
        p[1] += d
        p[2] += d


def render():
    new_canvas(W, H)
    draw_background()
    # --- background props: drawn at 1:1, they fill the frame -------------
    draw_tree()
    draw_table()
    draw_gloating_spills()
    draw_baubles_rolling()
    draw_roast()
    draw_mince_pies()
    # --- subject: magnified so the dog dominates the thumbnail -----------
    try:
        draw_paw_prints()
        draw_dog()
    finally:
        subject_scale(1.0)
    try:
        draw_vignette_and_grain()
    except Exception:
        pass


# --------------------------------------------------------------------------
# Entry point (fail-safe)
# --------------------------------------------------------------------------


def main():
    out_path = os.path.join(OUT_DIR, OUT_NAME)
    try:
        render()
    except Exception:
        # If rendering blew up, still produce a valid plain image.
        try:
            new_canvas(W, H)
            fill_solid(CREAM_WALL)
        except Exception:
            pass
    try:
        if not os.path.isdir(OUT_DIR):
            os.makedirs(OUT_DIR, exist_ok=True)
    except Exception:
        pass
    try:
        size = write_png(out_path, W, H)
        print("wrote %s (%d bytes)" % (out_path, size))
    except Exception as exc:  # pragma: no cover - last resort
        try:
            print("failed to write %s: %s" % (out_path, exc))
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    try:
        import sys

        sys.stdout.flush()
    except Exception:
        pass
    os._exit(0)
