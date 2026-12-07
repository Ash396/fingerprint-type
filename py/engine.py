"""Fingerprint Type engine: fingerprint image -> a personal alphabet.

THE RULES
---------
Template (the same for everyone)
  T1. Every capital comes from one single-line font: Hershey Roman Simplex
      (A. V. Hershey, US Naval Weapons Laboratory, c. 1967; public domain).
  T2. Each stroke is simplified to its turning points (tolerance: 0.9 font units).
      These are the anchors. An anchor is a
         terminal  - one segment touches it   (a stroke end)
         junction  - three or more touch it    (where strokes meet)
         corner    - exactly two touch it      (a bend)
  T3. Placement: find the largest circle that fits inside the fingerprint. The letter is
      centred on that circle, with cap height C = radius / 0.7 (so the whole letter,
      bubble included, stays on the finger), but never more than 36% of the print's height.
      All distances below are fractions of this cap height (C).

Snap (shape)
  S1. Only minutiae closer than 0.25 x C to an anchor count.
  S2. Terminals prefer a ridge ending, junctions prefer a ridge split, corners take either.
      If the preferred kind isn't in range, the other kind is used instead.
  S3. Each minutia can be used once per letter. Pairs are settled closest-first
      (preferred kind before fallback), so two anchors never collapse onto one point.
  S4. An anchor with no minutia in range stays where the template put it.

Swell (weight)
  W1. Minutia density: put a dot on every minutia, blur with a Gaussian of 0.15 x C,
      divide by the value at the 98th percentile inside the print, cap at 1.
      Result D is 0 (no minutiae nearby) .. 1 (densest area).
  W2. Stroke thickness at each point = (0.55 + 0.95 x D) x base thickness.
         Line  base: 2.2 pt line width.     Bubble base: radius 0.105 x C.

Bubble
  B1. Draw a disc of that radius at every point along the snapped strokes (every 3 px).
  B2. Round it: blur with a Gaussian of 0.04 x C, keep everything above 50%.
  B3. Fill: the letter shows the person's own ridges inside that shape.

Bleed (Bold only: the edge of the letter behaves like ink, not a stencil)
  K1. The core is the bubble shrunk by 0.02 x C. Every ridge inside it is inked.
  K2. From the core, ink travels outward along the ridges. Moving along a ridge costs 1 per
      pixel; crossing a white gap between ridges costs 7 per pixel.
  K3. Ink stops after a travel cost of 0.11 x C x swell (swell of the nearest stroke point).
  K4. Taper: a ridge pixel stays inked only if it is deep enough inside its ridge. The required
      depth grows with how far the ink has travelled, so ridges thin to points at the edge.
"""
import base64
import io
import numpy as np
from PIL import Image
from scipy import ndimage
from skimage.filters import threshold_local, threshold_otsu
from scipy.signal import fftconvolve
from skimage.graph import MCP_Geometric
from skimage.morphology import (skeletonize, remove_small_objects, remove_small_holes,
                                binary_opening, disk)

TARGET_PERIOD = 16          # we rescale every print so ridges are ~16 px apart
CAP_FRAC = 0.36
RDP_EPS = 0.9
SNAP_F = 0.25
SWELL_BLUR_F = 0.15
SWELL_MIN, SWELL_GAIN = 0.55, 0.95
BUBBLE_F = 0.105
ROUND_F = 0.04
STEP = 3
BLEED_F = 0.11              # how far ink travels beyond the bubble, x C x swell
BLEED_GAP = 7.0             # crossing a white gap costs this much more than following a ridge
CORE_SHRINK_F = 0.02
WINDOW_F = 0.95             # half-size of each letter's square tile, in cap heights
ALPHABET = [chr(c) for c in range(65, 91)]

try:                        # the font package (desktop app) ...
    from HersheyFonts import HersheyFonts
    _font = HersheyFonts()
    _font.load_default_font("futural")
    _strokes = lambda ch: _font.strokes_for_text(ch)
