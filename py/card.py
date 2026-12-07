"""The fingerprint record card: a 4 x 6 in index card, landscape (PNG preview, PDF card, PDF letter sheet)."""
import base64
import io
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from PIL import Image

import engine

INK = "#141412"
MONO = "DejaVu Sans Mono"
SANS = "DejaVu Sans"
CARD_W, CARD_H = 6.0, 4.0          # inches (standard 4 x 6 index card / photo size)
M = 0.14                           # margin, inches
LW = 0.6                           # rule weight, points


# ------------------------------------------------------------------ letters
def _bubble_img(L):
    im = Image.open(io.BytesIO(base64.b64decode(L["bubble"]))).convert("RGBA")
    return 1 - np.asarray(im)[..., 3].astype(float) / 255      # 0 = ink, 1 = paper


def _segments(L, dx=0.0):
    segs, widths = [], []
    for s in L["lines"]:
        p = np.array(s["points"]); w = np.array(s["widths"])
        p[:, 0] += dx
        segs.extend(np.stack([p[:-1], p[1:]], 1)); widths.extend(w[:-1])
    return segs, np.array(widths)


def _y_range(letters, style):
    """Vertical crop shared by every letter on the card, so nothing is cut off and baselines line up."""
    if style == "line":
        ys = np.concatenate([np.array(s["points"])[:, 1] for L in letters.values() for s in L["lines"]])
        lo, hi = ys.min(), ys.max()
    else:
        rows = [np.nonzero((_bubble_img(L) < 0.5).any(1))[0] for L in letters.values()]
        n = _bubble_img(next(iter(letters.values()))).shape[0]
        lo = min(r.min() for r in rows if len(r)) / n
        hi = max(r.max() for r in rows if len(r)) / n
    pad = 0.03
    return lo - pad, hi + pad


def _ink_box(L, style):
    """Bounding box of the letter's ink in tile coordinates: (x0, x1, y0, y1)."""
    if style == "line":
        p = np.concatenate([np.array(s["points"]) for s in L["lines"]])
        return p[:, 0].min(), p[:, 0].max(), p[:, 1].min(), p[:, 1].max()
    ink = _bubble_img(L) < 0.5
    n = ink.shape[0]
    rows, cols = np.nonzero(ink.any(1))[0], np.nonzero(ink.any(0))[0]
    if not len(rows):
        return 0.4, 0.6, 0.4, 0.6
    return cols.min() / n, (cols.max() + 1) / n, rows.min() / n, (rows.max() + 1) / n


def _draw_letter(ax, L, style, lw, yr):
    """Every letter at the same scale (set by yr), centred in its box by its own ink."""
    if style == "line":
        segs, w = _segments(L)
        ax.add_collection(LineCollection(segs, colors=INK, linewidths=lw * w, capstyle="round"))
    else:
        ax.imshow(_bubble_img(L), cmap="gray", vmin=0, vmax=1, extent=(0, 1, 1, 0),
                  interpolation="antialiased")
    h = yr[1] - yr[0]
    x0, x1, y0, y1 = _ink_box(L, style)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    ax.set_xlim(cx - h / 2, cx + h / 2); ax.set_ylim(cy + h / 2, cy - h / 2); ax.axis("off")


def _x_extent(L, style):
    if style == "line":
        xs = np.concatenate([np.array(s["points"])[:, 0] for s in L["lines"]])
        return xs.min() - 0.02, xs.max() + 0.02
    cols = np.nonzero((_bubble_img(L) < 0.5).any(0))[0]
    n = _bubble_img(L).shape[1]
    return (cols.min() / n, (cols.max() + 1) / n) if len(cols) else (0.4, 0.6)


