"""Draw the README's overview: two text files in, phoeniks, a text file with n and alpha out.

    python docs/figures/make_readme_figure.py

Writes docs/assets/readme_overview.svg and, through rsvg-convert (Homebrew librsvg), the PNG
the README shows, at twice its size for sharp screens. The traces and the curves are the COC
example and its result, computed here. One picture on its own light card, so it reads on
GitHub's light and dark theme and on PyPI alike.
"""

import subprocess
from pathlib import Path

import numpy as np

import phoeniks

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "src" / "phoeniks" / "gui" / "sample_data" / "coc"
LOGO = ROOT / "src" / "phoeniks" / "gui" / "static" / "logo.svg"
OUT = ROOT / "docs" / "assets" / "readme_overview"

# The GUI's light theme (static/style.css)
BG, PANEL, INK, MUTED, LINE, ACCENT = "#fbfbfa", "#ffffff", "#1b1b1a", "#6b6b66", "#dcdcd6", "#2f5d8c"
# Reference and sample in matplotlib's first two colours, as most THz plots draw them
REF, SAM = "#1f77b4", "#ff7f0e"
# What phoeniks makes, in the dark red of the logo's crest
OUTPUT = "#9c1f1f"
SANS = "Helvetica, Arial, sans-serif"
MONO = "Menlo, Consolas, monospace"
W, H = 1200, 380


def polyline(x, y, box, colour, width=2.0, yrange=None):
    """x, y scaled into box = (left, top, width, height), y up, over yrange or y's own span."""
    left, top, bw, bh = box
    lo, hi = yrange if yrange else (y.min(), y.max())
    xs = left + (x - x.min()) / (x.max() - x.min()) * bw
    ys = top + bh - (y - lo) / (hi - lo) * bh
    points = " ".join(f"{a:.1f},{b:.1f}" for a, b in zip(xs, ys, strict=True))
    return (f'<polyline points="{points}" fill="none" stroke="{colour}" stroke-width="{width}" '
            'stroke-linejoin="round" stroke-linecap="round"/>')


def document(x, y, w, h, name, rows):
    """A text file: a page with a folded corner, a few lines of columns in it, its name below."""
    fold = 22
    page = (f'<path d="M{x},{y} h{w - fold} l{fold},{fold} v{h - fold} h{-w} z" fill="{PANEL}" '
            f'stroke="{INK}" stroke-width="2" stroke-linejoin="round"/>'
            f'<path d="M{x + w - fold},{y} v{fold} h{fold}" fill="none" stroke="{INK}" '
            'stroke-width="2" stroke-linejoin="round"/>')
    lines = "".join(
        f'<text x="{x + 12}" y="{y + 38 + 21 * i}" font-family="{MONO}" font-size="12.5" '
        f'fill="{INK if i == 0 or row.startswith(("#", "f,")) else MUTED}">{row}</text>'
        for i, row in enumerate(rows))
    label = (f'<text x="{x + w / 2}" y="{y + h + 26}" text-anchor="middle" font-family="{SANS}" '
             f'font-size="17" fill="{INK}">{name}</text>')
    return page + lines + label


def small_file(x, y, colour):
    """A small page with a folded corner, for a file shown, not read."""
    w, h, fold = 30, 38, 9
    return (f'<path d="M{x},{y} h{w - fold} l{fold},{fold} v{h - fold} h{-w} z" fill="{PANEL}" '
            f'stroke="{colour}" stroke-width="2" stroke-linejoin="round"/>'
            f'<path d="M{x + w - fold},{y} v{fold} h{fold}" fill="none" stroke="{colour}" '
            'stroke-width="2" stroke-linejoin="round"/>')


def archive(x, y, w, h, name):
    """A zip: a rounded frame around what it holds, its name below."""
    frame = (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="none" '
             f'stroke="{MUTED}" stroke-width="2"/>')
    label = (f'<text x="{x + w / 2}" y="{y + h + 26}" text-anchor="middle" font-family="{SANS}" '
             f'font-size="17" fill="{INK}">{name}</text>')
    return frame + label


def arrow(x1, y1, x2, y2):
    """A straight arrow from (x1, y1) to (x2, y2), its head at the end."""
    import math
    angle = math.atan2(y2 - y1, x2 - x1)
    back = (x2 - 12 * math.cos(angle), y2 - 12 * math.sin(angle))
    left = (back[0] + 7 * math.sin(angle), back[1] - 7 * math.cos(angle))
    right = (back[0] - 7 * math.sin(angle), back[1] + 7 * math.cos(angle))
    return (f'<line x1="{x1}" y1="{y1}" x2="{back[0]:.1f}" y2="{back[1]:.1f}" stroke="{MUTED}" '
            f'stroke-width="3" stroke-linecap="round"/>'
            f'<path d="M{x2},{y2} L{left[0]:.1f},{left[1]:.1f} L{right[0]:.1f},{right[1]:.1f} z" '
            f'fill="{MUTED}"/>')


