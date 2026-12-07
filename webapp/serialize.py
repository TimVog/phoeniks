"""Turning `THzData` into the JSON the browser plots.

What crosses this boundary is data, never a figure. matplotlib stays in
`phoeniks.plot` for export and archive figures, the browser draws the interactive
version, and both are renderers over the same dataclasses. That is what keeps the
library free of any knowledge that this webapp exists.

Nothing here decides how anything looks. Colors, axes and layout are the frontend's
business, and a reader of this module should not be able to tell what the plot looks
like.
"""

from __future__ import annotations

import numpy as np
from scipy.interpolate import CubicSpline
from scipy.signal import hilbert

from phoeniks.types import N_AIR, THzData
from phoeniks.utils.signal import find_time_delay

PS = 1e12   # seconds to picoseconds
THZ = 1e12  # hertz to terahertz


def _series(x: np.ndarray, significant: int = 6) -> list:
    """A float array as JSON, with NaN and inf sent as null.

    Plotly reads null as a gap in the line, which is what an out-of-band or failed
    frequency point actually is. Passing a raw NaN through would be invalid JSON.

    Rounding is to significant digits rather than decimal places, because the unit
    of an incoming trace is whatever the instrument wrote. Volts and nanoamps are
    both plausible, and a fixed number of decimals would quietly flatten one of them
    to a constant.
    """
    x = np.asarray(x, dtype=float)
    finite = x[np.isfinite(x)]
    scale = np.max(np.abs(finite)) if finite.size and np.max(np.abs(finite)) > 0 else 1.0
    decimals = significant - 1 - int(np.floor(np.log10(scale)))
    x = np.round(x, decimals)
    return [None if not np.isfinite(v) else float(v) for v in x]


def loaded_payload(t_ref: np.ndarray, ref: np.ndarray, t_sam: np.ndarray,
                   sam: np.ndarray) -> dict:
    """The two traces as they were loaded, each on its own time axis, nothing done to them."""
    return {
        "reference_time_ps": _series(t_ref * PS),
        "reference": _series(ref),
        "sample_time_ps": _series(t_sam * PS),
        "sample": _series(sam),
    }


def raw_spectra_payload(t_ref: np.ndarray, ref: np.ndarray, t_sam: np.ndarray,
                        sam: np.ndarray) -> dict:
    """Each trace's amplitude spectrum as loaded, in dB below the reference's peak.

    For the preprocessing step, which asks how high in frequency the data reaches and what
    the highest frequency kept takes away. Each trace on its own time axis, so nothing is
    put on a common grid. A trace with even steps is transformed as it is. One with uneven
    steps is first put on its smallest step by the cubic spline phoeniks.interpolate()
    uses, which oversamples rather than filters, and the payload says so.
    """
    spectra = {role: _spectrum(t, x) for role, t, x in (("reference", t_ref, ref),
                                                        ("sample", t_sam, sam))}
    peak = np.max(spectra["reference"][1])
    payload = {}
    for role, (freq, amplitude, step, interpolated) in spectra.items():
        with np.errstate(divide="ignore"):
            db = 20 * np.log10(amplitude / peak)
        payload[role] = {
            "freq_thz": _series(freq / THZ),
            "db": _series(db, significant=4),
            "nyquist_thz": float(1 / (2 * step) / THZ),
            "interpolated": interpolated,
        }
    return payload


def _spectrum(t: np.ndarray, x: np.ndarray) -> tuple[np.ndarray, np.ndarray, float, bool]:
    steps = np.diff(t)
    step = float(np.min(steps))
    uneven = bool((np.max(steps) - step) > 1e-6 * step)
    if uneven:
        # Counted rather than stepped, so the grid ends on the trace's last point
        t_even = t[0] + step * np.arange(round((t[-1] - t[0]) / step) + 1)
        x = CubicSpline(t, x)(t_even)
    return np.fft.rfftfreq(len(x), step), np.abs(np.fft.rfft(x)), step, uneven


def trace_payload(data: THzData) -> dict:
    """The two traces on their common grid, before anything is searched in them."""
    interpolated = data.interpolated
    return {
        "time_ps": _series(interpolated.time * PS),
        "reference": _series(interpolated.ref_time_signal),
        "sample": _series(interpolated.sam_time_signal),
    }


