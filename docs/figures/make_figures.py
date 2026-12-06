"""Figures for the manual, written as SVG into docs/assets/figures.

Run from the repository root:

    python docs/figures/make_figures.py

The measured examples use the COC sample that ships with the GUI (webapp/sample_data/coc),
the rest are synthetic.
"""
import logging
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Rectangle
from scipy.constants import c
from scipy.optimize import curve_fit
from scipy.signal import correlate, hilbert

import phoeniks as ph
from phoeniks.config import ExtractionConfig
from phoeniks.thickness.quasi_space import extract_thickness_quasi_space
from phoeniks.utils.signal import find_time_delay, measure_pulse_width

logging.disable(logging.CRITICAL)

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "assets" / "figures"
SAMPLE = ROOT / "webapp" / "sample_data" / "coc"
COC_D = 1.519e-3  # thickness quasi-space and the local algorithms agree on

# The manual's own grounds and the GUI's colors, one set per theme. The manual shows the light
# figure in its light theme and the dark one in its dark theme.
THEMES = {
    "light": {"bg": "#fbfbfa", "ink": "#222222", "muted": "#777777", "accent": "#1f6fb2",
              "second": "#c8553d", "shade": "#e6eef7"},
    "dark": {"bg": "#17181a", "ink": "#e8e8e5", "muted": "#9a9a94", "accent": "#7fb0e0",
             "second": "#e08585", "shade": "#2a3340"},
}
INK = MUTED = ACCENT = SECOND = SHADE = ""
SUFFIX = ""


def use_theme(name):
    """Set the colors every figure function reads, and matplotlib's defaults to match."""
    global INK, MUTED, ACCENT, SECOND, SHADE, SUFFIX
    colors = THEMES[name]
    INK, MUTED, ACCENT = colors["ink"], colors["muted"], colors["accent"]
    SECOND, SHADE = colors["second"], colors["shade"]
    SUFFIX = "" if name == "light" else "_dark"
    plt.rcParams.update({
        "font.family": "sans-serif", "font.size": 9, "axes.edgecolor": MUTED,
        "axes.labelcolor": INK, "xtick.color": MUTED, "ytick.color": MUTED, "text.color": INK,
        "axes.spines.top": False, "axes.spines.right": False, "svg.fonttype": "path",
        "figure.facecolor": colors["bg"], "axes.facecolor": colors["bg"],
        "savefig.facecolor": colors["bg"], "legend.labelcolor": INK, "lines.linewidth": 1.2,
        "svg.hashsalt": "phoeniks",
    })


def save(fig, name):
    # No date and fixed element ids, so an unchanged figure regenerates byte for byte
    fig.savefig(OUT / f"{name}{SUFFIX}.svg", bbox_inches="tight", pad_inches=0.08,
                metadata={"Date": None})
    plt.close(fig)


def load_coc():
    ref = np.loadtxt(SAMPLE / "reference.csv", comments="#", delimiter=",")
    sam = np.loadtxt(SAMPLE / "sample.csv", comments="#", delimiter=",")
    data = ph.load((ref[:, 0], ref[:, 1]), (sam[:, 0], sam[:, 1]))
    return ph.analyze_echoes(ph.interpolate(ph.cut_time(data)))