def axes(box, title, xlabel=None, xticks=()):
    """An L of axis lines with the quantity's name above, frequency below."""
    left, top, bw, bh = box
    parts = [f'<path d="M{left},{top} V{top + bh} H{left + bw}" fill="none" stroke="{MUTED}" '
             'stroke-width="1.5"/>',
             f'<text x="{left}" y="{top - 10}" font-family="{SANS}" font-size="16" '
             f'fill="{INK}">{title}</text>']
    for tx, label in xticks:
        parts.append(f'<text x="{tx}" y="{top + bh + 20}" text-anchor="middle" font-family="{SANS}" '
                     f'font-size="13" fill="{MUTED}">{label}</text>')
    if xlabel:
        parts.append(f'<text x="{left + bw / 2}" y="{top + bh + 22}" text-anchor="middle" '
                     f'font-family="{SANS}" font-size="14" fill="{MUTED}">{xlabel}</text>')
    return "".join(parts)


def main() -> None:
    ref = phoeniks.read(EXAMPLE / "reference.csv").trace()
    sam = phoeniks.read(EXAMPLE / "sample.csv").trace()
    result = phoeniks.extract(ref, sam, thickness=1.5177e-3, material="COC")

    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
           f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="18" fill="{BG}" stroke="{LINE}" '
           'stroke-width="2"/>']

    # In: two text files, each with its trace beside it
    peak = ref[0][np.argmax(np.abs(ref[1]))]
    def near(tr):
        return tr[1][(tr[0] > peak - 4e-12) & (tr[0] < peak + 22e-12)]
    span = (min(near(ref).min(), near(sam).min()), max(near(ref).max(), near(sam).max()))
    for i, (name, (t, a), colour) in enumerate((("reference.csv", ref, REF),
                                                 ("sample.csv", sam, SAM))):
        top = 30 + 170 * i
        k0 = int(np.argmax(np.abs(a)))
        first = [f"{t[k] * 1e12:.2f}, {a[k] / np.max(np.abs(ref[1])):.3f}" for k in (k0 - 3, k0 - 2)]
        svg.append(document(40, top, 180, 122, name, ["time (ps), amplitude", *first, "..."]))
        keep = (t > peak - 4e-12) & (t < peak + 22e-12)
        # One amplitude range for both, so the sample shows smaller and later than the reference
        svg.append(polyline(t[keep], a[keep], (240, top + 12, 160, 98), colour, 2.2, span))

    svg.append(arrow(418, 95, 505, 150))
    svg.append(arrow(418, 265, 505, 210))

    # phoeniks, its logo drawn inline so it stays sharp at every size
    logo = LOGO.read_text(encoding="utf-8")
    inner = logo[logo.index(">") + 1:logo.rindex("</svg>")]
    svg.append(f'<svg x="520" y="80" width="150" height="150" viewBox="0 0 256 256">{inner}</svg>')
    svg.append(f'<text x="595" y="267" text-anchor="middle" font-family="{SANS}" font-size="30" '
               f'font-weight="600" fill="{INK}">phoeniks</text>')

    svg.append(arrow(690, H / 2 - 6, 762, H / 2 - 6))

    # Out: the result file and its two quantities per frequency
    f, n, alpha = result.frequency, result.n, result.alpha
    band = np.isfinite(n) & np.isfinite(alpha) & (f >= 0.45e12) & (f <= 2.0e12)
    picks = [int(np.argmin(np.abs(f - v))) for v in (0.5e12, 1.0e12)]
    rows = ["# thickness = 1.5 mm", "f, n, alpha",
            *(f"{f[k] / 1e12:.2f}, {n[k]:.3f}, {alpha[k]:.2f}" for k in picks), "..."]
    # The result file and, beside it, both measurements, in the session zip
    svg.append(archive(772, 52, 218, 250, "session.zip"))
    svg.append(document(790, 68, 180, 144, "result.csv", rows))
    for k, colour in enumerate((REF, SAM)):
        svg.append(small_file(847 + 42 * k, 250, colour))
    fb = f[band] / 1e12
    # n almost constant, so a range of 0.1 around its mean shows it as the flat line it is
    n_mid = float(np.nanmean(n[band]))
    a_top = float(np.nanmax(alpha[band])) * 1.15
    for top, y, title, yr in ((45, n[band], "Refractive index", (n_mid - 0.05, n_mid + 0.05)),
                              (210, alpha[band], "Absorption coefficient", (0.0, a_top))):
        box = (1000, top, 170, 95)
        svg.append(polyline(fb, y, box, OUTPUT, 2.4, yr))
        svg.append(axes(box, title, "Frequency (THz)" if top == 210 else None))
    svg.append("</svg>")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.with_suffix(".svg").write_text("\n".join(svg), encoding="utf-8")
    subprocess.run(["rsvg-convert", "--zoom", "2", "-o", str(OUT.with_suffix(".png")),
                    str(OUT.with_suffix(".svg"))], check=True)
    print("written:", OUT.with_suffix(".svg").relative_to(ROOT), OUT.with_suffix(".png").relative_to(ROOT))


if __name__ == "__main__":
    main()