def _set_word(ax, letters, word, style, lw, yr, box_aspect):
    """Write the name. Bold letters are joined into ONE image first: separate images side by side
    show hairline seams when PDF viewers and printers smooth their edges."""
    h = yr[1] - yr[0]
    if style == "line":
        x = 0.0
        for ch in word.upper():
            if ch == " ":
                x += 0.16
                continue
            if ch not in letters:
                continue
            a, b = _x_extent(letters[ch], style)
            segs, w = _segments(letters[ch], dx=x - a)
            ax.add_collection(LineCollection(segs, colors=INK, linewidths=lw * w, capstyle="round"))
            x += (b - a) + 0.025
        total = x
    else:
        n = _bubble_img(next(iter(letters.values()))).shape[0]
        r0, r1 = int(max(yr[0], 0) * n), int(min(yr[1], 1) * n)
        parts = []
        gap = np.ones((r1 - r0, int(0.025 * n)))
        for ch in word.upper():
            if ch == " ":
                parts.append(np.ones((r1 - r0, int(0.16 * n))))
                continue
            if ch not in letters:
                continue
            a, b = _x_extent(letters[ch], style)
            parts.append(_bubble_img(letters[ch])[r0:r1, int(a * n):int(np.ceil(b * n))])
            parts.append(gap)
        strip = np.hstack(parts) if parts else np.ones((r1 - r0, 10))
        total = strip.shape[1] / n
        ax.imshow(strip, cmap="gray", vmin=0, vmax=1, extent=(0, total, r1 / n, r0 / n),
                  interpolation="antialiased")
    width = max(total, h * box_aspect)          # centre the name in its box, never stretch it
    cx = total / 2
    ax.set_xlim(cx - width / 2, cx + width / 2); ax.set_ylim(yr[1], yr[0])
    ax.set_aspect("equal"); ax.axis("off")


# ------------------------------------------------------------------ card layout
def _draw_card(fig, ox, oy, P, letters, info, style):
    """Draw one card on fig with its lower-left corner at (ox, oy) inches."""
    FW, FH = fig.get_size_inches()

    def axes(x, y, w, h):                       # card inches -> figure axes
        return fig.add_axes([(ox + x) / FW, (oy + y) / FH, w / FW, h / FH])

    def box(x, y, w, h, label=None, value=None, vsize=7):
        ax = axes(x, y, w, h)
        ax.set_xticks([]); ax.set_yticks([]); ax.set_facecolor("none")
        for s in ax.spines.values():
            s.set_linewidth(LW)
        if label:
            ax.text(0.035 / w, 1 - 0.03 / h, label, transform=ax.transAxes,
                    va="top", fontsize=4.2, family=SANS)
        if value:
            ax.text(0.06 / w, 0.05 / h, value, transform=ax.transAxes, va="bottom",
                    fontsize=vsize, family=MONO)
        return ax

    first = (info.get("first") or "").upper()[:16]
    last = (info.get("last") or "").upper()[:16]
    W = CARD_W - 2 * M
    top = CARD_H - M

    # header: the two rows are divided independently (like the original card), with the
    # second row in four equal columns and the first row's lines kept well clear of them
    scan_w, gap = 0.9, 0.07
    hw = W - scan_w - gap
    row1 = [1.3, 1.3, 1.25]
    row1.append(hw - sum(row1))
    x1 = M + np.concatenate([[0], np.cumsum(row1)])
    h1, strip, h2 = 0.37, 0.1, 0.27            # compact header: more room for the letters
    y1, y2 = top - h1, top - h1 - h2

    ax = box(x1[0], y1, row1[0], h1)
    ax.text(0.07, 0.48, "SPECIMEN", transform=ax.transAxes, fontsize=11, weight="bold", family=SANS)
    ax.text(0.07, 0.12, "FINGERPRINT TYPE · 4.053", transform=ax.transAxes, fontsize=4.2, family=SANS)
    ax = box(x1[1], top - strip, x1[4] - x1[1], strip)
    ax.text(0.5, 0.5, "TYPE OR PRINT ALL INFORMATION IN YOUR OWN LETTERS", transform=ax.transAxes,
            ha="center", va="center", fontsize=4.4, weight="bold", family=SANS)
    for i, (lab, val) in enumerate([("LAST NAME", last), ("FIRST NAME", first),
                                    ("FINGER", (info.get("finger") or "").upper()[:9])]):
        box(x1[i + 1], y1, row1[i + 1], h1 - strip, lab, val)

    ends = sum(t == "end" for *_, t in P["minutiae"])
    splits = sum(t == "split" for *_, t in P["minutiae"])
    q = hw / 4
    for i, (lab, val) in enumerate([("RIDGE ENDINGS", str(ends)), ("RIDGE SPLITS", str(splits)),
                                    ("STYLE", "BOLD" if style == "bubble" else "LIGHT"),
                                    ("DATE", info.get("date") or "")]):
        box(M + i * q, y2, q, h2, lab, val)

    sx = M + W - scan_w
    ax = box(sx, y2, scan_w, h1 + h2, "SCAN")
    rid = np.where(P["area"], ~P["ridges"], True)
    ys_, xs_ = np.nonzero(P["area"])
    crop = rid[ys_.min():ys_.max(), xs_.min():xs_.max()]
    sh = h1 + h2 - 0.14
    sw = sh * crop.shape[1] / crop.shape[0]
    im = axes(sx + (scan_w - sw) / 2, y2 + 0.04, sw, sh)
    im.imshow(crop, cmap="gray", interpolation="antialiased", aspect="auto")
    im.axis("off")

    # letters: 5 columns x 6 equal rows; the last row is Z and the signature
    ncol, nrow = 5, 6
    gy = y2 - gap
    chh = (gy - M) / nrow
    cw = W / ncol
    yr = _y_range(letters, style)
    lw = 1.0 if style == "line" else 1.0
    side = chh - 0.03
    for k, ch in enumerate(engine.ALPHABET):
        r, c = divmod(k, ncol)
        cx, cy = M + c * cw, gy - (r + 1) * chh
        ax = box(cx, cy, cw, chh)
        ax.text(0.03, 0.06, f"{k + 1}. {ch}", transform=ax.transAxes, fontsize=4, family=SANS,
                va="bottom")
        inner = axes(cx + (cw - side) / 2, cy + 0.015, side, side)
        _draw_letter(inner, letters[ch], style, lw, yr)

    cy = M
    ax = box(M + cw, cy, W - cw, chh)
    ax.text(0.007, 0.06, "SIGNATURE OF PERSON FINGERPRINTED", transform=ax.transAxes, fontsize=4,
            family=SANS, va="bottom")
    label_h = 0.1                               # the name sits above its label, centred in the box
    ih = chh - label_h - 0.02
    iw = W - cw - 0.2
    ins = axes(M + cw + 0.1, cy + label_h, iw, ih)
    _set_word(ins, letters, f"{first} {last}".strip() or "SPECIMEN", style, 0.9, yr, iw / ih)


