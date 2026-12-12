"""Named readings about how far the extraction trusts itself, and the policy on them.

The split this module exists to make: the library reports quantities, the front door
decides what those quantities cost. A threshold frozen into phoeniks would be policy
with no way to fail, and it would be wrong for half the samples, because the failure
envelope is material dependent. Low-index thin foils and thick absorbing slabs both
lose Fabry-Perot contrast, for opposite reasons and at opposite thresholds.

So every number below is read off `THzData`, which phoeniks already fills in, and
every threshold below is ours.

Two rules the readings follow:

- A reading names one knob and never a cause. Every one of these depends on several
  fields at once, so naming the cause would be guessing. `field` is where to go, not
  what is wrong.
- A reading states the direction that makes it better, so a number the reader has not
  seen before is still interpretable.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np

from phoeniks.preprocessing.echo_analysis import first_echo_delay
from phoeniks.preprocessing.interpolating import SAME_STEP
from phoeniks.types import AppliedWindow, THzData

# Policy. These are the thresholds, and they are ours, not the library's.

# An echo has to clear the main pulse by this many pulse widths to be worth trusting.
ECHO_SEPARATION_WARN = 3.0
# Thickness from echo timing against the entered thickness, as a relative deviation.
THICKNESS_MISMATCH_WARN = 0.05
THICKNESS_MISMATCH_BAD = 0.15
# How close to a bound counts as sitting on it, and how much of the band may do so.
RAIL_TOLERANCE = 1e-3
RAIL_FRACTION_WARN = 0.01
RAIL_FRACTION_BAD = 0.10
# Absorption below zero is unphysical. A little is noise, a lot is a wrong thickness
# or a sample that does not match the model.
NEGATIVE_ALPHA_WARN = 0.05
NEGATIVE_ALPHA_BAD = 0.25
# Frequencies the optimizer found no solution at, as a share of the band. Any is worth a
# warning, this many leaves too little of the curve to read.
UNCONVERGED_FRACTION_BAD = 0.10
# A detected band this narrow has too little left to fit anything on.
BAND_WIDTH_WARN_THZ = 0.5


@dataclass
class Reading:
    """One named quantity with a verdict on it.

    Attributes
    ----------
    id : str
        Stable identifier. Also the topic name a manual entry would be registered
        under, so that renaming a heading cannot break the link.
    label : str
        The quantity, not a sentence about it.
    value : str
        Formatted for display, units included.
    state : str
        One of "ok", "warn", "bad", "unknown".
    better : str
        The direction that makes this reading better.
    field : str | None
        The single input this reading names, for the interface to jump to. None when
        the reading is informational and there is nothing to go and change.
    short : str
        The value as the checks column shows it, one number where value has several. The
        full value goes on hover. Empty when value is already short.
    kind : str
        "check", a verdict against a threshold, listed in the checks column, or "value", what
        a step found, shown in that step's own pane.
    """
    id: str
    label: str
    value: str
    state: str
    better: str
    field: str | None = None
    short: str = ""
    kind: str = "check"


def length(meters: float) -> str:
    """A thickness as a person reads it: mm, or um below 1 mm, to 1 um. Files keep repr."""
    if meters < 1e-3:
        return f"{meters * 1e6:.0f} µm"
    return f"{meters * 1e3:.3f} mm"


def _pct(x: float) -> str:
    return f"{100 * x:.1f} %"


# The sample's main pulse this much wider than the reference's has broadened, and the extent,
# measured on the reference, may stop short of its tail.
BROADENING_WARN = 1.5


def pulse_readings(pulse: dict, echoes, n_max: float) -> list[Reading]:
    """The main pulse: its width, how much the sample broadened it, what the echo analysis
    made of the echoes with this extent, and whether an echo at the highest index the echo
    search allows would still arrive after it.

    pulse is what pipeline.main_pulse returns, echoes the echo analysis's result, n_max the
    echo search's highest index. The earliest echo arrives first_echo_delay(delay, n_max) after
    the main pulse, so n_max sets it.
    """
    ref_fwhm, sam_fwhm = pulse["ref_fwhm"], pulse["sam_fwhm"]
    out = [Reading(
        id="pulse.width", kind="value",
        label="Pulse width",
        value=f"{ref_fwhm * 1e12:.3f} ps FWHM on the reference, sample {sam_fwhm * 1e12:.3f} ps",
        state="ok", better="",
    )]

    found = len(echoes.echo_times)
    thin = echoes.has_echo and found == 0
    if thin:
        verdict = ("Thin sample: the echoes overlap with the main pulse. The model accounts "
                   "for them.")
    elif found:
        after = (echoes.echo_times[0] - pulse["peak"]) * 1e12
        verdict = (f"Found the first echo at {after:.2f} ps after the main pulse. The model "
                   "will account for the found echoes.")
    else:
        verdict = "No echo found. The model will not account for any echoes."
    out.append(Reading(
        id="pulse.echo", kind="value",
        label="Echoes",
        value=verdict,
        state="ok", better="",
    ))

    ratio = sam_fwhm / ref_fwhm
    out.append(Reading(
        id="pulse.broadening",
        label="Sample pulse broadening",
        value=f"sample {ratio:.2f} x the reference's width",
        short=f"{ratio:.2f} x",
        state="warn" if ratio >= BROADENING_WARN else "ok",
        better="a sample pulse closer to the reference's width", field="main_pulse_half_width",
    ))

    hi = pulse["extent"][1]
    delay = pulse["delay"]
    n_ambient = pulse["n_ambient"]
    if delay > 0 and n_max > n_ambient:
        echo = pulse["peak"] + first_echo_delay(delay, n_max, n_ambient)
        gap = echo - hi
        if gap > 0:
            value = f"an echo at n = {n_max:g} would arrive {gap * 1e12:.2f} ps after the main pulse ends"
            state = "ok"
        else:
            value = f"an echo at n = {n_max:g} would arrive {-gap * 1e12:.2f} ps inside the main pulse"
            # Only a search that came back empty leaves the question open: a thin sample and
            # a found echo are both accounted for.
            if thin or found:
                state = "ok"
            else:
                value += ", and no echo was found: one could be hidden in the main pulse"
                state = "warn"
        out.append(Reading(
            id="pulse.clearance",
            label="Range for the first echo",
            value=value,
            short=f"{gap * 1e12:.2f} ps",
            state=state,
            better="a narrower main pulse range or a lower n_max", field="main_pulse_half_width",
        ))
    return out


def preprocess_readings(data: THzData, noise_start: float, entered: bool,
                        problem: str | None = None) -> list[Reading]:
    """Where the noise is read from, and what putting both traces on one grid did to them: the
    sampling and the grid.

    Three readings, always, because all were checked. A step that changed nothing says so in
    green, which is a finding and not filler. noise_start is f_n in (Hz), entered says whether
    the person typed it or it is the library's default, problem the library's warning on it,
    check_noise_start's.
    """
    noise = Reading(
        id="preprocess.noise", kind="value",
        label="Noise from",
        value=problem or f"f_n = {noise_start / 1e12:.3g} THz, "
                         + ("entered" if entered else "the default"),
        state="warn" if problem else "ok",
        better="an f_n above where the spectrum falls to half its peak" if problem else "",
        field="noise_from_thz" if problem else None,
    )
    raw, grid = data.raw, data.interpolated.time
    dt = grid[1] - grid[0]
    measured = min(np.min(np.diff(raw.ref_time)), np.min(np.diff(raw.sam_time)))

    if dt > measured * (1 + SAME_STEP):
        sampling = Reading(
            id="preprocess.sampling", kind="value",
            label="Sampling",
            value=f"{measured * 1e15:.1f} fs measured, low-pass at "
                  f"{data.interpolated.max_frequency / 1e12:g} THz "
                  f"and resampled to {dt * 1e15:.1f} fs",
            state="ok",
            better="",
        )
    else:
        sampling = Reading(
            id="preprocess.sampling", kind="value",
            label="Sampling",
            value=f"{dt * 1e15:.1f} fs, resolves up to {1 / (2 * dt) / 1e12:.1f} THz. "
                  "The traces keep the time step they were measured with.",
            state="ok",
            better="",
        )

    # Kept as measured: both traces were sampled at exactly the grid's points, so the
    # spline only reproduces them.
    tolerance = 1e-3 * dt
    kept = all(len(t) == len(grid) and np.allclose(t, grid, rtol=0, atol=tolerance)
               for t in (raw.ref_time, raw.sam_time))
    span = f"{len(grid)} points, {grid[0] * 1e12:.2f} to {grid[-1] * 1e12:.2f} ps"
    filled = [f"{role} zero-filled over {width * 1e12:.2f} ps"
              for role, t in (("reference", raw.ref_time), ("sample", raw.sam_time))
              if (width := max(t[0] - grid[0], 0) + max(grid[-1] - t[-1], 0)) > tolerance]
    if kept:
        value, state = f"both traces already on one common time axis, {span}", "ok"
    else:
        value, state = ", ".join([f"interpolated onto one common time axis, {span}", *filled]), "ok"
    grid_reading = Reading(
        id="preprocess.grid", kind="value",
        label="Common time axis",
        value=value,
        state=state,
        better="",
    )
    return [noise, sampling, grid_reading]


def signal_readings(data: THzData) -> list[Reading]:
    """Readings available once echo analysis has run."""
    echoes = data.echoes
    out: list[Reading] = []

    resolved = len(echoes.echo_times)
    thin = echoes.has_echo and resolved == 0
    # How many reflections the search looked for, the field of the signal step
    config = getattr(data, "config", None)
    searched = config.echo.max_echoes if config is not None else echoes.n_echoes

    if thin:
        out.append(Reading(
            id="echo.resolution",
            label="Echo resolution",
            value=f"unresolved, assuming {echoes.n_echoes} echoes",
            state="unknown",
            better="an echo separation closer to the pulse width",
            field="echo_n_min",
        ))
    else:
        out.append(Reading(
            id="echo.count",
            label="Echoes found",
            value=f"{resolved} of up to {searched} detected",
            # No echo is a legitimate outcome (strong absorption, low dynamic range), so it
            # carries no verdict
            state="ok" if resolved >= 1 else "unknown",
            better="more echoes clearing the noise floor",
            field="echo_n_min",
        ))

    if resolved >= 2:
        spacing = float(np.min(np.diff(echoes.echo_times)))
        widths = spacing / echoes.debug.pulse_width
        out.append(Reading(
            id="echo.separation",
            label="Echo separation",
            value=f"{spacing * 1e12:.2f} ps ({widths:.1f} \u00d7 FWHM)",
            short=f"{widths:.1f} \u00d7 FWHM",
            state="ok" if widths >= ECHO_SEPARATION_WARN else "warn",
            better="echoes further from the main pulse",
            field="echo_n_min",
        ))

    if echoes.n is not None:
        # A value, not a verdict: the echo is only searched where the echo step's index
        # range puts it, so the index it implies always lies inside that range.
        out.append(Reading(
            id="echo.index", kind="value",
            label="Index implied by echo timing",
            value=f"n = {echoes.n:.3f}",
            state="ok",
            better="",
        ))
        # The first echo's delay and height against the main pulse give d and alpha too.
        # A rough estimate, which the thickness step compares the other estimates against.
        if echoes.d is not None and echoes.alpha is not None:
            at = ("" if echoes.alpha_frequency is None
                  else f" at {echoes.alpha_frequency / 1e12:.1f} THz")
            out.append(Reading(
                id="echo.estimate", kind="value",
                label="Thickness and absorption from the first echo",
                value=f"d = {length(echoes.d)}, α = {echoes.alpha / 100:.2f} cm⁻¹{at}",  # noqa: RUF001
                state="ok",
                better="",
            ))
    else:
        out.append(Reading(
            id="echo.index", kind="value",
            label="Index implied by echo timing",
            value="not available without a resolved echo",
            state="unknown",
            better="",
            field=None,
        ))

    return out


def bounds_readings(data: THzData) -> list[Reading]:
    """The optimizer bounds against the index the echo implies, before the fit runs.

    Bounds that exclude the true index send the fit into the (n-1)d trap, and that would
    otherwise only show after the expensive stage. Nothing to say without a resolved echo.
    """
    n = data.echoes.n
    if n is None:
        return []
    n_lo, n_hi = data.config.optimize.n_bounds
    inside = n_lo <= n <= n_hi
    return [Reading(
        id="extract.bounds",
        label="Echo index within the bounds",
        value=f"n = {n:.3f}, {'inside' if inside else 'outside'}",
        short="inside" if inside else "outside",
        state="ok" if inside else "bad",
        better="the index from the echo inside the optimizer bounds",
        field="n_min",
    )]


def extraction_readings(data: THzData) -> list[Reading]:
    """Readings available once n and alpha exist."""
    out: list[Reading] = []
    lo, hi = data.freq_range
    freq = data.frequency
    band = (freq >= lo) & (freq <= hi)

    width_thz = (hi - lo) / 1e12
    out.append(Reading(
        id="band.extent",
        label="Usable band",
        value=f"{lo / 1e12:.2f} to {hi / 1e12:.2f} THz ({width_thz:.2f} THz wide)",
        short=f"{lo / 1e12:.2f} to {hi / 1e12:.2f} THz",
        state="ok" if width_thz >= BAND_WIDTH_WARN_THZ else "bad",
        better="a wider band surviving detection",
        field="freq_min_thz",
    ))

    n_lo, n_hi = data.config.optimize.n_bounds
    n_band = data.n[band]
    finite = np.isfinite(n_band)
    # Where the optimizer did not converge the library leaves NaN, so the gaps in the band are
    # its failures, counted here rather than one log line each.
    missing = int(np.count_nonzero(~finite))
    state = "ok"
    if missing >= UNCONVERGED_FRACTION_BAD * n_band.size:
        state = "bad"
    elif missing:
        state = "warn"
    out.append(Reading(
        id="optimize.converged",
        label="Optimizer converged",
        value="at every frequency" if not missing
        else f"not at {missing} of {n_band.size} frequencies, left as gaps",
        short="everywhere" if not missing else f"{missing} of {n_band.size} without",
        state=state,
        better="fewer frequencies without a solution",
        field=None,
    ))
    if finite.any():
        on_rail = ((n_band[finite] <= n_lo + RAIL_TOLERANCE)
                   | (n_band[finite] >= n_hi - RAIL_TOLERANCE))
        fraction = float(np.mean(on_rail))
        state = "ok"
        if fraction >= RAIL_FRACTION_BAD:
            state = "bad"
        elif fraction >= RAIL_FRACTION_WARN:
            state = "warn"
        out.append(Reading(
            id="optimize.rail",
            label="Index on a bound",
            value=f"{_pct(fraction)} of the band",
            state=state,
            better="less of the band pinned against a bound",
            field="n_min",
        ))

    # A sample whose echoes cannot be separated from the main pulse gives an
    # absorption that is systematically too high, because the windowed trace no
    # longer separates what was absorbed from what was reflected back. The library
    # already made that classification during echo analysis, so this reading costs
    # nothing to make and inherits its criterion rather than inventing a threshold.
    # It names no field: nothing the user can type makes a thin sample thick.
    if data.echoes.has_echo and len(data.echoes.echo_times) == 0:
        out.append(Reading(
            id="alpha.thin",
            label="Absorption on an unresolved-echo sample",
            value="may come out too high",
            state="unknown",
            better="",
            field=None,
        ))

    alpha_band = data.alpha[band]
    finite = np.isfinite(alpha_band)
    if finite.any():
        fraction = float(np.mean(alpha_band[finite] < 0))
        state = "ok"
        if fraction >= NEGATIVE_ALPHA_BAD:
            state = "bad"
        elif fraction >= NEGATIVE_ALPHA_WARN:
            state = "warn"
        out.append(Reading(
            id="alpha.negative",
            label="Absorption below zero",
            value=f"{_pct(fraction)} of the band",
            state=state,
            better="less of the band going negative",
            field="thickness_mm",
        ))

    return out


def as_dicts(readings: list[Reading]) -> list[dict]:
    return [asdict(r) for r in readings]


# The window's roll-off shoulders sit outside the flat region, and the reference
# window is the same shape rolled left by the main pulse delay. Both have to fit
# inside the recorded trace, which is what these two margins measure.
ROLLOFF_MARGIN_WARN_PS = 2.0
# How far a window edge may cut into the main pulse range, in pulse widths.
MAIN_PULSE_CLIP_WARN = 0.25
MAIN_PULSE_CLIP_BAD = 1.0


def window_readings(data: THzData,
                    window_start: float,
                    window_end: float,
                    t_rolloff: float) -> list[Reading]:
    """Readings about the window, before anything is windowed.

    The window decides which part of the trace becomes the transfer function, so
    getting it wrong is not a subtle error: a clipped main pulse or an echo left
    outside changes what is being extracted rather than degrading it.
    """
    debug = data.echoes.debug
    time = data.interpolated.time
    out: list[Reading] = []

    # How far each edge cuts into the main pulse range, in pulse widths. Measured
    # rather than compared, for two reasons. The suggestion lands on the sample grid
    # and so overshoots its own ideal edge by a fraction of a sample, and the +-2 FWHM
    # extent is a convention rather than a boundary, with the roll-off tapering what
    # sits just outside the flat region instead of removing it. An exact comparison
    # fires on the default window, which teaches the reader to ignore the readings.
    # The range is the one set in the main pulse step, so the suggestion built from it passes.
    config = getattr(data, "config", None)
    half = config.echo.main_pulse_half_width if config is not None else 2.0
    pulse_lo = debug.sam_peak_time - half * debug.pulse_width
    pulse_hi = debug.sam_peak_time + half * debug.pulse_width
    into_left = (window_start - pulse_lo) / debug.pulse_width
    into_right = (pulse_hi - window_end) / debug.pulse_width
    worst = max(into_left, into_right)
    state = "ok"
    if worst > MAIN_PULSE_CLIP_BAD:
        state = "bad"
    elif worst > MAIN_PULSE_CLIP_WARN:
        state = "warn"
    # Judged in FWHM, said in ps: the window's own fields are in ps
    cut_ps = worst * debug.pulse_width * 1e12
    edge = "leading" if into_left >= into_right else "trailing"
    out.append(Reading(
        id="window.main_pulse",
        label="Main pulse coverage",
        value="fully covered" if worst <= 0 else f"the {edge} edge cuts {cut_ps:.2f} ps into it",
        short="covered" if worst <= 0 else f"cut by {cut_ps:.2f} ps",
        state=state,
        better="both edges outside the main pulse",
        field="window_start_ps" if into_left >= into_right else "window_end_ps",
    ))

    # Counted as the model counts them, up to the middle of the trailing roll-off. An echo the
    # window leaves out entirely is left out of the model too, which may well be the intent, so
    # it carries no verdict: gray. An echo in the roll-off is only partly in the data, which is
    # the warning.
    echo_times = data.echoes.echo_times
    if len(echo_times):
        limit = AppliedWindow(window_start, window_end, t_rolloff).echo_limit
        inside = int(np.count_nonzero((echo_times >= window_start) & (echo_times <= limit)))
        damped = int(np.count_nonzero((echo_times > window_end)
                                      & (echo_times <= window_end + t_rolloff)))
        value = f"{inside} of {len(echo_times)} echoes in the window"
        if damped:
            value += f". {damped} in the roll-off, partly damped by the window."
        out.append(Reading(
            id="window.echoes",
            label="Echoes in the window",
            value=value,
            short=f"{inside} of {len(echo_times)}",
            state="warn" if damped else "unknown" if inside < len(echo_times) else "ok",
            better="every detected echo in the window",
            field="window_end_ps",
        ))
    else:
        out.append(Reading(
            id="window.echoes",
            label="Echoes in the window",
            value="no resolved echo to place",
            state="unknown",
            better="",
            field=None,
        ))

    # The reference window is the sample window rolled left by the pulse delay, so
    # the left shoulder has to clear the start of the trace by that much as well.
    # Without this the library raises, and a reading is a better answer than a stack
    # trace for something the user can simply drag.
    left = (window_start - t_rolloff) - (time[0] + debug.delta_time)
    right = time[-1] - (window_end + t_rolloff)
    binding = min(left, right)
    state = "ok"
    if binding < 0:
        state = "bad"
    elif binding < ROLLOFF_MARGIN_WARN_PS * 1e-12:
        state = "warn"
    out.append(Reading(
        id="window.rolloff",
        label="Range for the roll-off",
        value=f"{left * 1e12:.1f} ps before the trace, {right * 1e12:.1f} ps after",
        short=f"{binding * 1e12:.1f} ps to spare",
        state=state,
        better="a shorter roll-off or edges further from the ends of the trace",
        field="t_rolloff_ps" if binding < 0 else "window_start_ps",
    ))

    return out


# How far apart two thickness estimates may sit before it is worth a look. This is a
# flag that something disagrees, not a quality metric: an optical estimate and a
# caliper measure genuinely different things, and which one is right is the user's
# call and not a threshold's.
THICKNESS_SPREAD_WARN = 0.02
THICKNESS_SPREAD_BAD = 0.05


def thickness_readings(estimates: dict[str, float | None], live_m: float | None,
                       spectrum_asked: bool = True) -> list[Reading]:
    """Readings about the thickness in force and the other estimates of it.

    `estimates` maps a source name to meters, or to None where that source had
    nothing to say. The spectrum is read only when it was asked: a method nobody ran
    has no reading.
    """
    out: list[Reading] = []
    spectrum = estimates.get("spectrum")

    if not spectrum_asked:
        pass
    elif spectrum is None:
        out.append(Reading(
            id="thickness.spectrum", kind="value",
            label="Thickness from the spectrum",
            value="no Fabry-Pérot peak found",
            state="warn",
            better="stronger etalon fringes, from a less absorbing or thicker sample",
            field="freq_min_thz",
        ))
    else:
        out.append(Reading(
            id="thickness.spectrum", kind="value",
            label="Thickness from the spectrum",
            value=length(spectrum),
            state="ok",
            better="",
            field="thickness_from_data",
        ))

    known = {name: value for name, value in estimates.items() if value is not None}
    if len(known) >= 2 and live_m:
        widest = max(known.values())
        narrowest = min(known.values())
        spread = (widest - narrowest) / live_m
        state = "ok"
        if spread >= THICKNESS_SPREAD_BAD:
            state = "bad"
        elif spread >= THICKNESS_SPREAD_WARN:
            state = "warn"
        detail = ", ".join(f"{name} {length(value)}" for name, value in sorted(known.items()))
        out.append(Reading(
            id="thickness.spread",
            label="Estimates of the thickness",
            value=f"{detail} ({_pct(spread)} apart)",
            short=f"{_pct(spread)} apart, {' and '.join(sorted(known))}",
            state=state,
            better="estimates closer together",
            field="thickness_mm",
        ))

    return out