def pulse_envelope(data):
    """How the pulse width is measured: the field, its envelope and squared envelope, and the
    autocorrelation of the squared envelope, whose full width at half maximum is the width."""
    time = data.interpolated.time
    ref = data.interpolated.ref_time_signal
    envelope = np.abs(hilbert(ref))
    peak = np.argmax(envelope)
    t = (time - time[peak]) * 1e12
    view = (t > -3) & (t < 5)
    scale = envelope[peak]
    squared = (envelope / scale) ** 2
    auto = correlate(squared, squared, mode="full")
    auto /= auto.max()
    lag = (np.arange(len(auto)) - len(auto) // 2) * (time[1] - time[0]) * 1e12
    width = measure_pulse_width(time, ref) * 1e12
    fig, (top, middle, bottom) = plt.subplots(3, 1, figsize=(6.0, 5.2))
    top.plot(t[view], ref[view] / scale, color=ACCENT)
    top.axhline(0, color=MUTED, lw=0.5)
    top.set_ylabel("Field (norm.)")
    top.set_xlabel("Time from the peak (ps)")
    middle.plot(t[view], envelope[view] / scale, color=SECOND, label="Envelope |E(t)|")
    middle.plot(t[view], squared[view], color=INK, lw=0.9, label="Squared envelope |E(t)|²")
    middle.set_ylabel("Envelope (norm.)")
    middle.set_xlabel("Time from the peak (ps)")
    middle.legend(frameon=False, loc="upper right")
    keep = np.abs(lag) < 4
    bottom.plot(lag[keep], auto[keep], color=ACCENT)
    bottom.annotate("", xy=(-width / 2, 0.5), xytext=(width / 2, 0.5),
                    arrowprops={"arrowstyle": "<->", "color": INK, "lw": 0.8})
    bottom.text(width / 2 + 0.15, 0.5, f"pulse width {width:.2f} ps", va="center", color=INK)
    bottom.set_ylabel("Autocorrelation")
    bottom.set_xlabel("Lag (ps)")
    fig.tight_layout()
    save(fig, "pulse_envelope")


def pulse_step(data, n_min=1.3, n_max=8.0):
    """The main pulse step's plot on the COC sample: extent, delayed reference, echo band."""
    debug = data.echoes.debug
    time = data.interpolated.time
    ref = data.interpolated.ref_time_signal
    sam = data.interpolated.sam_time_signal
    delay = find_time_delay(time, ref, sam)[0]
    t0 = debug.sam_peak_time
    t = (time - t0) * 1e12
    t_ref = t + delay * 1e12
    view = (t > -5) & (t < 26)
    view_ref = (t_ref > -5) & (t_ref < 26)
    scale = np.abs(hilbert(sam)).max()
    mask = debug.main_pulse_mask
    extent = (t[mask][0], t[mask][-1])
    band = (2 * n_max / (n_max - 1) * delay * 1e12, 2 * n_min / (n_min - 1) * delay * 1e12)
    fig, (top, bottom) = plt.subplots(2, 1, figsize=(6.4, 4.0), sharex=True)
    top.plot(t_ref[view_ref], ref[view_ref] / scale, color=MUTED, lw=0.9,
             label="Reference, moved by the delay")
    top.plot(t[view], sam[view] / scale, color=ACCENT, label="Sample")
    top.set_ylabel("Field (norm.)")
    bottom.semilogy(t_ref[view_ref], np.abs(hilbert(ref))[view_ref] / scale, color=MUTED, lw=0.9)
    bottom.semilogy(t[view], np.abs(hilbert(sam))[view] / scale, color=ACCENT)
    bottom.set_ylim(1e-4, 3)
    bottom.set_ylabel("Envelope (norm.)")
    bottom.set_xlabel("Time from the sample peak (ps)")
    echo = (data.echoes.echo_times[0] - t0) * 1e12 if data.echoes.n_echoes else None
    for ax in (top, bottom):
        ax.axvspan(*extent, color=SHADE, zorder=0)
        ax.axvspan(*band, fill=False, ec=MUTED, ls="--", lw=0.8, zorder=0)
        if echo is not None:
            ax.axvline(echo, color=SECOND, lw=1.0)
    top.text(np.mean(extent), 1.15, "main pulse range", ha="center", color=MUTED, fontsize=8)
    top.text(np.mean(band), 1.15, f"first echo for n from {n_max} to {n_min}", ha="center",
             color=MUTED, fontsize=8)
    if echo is not None:
        top.text(echo + 0.3, -0.6, "found echo", color=SECOND, fontsize=8)
    top.set_ylim(top.get_ylim()[0], 1.35)
    bottom.legend(*top.get_legend_handles_labels(), frameon=False, loc="lower left", fontsize=8)
    save(fig, "pulse_step")


def echo_search(data):
    """The echo step's three panes on the COC sample."""
    debug = data.echoes.debug
    time = data.interpolated.time
    t0 = debug.sam_peak_time
    t = (time - t0) * 1e12
    view = (t > -8) & (t < 40)
    residual_env = np.abs(hilbert(np.nan_to_num(debug.residual)))
    residual_env[debug.main_pulse_mask] = np.nan
    fig, axes = plt.subplots(3, 1, figsize=(6.0, 5.0), sharex=True)
    axes[0].semilogy(t[view], residual_env[view], color=SECOND)
    axes[0].axhline(debug.noise_floor, color=MUTED, ls=":", lw=0.8)
    axes[0].text(0.01, 0.04, "dotted: noise floor", color=MUTED, transform=axes[0].transAxes)
    axes[0].set_ylabel("Residual |E|")
    sam = data.interpolated.sam_time_signal
    axes[1].plot(t[view], sam[view], color=ACCENT)
    for k, echo in enumerate(data.echoes.echo_times, start=1):
        x = (echo - t0) * 1e12
        for ax in axes[:2]:
            ax.axvline(x, color=INK, lw=0.6, ls="--")
        axes[1].text(x + 0.4, 0.8 * sam[view].max(), str(k), color=INK)
    mask = debug.main_pulse_mask
    axes[1].axvspan(t[mask][0], t[mask][-1], color=SHADE, zorder=0)
    axes[1].set_ylabel("Sample")
    axes[2].plot(t[view], data.interpolated.ref_time_signal[view], color=MUTED)
    axes[2].set_ylabel("Reference")
    axes[2].set_xlabel("Time from the sample peak (ps)")
    save(fig, "echo_search")


def quasi_space(data):
    """The quasi-space spectrum with its search range and the detected peak."""
    prepared = ph.calculate_fft(ph.window(data))
    debug = extract_thickness_quasi_space(prepared).thickness.debug
    q = debug.quasi_time * 1e12
    fig, ax = plt.subplots(figsize=(6.0, 2.6))
    ax.axvspan(debug.search[0] * 1e12, debug.search[1] * 1e12, color=SHADE, zorder=0,
               label="Search range from n_min and n_max")
    ax.plot(q, debug.spectrum / debug.spectrum.max(), color=ACCENT)
    if debug.peak is not None:
        ax.axvline(debug.peak * 1e12, color=SECOND, lw=0.9,
                   label=f"Fabry-Pérot peak, {debug.peak * 1e12:.1f} ps")
    ax.set_xlabel("Quasi-time (ps)")
    ax.set_ylabel("Quasi-space (norm.)")
    ax.legend(frameon=False, loc="upper left", bbox_to_anchor=(0.62, 1.0))
    save(fig, "quasi_space")


def thickness_fringes():
    """|H| of a lossless slab, n = 1.5, at 1 mm and 100 um: thinner means wider fringes."""
    f = np.linspace(0.05e12, 4e12, 4000)
    n = 1.5
    r = (n - 1) / (n + 1)
    t_in_out = 4 * n / (n + 1) ** 2
    fig, axes = plt.subplots(1, 2, figsize=(6.4, 2.4), sharey=True)
    for ax, d, label in zip(axes, (1e-3, 100e-6), ("1 mm", "100 µm"), strict=True):
        phase = 2 * np.pi * f * n * d / c
        H = t_in_out * np.exp(-1j * (phase - 2 * np.pi * f * d / c)) / (1 - r**2 * np.exp(-2j * phase))
        ax.plot(f / 1e12, np.abs(H), color=ACCENT)
        ax.set_title(f"d = {label}, fringe period {c / (2 * n * d) / 1e12:.2f} THz",
                     fontsize=9, color=INK)
        ax.set_xlabel("Frequency (THz)")
    axes[0].set_ylabel("|H(f)|")
    save(fig, "thickness_fringes")


def oe_fit():
    """n at a wrong and at the right thickness, each with its offset-exponential fit."""
    raw_ref = np.loadtxt(SAMPLE / "reference.csv", comments="#", delimiter=",")
    raw_sam = np.loadtxt(SAMPLE / "sample.csv", comments="#", delimiter=",")
    model = lambda f, a, b, c0: a * np.exp(b * f) + c0  # noqa: E731
    fig, axes = plt.subplots(1, 2, figsize=(6.4, 2.8))
    for ax, d, title in zip(axes, (1.10 * COC_D, COC_D), ("10 % too thick", "right thickness"), strict=True):
        out = ph.extract((raw_ref[:, 0], raw_ref[:, 1]), (raw_sam[:, 0], raw_sam[:, 1]),
                         thickness=d, config=ExtractionConfig())
        f = out.windowed.frequency
        keep = np.isfinite(out.optimized.n) & (f >= 0.3e12) & (f <= 2.0e12)
        fx, nx = f[keep] / 1e12, out.optimized.n[keep]
        p, _ = curve_fit(model, fx, nx, p0=(0.01, 0.5, nx.mean()), maxfev=20000)
        rms = np.sqrt(np.mean((nx - model(fx, *p)) ** 2))
        ax.plot(fx, nx, color=ACCENT, label="Extracted n")
        ax.plot(fx, model(fx, *p), color=SECOND, label="Offset-exponential fit")
        ax.set_title(f"{title}, rms misfit {rms:.1e}", fontsize=9, color=INK)
        ax.set_xlabel("Frequency (THz)")
        mid = model(fx, *p).mean()
        ax.set_ylim(mid - 0.008, mid + 0.008)
    axes[0].set_ylabel("n")
    axes[1].legend(frameon=False, loc="upper right")
    save(fig, "oe_fit")


def _stack(ax, widths, labels, height):
    x = 0.0
    edges = [0.0]
    for w, label in zip(widths, labels, strict=True):
        if label:
            ax.add_patch(Rectangle((x, 0), w, height, color=SHADE, zorder=0))
            ax.text(x + w / 2, height + 0.15, label, ha="center", color=INK)
        x += w
        edges.append(x)
    for e in edges[1:-1]:
        ax.plot([e, e], [0, height], color=MUTED, lw=0.8)
    return edges


def _ray(ax, xs, height, color):
    """A ray as a zigzag: x is the position in the stack, each segment one more step down."""
    ys = np.linspace(height - 0.3, 0.3, len(xs))
    ax.plot(xs, ys, color=color, lw=1.3)
    ax.annotate("", xy=(xs[-1], ys[-1]), xytext=(xs[-2], ys[-2]),
                arrowprops={"arrowstyle": "-|>", "color": color, "lw": 1.3})


def path_examples():
    """The direct path and a path with the echoes (1,1) and (3,3) through a three-layer stack."""
    widths = (0.8, 1.6, 1.6, 1.6, 0.8)
    labels = ("", "layer 1", "layer 2", "layer 3", "")
    fig, axes = plt.subplots(1, 2, figsize=(6.6, 2.6))
    for ax in axes:
        ax.set_axis_off()
        ax.set_xlim(0, sum(widths))
    h = 2.0
    e = _stack(axes[0], widths, labels, h)
    _ray(axes[0], [0.2, e[1], e[2], e[3], e[4], e[5] - 0.2], h, ACCENT)
    axes[0].set_title("Level 0: the direct path", fontsize=9, color=INK)
    h = 3.2
    e = _stack(axes[1], widths, labels, h)
    xs = [0.2, e[1], e[2], e[1], e[2], e[3], e[4], e[3], e[4], e[5] - 0.2]
    _ray(axes[1], xs, h, SECOND)
    axes[1].set_title("Level 2: echoes (1,1) and (3,3)", fontsize=9, color=INK)
    for ax in axes:
        ax.text(0.4, -0.25, "ambient", ha="center", color=MUTED, fontsize=8)
        ax.text(sum(widths) - 0.4, -0.25, "ambient", ha="center", color=MUTED, fontsize=8)
        ax.set_ylim(-0.4, ax.get_ylim()[1] + 0.3)
    save(fig, "path_examples")


def _box(ax, xy, text, color):
    ax.add_patch(FancyBboxPatch((xy[0] - 0.9, xy[1] - 0.25), 1.8, 0.5,
                                boxstyle="round,pad=0.05", fc=plt.rcParams["axes.facecolor"], ec=color, lw=1.1))
    ax.text(*xy, text, ha="center", va="center", color=INK, fontsize=8.5)


def _arrow(ax, a, b, label=None):
    ax.add_patch(FancyArrowPatch((a[0], a[1] - 0.3), (b[0], b[1] + 0.3), arrowstyle="-|>",
                                 mutation_scale=9, color=MUTED, lw=0.9))
    if label:
        # Each label sits on the outer side of its arrow, away from the center line
        x = (a[0] + b[0]) / 2
        left = x < 0
        ax.text(x + (-0.12 if left else 0.12), (a[1] + b[1]) / 2, label,
                color=MUTED, fontsize=8, ha="right" if left else "left", va="center")


def path_orders():
    """Two insertion orders that build the same path."""
    fig, ax = plt.subplots(figsize=(5.4, 2.6))
    ax.set_axis_off()
    ax.set_xlim(-2.6, 2.6)
    ax.set_ylim(-0.6, 3.0)
    top, left, right, bottom = (0, 2.5), (-1.5, 1.3), (1.5, 1.3), (0, 0.0)
    _box(ax, top, "direct path", MUTED)
    _box(ax, left, "with echo (1,1)", ACCENT)
    _box(ax, right, "with echo (3,3)", ACCENT)
    _box(ax, bottom, "echoes (1,1) and (3,3)", SECOND)
    _arrow(ax, top, left, "add (1,1)")
    _arrow(ax, top, right, "add (3,3)")
    _arrow(ax, left, bottom, "add (3,3)")
    _arrow(ax, right, bottom, "add (1,1)")
    save(fig, "path_orders")


def synthetic_slab(n, k, d, noise=1.0, seed=1, n_min=1.3, n_max=8.0):
    """The measured COC reference sent through a plane-parallel slab of index n - ik and
    thickness d, with every echo, plus white noise at the reference's own level times noise."""
    raw = np.loadtxt(SAMPLE / "reference.csv", comments="#", delimiter=",")
    time, ref = raw[:, 0], raw[:, 1]
    padded = 4 * len(time)
    omega = 2 * np.pi * np.fft.rfftfreq(padded, time[1] - time[0])
    index = n - 1j * k
    r = (index - 1) / (index + 1)
    single = np.exp(-1j * index * omega * d / c)
    H = 4 * index / (index + 1) ** 2 * single * np.exp(1j * omega * d / c) / (1 - r**2 * single**2)
    sam = np.fft.irfft(np.fft.rfft(ref, padded) * H, padded)[:len(time)]
    sam += np.random.default_rng(seed).normal(0, noise * np.std(ref[:200]), len(time))
    data = ph.load((time, ref), (time, sam))
    return ph.analyze_echoes(ph.interpolate(ph.cut_time(data)), n_min=n_min, n_max=n_max)


def thin_sample(n=3.4, d=30e-6, n_min=1.5, n_max=8.0):
    """A synthetic thin slab of high index: its echoes arrive inside the main pulse range and
    fuse with the pulse, and the suggested window keeps the whole range."""
    data = synthetic_slab(n, 0.0, d, n_min=n_min, n_max=n_max)
    debug = data.echoes.debug
    time = data.interpolated.time
    sam = data.interpolated.sam_time_signal
    t0 = debug.sam_peak_time
    t = (time - t0) * 1e12
    view = (t > -7) & (t < 7)
    scale = np.abs(hilbert(sam)).max()
    # A thin sample's window suggestion is the main pulse range itself
    start = (data.echoes.window_start_suggestion - t0) * 1e12
    end = (data.echoes.window_end_suggestion - t0) * 1e12
    extent = (start, end)
    delay = find_time_delay(time, data.interpolated.ref_time_signal, sam)[0] * 1e12
    band = (2 * n_max / (n_max - 1) * delay, 2 * n_min / (n_min - 1) * delay)
    rolloff = 5.0
    window = np.clip(np.minimum((t - start + rolloff) / rolloff, (end + rolloff - t) / rolloff), 0, 1)
    window = 0.5 - 0.5 * np.cos(np.pi * window)
    round_trip = 2 * n * d / c * 1e12
    # The reference moved by the delay and scaled to the sample's peak: what the main pulse alone
    # would look like, so the fused echoes show as the difference
    ref = data.interpolated.ref_time_signal
    t_ref = t + delay
    ref_scale = np.abs(hilbert(ref)).max()
    view_ref = (t_ref > -7) & (t_ref < 7)
    fig, (top, bottom) = plt.subplots(2, 1, figsize=(6.4, 4.0), sharex=True)
    top.plot(t_ref[view_ref], ref[view_ref] / ref_scale, color=MUTED, lw=0.9,
             label="Reference, delayed")
    top.plot(t[view], sam[view] / scale, color=ACCENT, label="Sample")
    top.plot(t[view], window[view], color=INK, lw=0.9, label="Suggested window")
    top.set_ylabel("Field (norm.)")
    bottom.semilogy(t_ref[view_ref], np.abs(hilbert(ref))[view_ref] / ref_scale, color=MUTED, lw=0.9)
    bottom.semilogy(t[view], np.abs(hilbert(sam))[view] / scale, color=ACCENT)
    bottom.set_ylim(1e-3, 3)
    bottom.set_ylabel("Envelope (norm.)")
    bottom.set_xlabel("Time from the sample peak (ps)")
    for ax in (top, bottom):
        ax.axvspan(*extent, color=SHADE, zorder=0)
        ax.axvspan(*band, fill=False, ec=MUTED, ls="--", lw=0.8, zorder=0)
    # Where the echoes arrive by construction, k round trips 2nd/c after the main pulse. On a
    # fused trace no peak marks them
    for k in (1, 2, 3):
        for ax in (top, bottom):
            ax.axvline(k * round_trip, color=SECOND, lw=0.7,
                       label="Expected echoes" if (k, ax) == (1, top) else None)
    handles, labels = top.get_legend_handles_labels()
    handles += [Rectangle((0, 0), 1, 1, color=SHADE),
                Rectangle((0, 0), 1, 1, fill=False, ec=MUTED, ls="--", lw=0.8)]
    labels += ["Main pulse range", f"First echo, n {n_max} to {n_min}"]
    top.set_xlim(-7, 7)
    # Above the plot, so it covers no data
    top.legend(handles, labels, frameon=False, loc="lower left", bbox_to_anchor=(0, 1.02, 1, 0.2),
               mode="expand", fontsize=8, ncol=3, borderaxespad=0)
    save(fig, "thin_sample")


def quasi_space_gate(n=1.5, k=0.03, d=3e-3):
    """A synthetic thick, absorbing slab whose quasi-space holds two peaks of similar height,
    so the third gate rejects the strongest one."""
    data = synthetic_slab(n, k, d)
    prepared = ph.calculate_fft(ph.window(data))
    debug = extract_thickness_quasi_space(prepared).thickness.debug
    q = debug.quasi_time * 1e12
    spectrum = debug.spectrum / debug.spectrum.max()
    inside = (q >= debug.search[0] * 1e12) & (q <= debug.search[1] * 1e12)
    strongest = q[inside][np.argmax(spectrum[inside])]
    round_trip = 2 * n * d / c * 1e12
    fig, ax = plt.subplots(figsize=(4.6, 2.6))
    ax.axvspan(debug.search[0] * 1e12, debug.search[1] * 1e12, color=SHADE, zorder=0,
               label="Search range from n_min and n_max")
    ax.plot(q, spectrum, color=ACCENT)
    ax.axvline(strongest, color=SECOND, lw=0.9, label=f"Strongest peak, {strongest:.1f} ps")
    ax.axvline(round_trip, color=INK, lw=0.9, ls="--",
               label=f"True round trip, {round_trip:.1f} ps")
    ax.set_xlim(0, 1.5 * debug.search[1] * 1e12)
    ax.set_xlabel("Quasi-time (ps)")
    ax.set_ylabel("Quasi-space (norm.)")
    ax.legend(frameon=False, loc="upper left", bbox_to_anchor=(1.01, 1.0), fontsize=8)
    save(fig, "quasi_space_gate")


def cost_runs(coc):
    """The oe cost pane on a good run, the measured example, and on a bad one, a synthetic strongly
    absorbing slab without fringes seeded 10 % too thin."""
    sys.path.insert(0, str(ROOT / "webapp"))
    import pipeline
    cfg = ExtractionConfig()
    bad = synthetic_slab(1.5, 0.15, 3e-3)
    runs = [(pipeline.prepare_spectrum(coc, cfg), 1.517e-3, "good run, clear minimum"),
            (pipeline.prepare_spectrum(bad, cfg), 2.7e-3, "failed run, no fringes")]
    fig, axes = plt.subplots(1, 2, figsize=(6.4, 2.6))
    for ax, (data, seed, title) in zip(axes, runs, strict=True):
        result = pipeline.run_local("oe", data, seed, 1.5, (1.3, 8.0))
        trials = sorted(result["trials"])
        d = np.array([x for x, _ in trials]) * 1e6
        cost = np.array([y for _, y in trials])
        ax.plot(d, cost, color=MUTED, lw=0.9, marker="o", markersize=4, mfc=ACCENT, mec=ACCENT)
        if result["d_m"] is not None:
            ax.axvline(result["d_m"] * 1e6, color=SECOND, lw=0.9)
        else:
            # oe searches the seed +- 20 %: the cost keeps falling into the upper wall
            ax.axvline(1.2 * seed * 1e6, color=SECOND, lw=0.9, ls="--")
            ax.text(1.2 * seed * 1e6 - 15, cost.max(), "edge of the\nsearch range", ha="right",
                    va="top", color=SECOND, fontsize=8)
        ax.set_title(title, fontsize=9, color=INK)
        ax.set_xlabel("d (µm)")
        ax.ticklabel_format(axis="y", style="sci", scilimits=(-2, 3))
    axes[0].set_ylabel("Cost")
    fig.tight_layout()
    save(fig, "cost_runs")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    coc = load_coc()
    for theme in THEMES:
        use_theme(theme)
        pulse_envelope(coc)
        pulse_step(coc)
        echo_search(coc)
        quasi_space(coc)
        thickness_fringes()
        oe_fit()
        path_examples()
        path_orders()
        thin_sample()
        quasi_space_gate()
        cost_runs(coc)
    print("written:", sorted(p.name for p in OUT.glob("*.svg")))
