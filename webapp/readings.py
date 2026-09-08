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
- A reading states the direction that makes it worse, so a number the reader has not
  seen before is still interpretable.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np

from phoeniks.types import THzData

# --- Policy. These are the thresholds, and they are ours, not the library's. ----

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
    worse : str
        The direction that makes this reading worse.
    field : str | None
        The single input this reading names, for the interface to jump to. None when
        the reading is informational and there is nothing to go and change.
    """
    id: str
    label: str
    value: str
    state: str
    worse: str
    field: str | None = None


def _pct(x: float) -> str:
    return f"{100 * x:.1f} %"


def signal_readings(data: THzData, thickness_m: float) -> list[Reading]:
    """Readings available once echo analysis has run."""
    echoes = data.echoes
    out: list[Reading] = []

    resolved = len(echoes.echo_times)
    thin = echoes.has_echo and resolved == 0

    if thin:
        out.append(Reading(
            id="echo.resolution",
            label="Echo resolution",
            value=f"unresolved, assuming {echoes.n_echoes} reflections",
            state="warn",
            worse="an echo separation further below the pulse width",
            field="echo_n_min",
        ))
    else:
        out.append(Reading(
            id="echo.count",
            label="Echoes found",
            value=f"{resolved} of {echoes.n_echoes} searched",
            state="ok" if resolved >= 1 else "bad",
            worse="fewer echoes clearing the noise floor",
            field="echo_n_min",
        ))

    if resolved >= 2:
        spacing = float(np.min(np.diff(echoes.echo_times)))
        widths = spacing / echoes.debug.pulse_width
        out.append(Reading(
            id="echo.separation",
            label="Echo separation",
            value=f"{spacing * 1e12:.2f} ps ({widths:.1f} pulse widths)",
            state="ok" if widths >= ECHO_SEPARATION_WARN else "warn",
            worse="echoes moving closer to the main pulse",
            field="echo_n_min",
        ))

    if echoes.n is not None:
        n_lo, n_hi = data.config.optimize.n_bounds
        inside = n_lo <= echoes.n <= n_hi
        out.append(Reading(
            id="echo.index",
            label="Index implied by echo timing",
            value=f"n = {echoes.n:.3f}, bounds {n_lo:.2f} to {n_hi:.2f}",
            state="ok" if inside else "bad",
            worse="the implied index leaving the optimizer bounds",
            field="n_min",
        ))
    else:
        out.append(Reading(
            id="echo.index",
            label="Index implied by echo timing",
            value="not available without a resolved echo",
            state="unknown",
            worse="",
            field=None,
        ))

    return out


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
        state="ok" if width_thz >= BAND_WIDTH_WARN_THZ else "bad",
        worse="a narrower band surviving detection",
        field="freq_low_floor_thz",
    ))

    n_lo, n_hi = data.config.optimize.n_bounds
    n_band = data.n[band]
    finite = np.isfinite(n_band)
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
            worse="more of the band pinned against a bound",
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
            value="expect an overestimate",
            state="warn",
            worse="",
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
            worse="more of the band going negative",
            field="thickness_mm",
        ))

    return out


def as_dicts(readings: list[Reading]) -> list[dict]:
    return [asdict(r) for r in readings]


# The window's roll-off shoulders sit outside the flat region, and the reference
# window is the same shape rolled left by the main pulse delay. Both have to fit
# inside the recorded trace, which is what these two margins measure.
ROLLOFF_MARGIN_WARN_PS = 2.0
# How far a window edge may cut into the main pulse extent, in pulse widths.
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

    # How far each edge cuts into the main pulse extent, in pulse widths. Measured
    # rather than compared, for two reasons. The suggestion lands on the sample grid
    # and so overshoots its own ideal edge by a fraction of a sample, and the +-2 FWHM
    # extent is a convention rather than a boundary, with the roll-off tapering what
    # sits just outside the flat region instead of removing it. An exact comparison
    # fires on the default window, which teaches the reader to ignore the readings.
    pulse_lo = debug.sam_peak_time - 2.0 * debug.pulse_width
    pulse_hi = debug.sam_peak_time + 2.0 * debug.pulse_width
    into_left = (window_start - pulse_lo) / debug.pulse_width
    into_right = (pulse_hi - window_end) / debug.pulse_width
    worst = max(into_left, into_right)
    state = "ok"
    if worst > MAIN_PULSE_CLIP_BAD:
        state = "bad"
    elif worst > MAIN_PULSE_CLIP_WARN:
        state = "warn"
    out.append(Reading(
        id="window.main_pulse",
        label="Main pulse inside the window",
        value=("fully covered" if worst <= 0 else
               f"{worst:.2f} pulse widths into the {'leading' if into_left >= into_right else 'trailing'} edge"),
        state=state,
        worse="an edge moving further into the main pulse",
        field="window_start_ps" if into_left >= into_right else "window_end_ps",
    ))

    echo_times = data.echoes.echo_times
    if len(echo_times):
        inside = int(np.count_nonzero((echo_times >= window_start) & (echo_times <= window_end)))
        out.append(Reading(
            id="window.echoes",
            label="Echoes inside the window",
            value=f"{inside} of {len(echo_times)} detected",
            state="ok" if inside == len(echo_times) else "warn",
            worse="echoes falling outside while the model still expects them",
            field="window_end_ps",
        ))
    else:
        out.append(Reading(
            id="window.echoes",
            label="Echoes inside the window",
            value="no resolved echo to place",
            state="unknown",
            worse="",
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
        label="Room for the roll-off",
        value=f"{left * 1e12:.1f} ps before the trace, {right * 1e12:.1f} ps after",
        state=state,
        worse="a longer roll-off or an edge closer to the ends of the trace",
        field="t_rolloff_ps" if binding < 0 else "window_start_ps",
    ))

    return out


# How far apart two thickness estimates may sit before it is worth a look. This is a
# flag that something disagrees, not a quality metric: an optical estimate and a
# caliper measure genuinely different things, and which one is right is the user's
# call and not a threshold's.
THICKNESS_SPREAD_WARN = 0.02
THICKNESS_SPREAD_BAD = 0.05


def thickness_readings(estimates: dict[str, float | None], live_m: float) -> list[Reading]:
    """Readings about the thickness in force and the other estimates of it.

    `estimates` maps a source name to metres, or to None where that source had
    nothing to say.
    """
    out: list[Reading] = []
    spectrum = estimates.get("spectrum")

    if spectrum is None:
        out.append(Reading(
            id="thickness.spectrum",
            label="Thickness from the spectrum",
            value="no Fabry-Perot peak found",
            state="warn",
            worse="weaker etalon fringes, from absorption or from too thin a sample",
            field="freq_low_floor_thz",
        ))
    else:
        out.append(Reading(
            id="thickness.spectrum",
            label="Thickness from the spectrum",
            value=f"{spectrum * 1e6:.1f} um",
            state="ok",
            worse="",
            field="thickness_method",
        ))

    known = {name: value for name, value in estimates.items() if value is not None}
    if len(known) >= 2:
        widest = max(known.values())
        narrowest = min(known.values())
        spread = (widest - narrowest) / live_m
        state = "ok"
        if spread >= THICKNESS_SPREAD_BAD:
            state = "bad"
        elif spread >= THICKNESS_SPREAD_WARN:
            state = "warn"
        detail = ", ".join(f"{name} {value * 1e6:.1f}" for name, value in sorted(known.items()))
        out.append(Reading(
            id="thickness.spread",
            label="Estimates of the thickness (um)",
            value=f"{detail} ({_pct(spread)} apart)",
            state=state,
            worse="the estimates drifting further apart",
            field="thickness_mm",
        ))

    return out