def _figure(w, h):
    return plt.figure(figsize=(w, h), facecolor="white")


def render(P, letters, info, dpi=300):
    """PNG of one card (for the screen and for download)."""
    style = "line" if info.get("style") == "line" else "bubble"
    fig = _figure(CARD_W, CARD_H)
    _draw_card(fig, 0, 0, P, letters, info, style)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=dpi, facecolor="white")
    plt.close(fig)
    return buf.getvalue()


def render_pdf(P, letters, info):
    """One card on a 4 x 6 in landscape page: print at 'actual size' on index cards."""
    style = "line" if info.get("style") == "line" else "bubble"
    fig = _figure(CARD_W, CARD_H)
    _draw_card(fig, 0, 0, P, letters, info, style)
    buf = io.BytesIO()
    fig.savefig(buf, format="pdf", dpi=600, facecolor="white")
    plt.close(fig)
    return buf.getvalue()


def _crop_marks(fig, x, y, w, h, FW, FH, L=0.18, g=0.06):
    for cx in (x, x + w):
        for cy in (y, y + h):
            dy = -1 if cy == y else 1
            dx = -1 if cx == x else 1
            fig.add_artist(plt.Line2D([cx / FW] * 2, [(cy + dy * g) / FH, (cy + dy * (g + L)) / FH],
                                      color="black", lw=0.4))
            fig.add_artist(plt.Line2D([(cx + dx * g) / FW, (cx + dx * (g + L)) / FW], [cy / FH] * 2,
                                      color="black", lw=0.4))


def render_sheet(P, letters, info):
    """US Letter page with the Bold and the Light card, and crop marks to cut them out."""
    FW, FH = 8.5, 11.0
    fig = _figure(FW, FH)
    x = (FW - CARD_W) / 2
    ys = [FH / 2 + 0.3, FH / 2 - 0.3 - CARD_H]
    for y, style in zip(ys, ["bubble", "line"]):
        _draw_card(fig, x, y, P, letters, info, style)
        _crop_marks(fig, x, y, CARD_W, CARD_H, FW, FH)
    fig.text(0.5, 0.04, "Print at 100% / actual size on cardstock, then cut along the crop marks (4 × 6 in cards).",
             ha="center", fontsize=7, family=SANS, color="#777")
    buf = io.BytesIO()
    fig.savefig(buf, format="pdf", dpi=600, facecolor="white")
    plt.close(fig)
    return buf.getvalue()