def signal_payload(data: THzData,
                   window: tuple[float, float] | None = None,
                   t_rolloff: float = 5e-12) -> dict:
    """The time domain view: traces, what the echo search did, and what it found.

    The overlay is the whole point of the pane. The search bounds say where the
    detector was allowed to look, the mask says what it excluded, and the rejected
    peaks say what it found and threw away, with the reason attached. On a static
    figure none of that is worth drawing, because it needs a zoom to read.

    The window is sent twice when it has been overridden: `window_ps` is the one in
    force and `suggested_ps` is what the echo analysis proposed. Drawing both is
    what keeps an input distinguishable from an output once the user has moved an
    edge by hand.
    """
    interpolated = data.interpolated
    echoes = data.echoes
    debug = echoes.debug
    suggested = (echoes.window_start_suggestion, echoes.window_end_suggestion)
    effective = window if window is not None else suggested

    time_ps = interpolated.time * PS
    masked = interpolated.time[debug.main_pulse_mask]
    payload = {
        "time_ps": _series(time_ps),
        "reference": _series(interpolated.ref_time_signal),
        "sample": _series(interpolated.sam_time_signal),
        "echo_times_ps": _series(echoes.echo_times * PS),
        "echo_amplitudes": _series(echoes.echo_amplitudes),
        "window_ps": [float(effective[0] * PS), float(effective[1] * PS)],
        "suggested_ps": [float(suggested[0] * PS), float(suggested[1] * PS)],
        "t_rolloff_ps": float(t_rolloff * PS),
        # The region the echo search left out as the main pulse, as wide as the step set it
        "main_pulse_ps": [float(masked[0] * PS), float(masked[-1] * PS)],
        "pulse_width_ps": float(debug.pulse_width * PS),
        "rejected": [],
        "search_ps": None,
        "residual": None,
    }

    if debug.search_start is not None:
        payload["search_ps"] = {
            "start": float(debug.search_start * PS),
            "end_first": float(debug.search_end_first * PS),
            "end_full": float(debug.search_end_full * PS),
        }

    if debug.residual is not None:
        payload["residual"] = _series(debug.residual)
    # What the echo search reads: the Hilbert envelope of that residual over the search region
    if debug.envelope is not None and debug.time_search is not None:
        payload["envelope"] = _series(debug.envelope)
        payload["envelope_time_ps"] = _series(debug.time_search * PS)
    # The reference window is the sample window moved earlier by whole samples of the
    # cross-correlation delay, worked out here exactly as phoeniks.window() does it.
    delay, _, _ = find_time_delay(interpolated.time, interpolated.ref_time_signal,
                                  interpolated.sam_time_signal)
    step = interpolated.time[1] - interpolated.time[0]
    payload["ref_window_shift_ps"] = float(round(delay / step) * step * PS)

    for peak in debug.rejected_peaks or []:
        payload["rejected"].append({
            "echo_num": peak["echo_num"],
            "expected_ps": float(peak["expected_time"] * PS),
            "time_ps": None if peak["time"] is None else float(peak["time"] * PS),
            "amplitude": None if peak["amplitude"] is None else float(peak["amplitude"]),
            "reason": peak["reason"],
        })

    return payload


def extraction_payload(data: THzData) -> dict:
    """The frequency domain view: n and alpha over the usable band.

    Points outside the band are sent as null rather than dropped, so the frequency
    axis stays the same array as the in-band one and the gap is visible as a gap.
    """
    lo, hi = data.freq_range
    freq = data.frequency
    band = (freq >= lo) & (freq <= hi)

    n = np.where(band, data.n, np.nan)
    alpha = np.where(band, data.alpha, np.nan)

    return {
        "freq_thz": _series(freq / THZ),
        "n": _series(n),
        "alpha": _series(alpha),
        "band_thz": [float(lo / THZ), float(hi / THZ)],
        "thickness_um": float(data.thickness_m * 1e6),
    }


def quasi_space_payload(debug, points: int = 3000) -> dict:
    """What quasi-space looked at, in ps, thinned to about `points` by keeping each stretch's
    largest value, so the peak and the envelope survive. The detected peak is sent exactly."""
    time, spectrum = debug.quasi_time, debug.spectrum
    step = max(1, len(time) // points)
    cut = len(time) // step * step
    tops = spectrum[:cut].reshape(-1, step).argmax(axis=1) + np.arange(0, cut, step)
    return {"time_ps": _series(time[tops] * 1e12), "amplitude": _series(spectrum[tops]),
            "search_ps": [debug.search[0] * 1e12, debug.search[1] * 1e12],
            "peak_ps": None if debug.peak is None else debug.peak * 1e12}


def pulse_payload(data: THzData, pulse: dict, echoes) -> dict:
    """The main pulse step's plot: the sample with the reference moved onto it by the
    cross-correlation delay, both Hilbert envelopes |E|, and the first echo when the echo
    analysis found one.

    Time runs from the sample's peak. The data spans +- 20 reference widths so the extent can
    grow inside it, the view +- 10, set from the measured width so it stays while the extent
    moves. A first echo found further out widens both to the right: the range is set to end
    before it, so it has to be in sight.
    """
    interpolated = data.interpolated
    time = interpolated.time
    ref, sam = interpolated.ref_time_signal, interpolated.sam_time_signal
    fwhm, peak, delay = pulse["ref_fwhm"], pulse["peak"], pulse["delay"]
    echo = float(echoes.echo_times[0] - peak) if len(echoes.echo_times) else None
    right = max(10 * fwhm, echo + 3 * fwhm) if echo is not None else 10 * fwhm
    view = (time >= peak - 20 * fwhm) & (time <= peak + max(20 * fwhm, right))
    shown = time[view]
    moved = np.interp(shown - delay, time, ref, left=0.0, right=0.0)
    ref_env = np.interp(shown - delay, time, np.abs(hilbert(ref)), left=np.nan, right=np.nan)
    lo, hi = pulse["extent"]
    return {
        "time_ps": _series((shown - peak) * PS),
        "sample": _series(sam[view]),
        "reference": _series(moved),
        "sample_envelope": _series(np.abs(hilbert(sam))[view]),
        "reference_envelope": _series(ref_env),
        "extent_ps": [float((lo - peak) * PS), float((hi - peak) * PS)],
        "view_ps": float(10 * fwhm * PS),
        "view_right_ps": float(right * PS),
        "peak_ps": float(peak * PS),
        "delay_ps": float(delay * PS),
        # The medium the sample replaces, for where its echoes can arrive
        "n_ambient": N_AIR,
        "width_ps": float(fwhm * PS),
        "sam_fwhm_ps": float(pulse["sam_fwhm"] * PS),
        "half_width": float(pulse["half_width"]),
        "first_echo_ps": None if echo is None else float(echo * PS),
    }