except ImportError:         # ... or the same strokes saved to a file (web version)
    import json, os
    _HERE = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(_HERE, "hershey_futural.json")) as _f:
        _GLYPHS = json.load(_f)
    _strokes = lambda ch: _GLYPHS[ch]


# =========================================================== 1. read the print
def estimate_period(g):
    """Ridge spacing in pixels, from the strongest frequency in the centre of the image."""
    h, w = g.shape
    s = min(h, w, 256)
    c = g[h // 2 - s // 2: h // 2 + s // 2, w // 2 - s // 2: w // 2 + s // 2]
    c = (c - c.mean()) * np.hanning(s)[:, None] * np.hanning(s)[None, :]
    F = np.abs(np.fft.fftshift(np.fft.fft2(c)))
    yy, xx = np.indices(F.shape)
    r = np.hypot(yy - s / 2, xx - s / 2).astype(int)
    radial = np.bincount(r.ravel(), F.ravel()) / np.maximum(np.bincount(r.ravel()), 1)
    lo, hi = int(s / 30), int(s / 4)                 # periods between 4 and 30 px
    rr = np.arange(len(radial))
    k = lo + int(np.argmax((radial * rr)[lo:hi]))    # x r flattens the 1/f fall-off
    return s / k


class NotAFingerprint(ValueError):
    """Raised with a short, visitor-friendly reason."""


def _drop_small(fn, mask, n):
    """Remove specks/holes of n pixels or fewer (works with old and new scikit-image)."""
    try:
        return fn(mask, max_size=n)                 # scikit-image 0.26+
    except TypeError:                               # older versions (e.g. the web version)
        return fn(mask, n + 1)


def load_print(image):
    """image: path, bytes, or PIL image. Returns dict with gray, ridges, area."""
    if isinstance(image, (bytes, bytearray)):
        image = Image.open(io.BytesIO(image))
    elif isinstance(image, str):
        image = Image.open(image)
    if image.mode in ("RGBA", "LA", "P"):           # transparent images: put them on white
        image = image.convert("RGBA")
        bg = Image.new("RGBA", image.size, (255, 255, 255, 255))
        image = Image.alpha_composite(bg, image)
    im = image.convert("L")                         # colour images become grayscale here
    g0 = np.asarray(im, float) / 255
    scale = TARGET_PERIOD / estimate_period(g0)
    scale = float(np.clip(scale, 0.5, 4))
    im = im.resize((int(im.width * scale), int(im.height * scale)), Image.BICUBIC)
    g = np.asarray(im, float) / 255
    s = TARGET_PERIOD
    # 1. keep only the ridge-sized detail: removes smudges, shadows and the sensor's dark edges
    bp = ndimage.gaussian_filter(g, 0.12 * s) - ndimage.gaussian_filter(g, 0.6 * s)
    # 2. the fingerprint is wherever that detail is strong and regular
    energy = ndimage.gaussian_filter(bp ** 2, 1.5 * s)
    area = energy > threshold_otsu(energy)
    area = binary_opening(area, disk(int(0.8 * s)))
    lab, n = ndimage.label(area)
    if n:
        area = lab == (1 + np.argmax(ndimage.sum(area, lab, range(1, n + 1))))
    area = ndimage.binary_fill_holes(area)
    area = ndimage.binary_erosion(area, iterations=int(0.5 * s))
    # 3. smooth each ridge along its own direction (oriented Gabor filter)
    gx, gy = ndimage.sobel(bp, 1), ndimage.sobel(bp, 0)
    sm = 0.7 * s
    jxx, jyy, jxy = (ndimage.gaussian_filter(a, sm) for a in (gx * gx, gy * gy, gx * gy))
    theta = 0.5 * np.arctan2(2 * jxy, jxx - jyy)          # direction across the ridges
    nb = 16
    bins = ((theta % np.pi) / np.pi * nb).astype(int) % nb
    r = int(s)
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    resp = np.zeros_like(g)
    for b in range(nb):
        a = (b + 0.5) * np.pi / nb
        across = xx * np.cos(a) + yy * np.sin(a)
        along = -xx * np.sin(a) + yy * np.cos(a)
        k = np.exp(-(across ** 2) / (2 * (0.3 * s) ** 2) - (along ** 2) / (2 * (0.55 * s) ** 2)) \
            * np.cos(2 * np.pi * across / s)
        k -= k.mean()
        m = bins == b
        if m.any():
            resp[m] = fftconvolve(bp, k, mode="same")[m]
    ridges = (resp < 0) & area                              # ridges are the dark lines
    ridges = _drop_small(remove_small_holes, ridges, 60)
    ridges = _drop_small(remove_small_objects, ridges, 60)
    return dict(gray=g, ridges=ridges, area=area, scale=scale)


def find_minutiae(ridges, area):
    sk = skeletonize(ridges)
    p = np.pad(sk, 1).astype(int)
    nb = [p[0:-2, 1:-1], p[0:-2, 2:], p[1:-1, 2:], p[2:, 2:],
          p[2:, 1:-1], p[2:, 0:-2], p[1:-1, 0:-2], p[0:-2, 0:-2]]
    cn = sum(abs(nb[i] - nb[(i + 1) % 8]) for i in range(8)) // 2
    inner = ndimage.binary_erosion(area, iterations=12)
    pts = [(x, y, "end") for y, x in np.argwhere(sk & (cn == 1) & inner)]
    pts += [(x, y, "split") for y, x in np.argwhere(sk & (cn >= 3) & inner)]
    kept = []                                   # merge points closer than 6 px
    for x, y, t in pts:
        if all((x - a) ** 2 + (y - b) ** 2 > 36 for a, b, _ in kept):
            kept.append((int(x), int(y), t))
    return sk, kept


def check_fingerprint(P, minutiae):
    """Reject images that are clearly not fingerprints (thresholds from real scans vs. photos/noise)."""
    cells = P["area"].sum() / TARGET_PERIOD ** 2      # finger area measured in ridge-gap squares
    if cells < 150:
        raise NotAFingerprint("No fingerprint ridges found. Try pressing a little longer.")
    if len(minutiae) < 8:
        raise NotAFingerprint("Not enough ridge detail. Try a clearer scan.")
    if len(minutiae) / cells > 0.25:
        raise NotAFingerprint("That doesn't look like a fingerprint.")


def analyse(image):
    try:
        P = load_print(image)
    except NotAFingerprint:
        raise
    except Exception:
        raise NotAFingerprint("That image couldn't be read. Try a PNG or JPG.")
    if not P["area"].any():
        raise NotAFingerprint("No fingerprint ridges found. Try pressing a little longer.")
    sk, minutiae = find_minutiae(P["ridges"], P["area"])
    check_fingerprint(P, minutiae)
    inside = ndimage.gaussian_filter(ndimage.distance_transform_edt(P["area"]), 3)
    cy, cx = np.unravel_index(np.argmax(inside), inside.shape)
    radius = inside[cy, cx]
    ys = np.nonzero(P["area"].any(1))[0]
    cap = min(CAP_FRAC * (ys.max() - ys.min()), radius / 0.7)
    dens = np.zeros(P["ridges"].shape)
    for x, y, _ in minutiae:
        dens[y, x] += 1
    dens = ndimage.gaussian_filter(dens, SWELL_BLUR_F * cap)
    dens = np.clip(dens / (np.percentile(dens[P["area"]], 98) + 1e-12), 0, 1)
    P.update(skeleton=sk, minutiae=minutiae, centre=(float(cx), float(cy)), cap=float(cap), density=dens)
    return P


# =========================================================== 2. template
def _rdp(pts, eps):
    pts = np.asarray(pts, float)
    if len(pts) < 3:
        return list(range(len(pts)))
    a, b = pts[0], pts[-1]
    ab, v = b - a, pts - a
    L = np.hypot(*ab)
    d = np.hypot(*v.T) if L < 1e-9 else np.abs(ab[0] * v[:, 1] - ab[1] * v[:, 0]) / L
    i = int(np.argmax(d))
    if d[i] > eps:
        return _rdp(pts[: i + 1], eps)[:-1] + [j + i for j in _rdp(pts[i:], eps)]
    return [0, len(pts) - 1]


def template(ch):
    """Strokes (font units) and anchor types for one capital."""
    raw = [list(map(tuple, s)) for s in _strokes(ch)]
    strokes = [[s[k] for k in _rdp(s, RDP_EPS)] for s in raw]
    for i, s in enumerate(strokes):                 # T-junctions stay connected
        for end in (s[0], s[-1]):
            for j, o in enumerate(strokes):
                if i == j:
                    continue
                for k in range(len(o) - 1):
                    a, b, p = np.array(o[k], float), np.array(o[k + 1], float), np.array(end, float)
                    ab = b - a
                    t = np.dot(p - a, ab) / max(np.dot(ab, ab), 1e-9)
                    if 0.05 < t < 0.95 and np.hypot(*(a + t * ab - p)) < 1.0:
                        o.insert(k + 1, end)
                        break
    deg = {}
    for s in strokes:
        closed = s[0] == s[-1]
        for k, p in enumerate(s):
            deg[p] = deg.get(p, 0) + (2 if 0 < k < len(s) - 1 or closed else 1)
        if closed:
            deg[s[0]] -= 2
    types = {p: "terminal" if d == 1 else "corner" if d == 2 else "junction" for p, d in deg.items()}
    xs = [p[0] for s in strokes for p in s]
    return strokes, types, (min(xs) + max(xs)) / 2


# =========================================================== 3. snap + swell
def build_letter(ch, P):
    strokes, types, mid = template(ch)
    s = P["cap"] / 21.0                              # font cap height = 21 units
    cx, cy = P["centre"]

    def to_px(p):
        return (cx + (p[0] - mid) * s, cy + (p[1] + 1.5) * s)

    want = {"terminal": {"end"}, "junction": {"split"}, "corner": {"end", "split"}}
    mins = np.array([(x, y) for x, y, _ in P["minutiae"]], float).reshape(-1, 2)
    kinds = [t for *_, t in P["minutiae"]]
    R = SNAP_F * P["cap"]
    anchors = list(types.items())
    start = {p: np.array(to_px(p)) for p, _ in anchors}
    # every possible (anchor, minutia) pair within the radius; preferred kind first, then closest
    pairs = []
    for p, t in anchors:
        d = np.hypot(*(mins - start[p]).T) if len(mins) else np.array([])
        for j in np.nonzero(d < R)[0]:
            pairs.append((0 if kinds[j] in want[t] else 1, d[j], p, j))
    pairs.sort(key=lambda x: (x[0], x[1]))
    moved, used, how = {}, set(), {}
    for pref, dist, p, j in pairs:                   # greedy: each anchor once, each minutia once
        if p in moved or j in used:
            continue
        moved[p], how[p] = mins[j], ("match" if pref == 0 else "fallback")
        used.add(j)
    snapped_to = {}
    for p, t in anchors:
        if p not in moved:
            moved[p], how[p] = start[p], "none"
        snapped_to[p] = (tuple(start[p]), tuple(moved[p]), t, how[p])
    H, W = P["ridges"].shape
    dense, widths = [], []
    for st in strokes:
        pts = np.array([moved[p] for p in st])
        out = [pts[0]]
        for a, b in zip(pts, pts[1:]):
            n = max(1, int(np.hypot(*(b - a)) / STEP))
            t = np.linspace(0, 1, n + 1)[1:, None]
            out.extend(a * (1 - t) + b * t)
        d = np.array(out)
        xi = np.clip(d[:, 0].round().astype(int), 0, W - 1)
        yi = np.clip(d[:, 1].round().astype(int), 0, H - 1)
        dense.append(d)
        widths.append(SWELL_MIN + SWELL_GAIN * P["density"][yi, xi])
    return dict(dense=dense, widths=widths, anchors=list(snapped_to.values()))


def bubble_mask(L, P):
    H, W = P["ridges"].shape
    field = np.zeros((H, W))
    for d, w in zip(L["dense"], L["widths"]):
        for (x, y), r in zip(d, w * BUBBLE_F * P["cap"]):
            R = int(r) + 1
            x0, x1 = max(int(x) - R, 0), min(int(x) + R + 1, W)
            y0, y1 = max(int(y) - R, 0), min(int(y) + R + 1, H)
            if x0 >= x1 or y0 >= y1:
                continue
            yy, xx = np.mgrid[y0:y1, x0:x1]
            field[y0:y1, x0:x1] = np.maximum(field[y0:y1, x0:x1], r - np.hypot(xx - x, yy - y))
    m = ndimage.gaussian_filter((field > 0).astype(float), ROUND_F * P["cap"]) > 0.5
    return m


def bleed(L, P):
    """Bold letter with an ink-like edge. Returns (ink, time) in window coordinates.

    time is 0..1: 0-0.5 the bubble fills in outward from the strokes, 0.5-1 ink bleeds past it."""
    x0, y0, size = (int(v) for v in window(P))
    H, W = P["ridges"].shape
    sy0, sy1, sx0, sx1 = max(y0, 0), min(y0 + size, H), max(x0, 0), min(x0 + size, W)
    rid = np.zeros((size, size), bool)
    rid[sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0] = P["ridges"][sy0:sy1, sx0:sx1]
    bub_full = bubble_mask(L, P)
    bub = np.zeros((size, size), bool)
    bub[sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0] = bub_full[sy0:sy1, sx0:sx1]
    core = ndimage.binary_erosion(bub, iterations=max(1, int(CORE_SHRINK_F * P["cap"])))
    # stroke points: for swell lookup and the fill-in timing
    pts = np.concatenate(L["dense"]) - [x0, y0]
    sw = np.concatenate(L["widths"])
    grid = np.zeros((size, size), bool)
    val = np.zeros((size, size))
    xi = np.clip(pts[:, 0].round().astype(int), 0, size - 1)
    yi = np.clip(pts[:, 1].round().astype(int), 0, size - 1)
    grid[yi, xi] = True
    val[yi, xi] = sw
    d_stroke, (iy, ix) = ndimage.distance_transform_edt(~grid, return_indices=True)
    swell = val[iy, ix]
    seeds = np.argwhere(core & rid)
    if len(seeds) == 0:
        return core & rid, np.zeros((size, size))
    cost = np.where(rid, 1.0, BLEED_GAP)
    travel, _ = MCP_Geometric(cost).find_costs([tuple(p) for p in seeds])
    frac = travel / np.maximum(BLEED_F * P["cap"] * swell, 1e-6)
    depth = ndimage.distance_transform_edt(rid)
    dmax = np.percentile(depth[rid], 97) if rid.any() else 1
    outer = rid & ~core & (frac <= 1) & (depth >= 0.6 + frac * (dmax - 0.6) * 0.95)
    inner = core & rid
    ink = inner | outer
    t = np.zeros((size, size))
    rmax = max(d_stroke[core].max() if core.any() else 1, 1)
    t[inner] = 0.5 * np.clip(d_stroke[inner] / rmax, 0, 1)
    t[outer] = 0.5 + 0.5 * np.clip(frac[outer], 0, 1)
    return ink, t


def _resize_rgba(rgba, out_px):
    return np.asarray(Image.fromarray(rgba).resize((out_px, out_px), Image.LANCZOS))


# =========================================================== 4. outputs
def window(P):
    cx, cy = P["centre"]
    h = WINDOW_F * P["cap"]
    return cx - h, cy - h, 2 * h                     # x0, y0, size (pixels)


def png_b64(arr_rgba):
    buf = io.BytesIO()
    Image.fromarray(arr_rgba).save(buf, "PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode()


def crop_rgba(mask, P, ink=(20, 20, 18), out_px=320):
    x0, y0, size = window(P)
    x0, y0, size = int(x0), int(y0), int(size)
    H, W = mask.shape
    canvas = np.zeros((size, size), bool)
    sx0, sy0 = max(x0, 0), max(y0, 0)
    sx1, sy1 = min(x0 + size, W), min(y0 + size, H)
    canvas[sy0 - y0: sy1 - y0, sx0 - x0: sx1 - x0] = mask[sy0:sy1, sx0:sx1]
    rgba = np.zeros((size, size, 4), np.uint8)
    rgba[canvas] = (*ink, 255)
    im = Image.fromarray(rgba).resize((out_px, out_px), Image.LANCZOS)
    return np.asarray(im)


def letter_payload(ch, P):
    """Everything the front end needs for one letter, in tile coordinates (0..1)."""
    L = build_letter(ch, P)
    x0, y0, size = window(P)
    norm = lambda d: ((d - [x0, y0]) / size).round(4).tolist()
    lines = [dict(points=norm(d), widths=np.round(w, 3).tolist()) for d, w in zip(L["dense"], L["widths"])]
    anchors = [dict(start=norm(np.array(a)), end=norm(np.array(b)), type=t, snap=h)
               for a, b, t, h in L["anchors"]]
    ink, t = bleed(L, P)
    n = ink.shape[0]
    rgba = np.zeros((n, n, 4), np.uint8)
    rgba[ink] = (20, 20, 18, 255)
    timing = np.zeros((n, n, 4), np.uint8)          # red channel = when this pixel inks (0..255)
    timing[..., 0] = (t * 255).astype(np.uint8)
    timing[..., 3] = np.where(ink, 255, 0)
    timing = np.asarray(Image.fromarray(timing).resize((320, 320), Image.NEAREST))
    return dict(letter=ch, lines=lines, anchors=anchors,
                bubble=png_b64(_resize_rgba(rgba, 320)), bloom=png_b64(timing))


def print_payload(P, out_w=600):
    """Scan image, cleaned ridges, and minutiae for the scanning animation."""
    ys, xs = np.nonzero(P["area"])
    pad = 20
    y0, y1 = max(ys.min() - pad, 0), ys.max() + pad
    x0, x1 = max(xs.min() - pad, 0), xs.max() + pad
    k = out_w / (x1 - x0)
    def img(a):
        im = Image.fromarray(a[y0:y1, x0:x1]).resize((out_w, int((y1 - y0) * k)), Image.LANCZOS)
        buf = io.BytesIO(); im.save(buf, "PNG", optimize=True)
        return base64.b64encode(buf.getvalue()).decode()
    gray = (np.clip(P["gray"], 0, 1) * 255).astype(np.uint8)
    rid = np.where(P["ridges"], 20, 255).astype(np.uint8)
    rid[~P["area"]] = 255
    mins = [dict(x=float(round((x - x0) / (x1 - x0), 4)), y=float(round((y - y0) / (y1 - y0), 4)), type=t)
            for x, y, t in P["minutiae"]]
    cx, cy = P["centre"]
    wx0, wy0, size = window(P)
    return dict(scan=img(gray), ridges=img(rid), minutiae=mins,
                aspect=float((y1 - y0) / (x1 - x0)),
                endings=sum(t == "end" for *_, t in P["minutiae"]),
                splits=sum(t == "split" for *_, t in P["minutiae"]),
                core=dict(x=float(round((cx - x0) / (x1 - x0), 4)), y=float(round((cy - y0) / (y1 - y0), 4))),
                letterbox=dict(x=float(round((wx0 - x0) / (x1 - x0), 4)), y=float(round((wy0 - y0) / (y1 - y0), 4)),
                               w=float(round(size / (x1 - x0), 4)), h=float(round(size / (y1 - y0), 4))))
